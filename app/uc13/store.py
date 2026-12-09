"""Operational store: one small table API with two implementations.

* ``PgStore``     - Lakebase Postgres (psycopg 3 pool; OAuth token minted per new connection via
                    ``w.postgres.generate_database_credential``; ``max_lifetime=3000`` < the 1 h token life;
                    ``check_connection`` survives scale-to-zero). Schema-qualified SQL only.
* ``MemoryStore`` - the same API over dicts: the offline test double AND the seed-backed, labelled
                    "synthetic" read fallback when Lakebase is unreachable (it never takes writes in production).

``where`` is a dict ``{column: value}`` (equality, ``None`` -> IS NULL) or ``{column: ("in"|"<"|">"|"<="|">="|"!=", v)}``.
"""
from __future__ import annotations

import copy
import itertools
import json
import logging
import os
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal

from .lakebase_schema import JSON_COLUMNS, LB_BY_NAME, ddl_statements

log = logging.getLogger("uc13.store")


class StoreUnavailable(RuntimeError):
    """The operational store cannot be reached (reads fall back, writes return 503)."""


class Conflict(RuntimeError):
    """A uniqueness / state precondition failed (409)."""


def now() -> datetime:
    return datetime.now(timezone.utc)


def _match(row: dict, where: dict | None) -> bool:
    for k, v in (where or {}).items():
        x = row.get(k)
        if isinstance(v, tuple):
            op, val = v
            if op == "in" and x not in val:
                return False
            if op == "!=" and x == val:
                return False
            if op in ("<", ">", "<=", ">=") and (x is None or not {"<": x < val, ">": x > val, "<=": x <= val, ">=": x >= val}[op]):
                return False
        elif v is None:
            if x is not None:
                return False
        elif x != v:
            return False
    return True


class MemoryStore:
    """Dict-backed implementation (tests, synthetic fallback)."""

    kind = "memory"

    def __init__(self):
        self.tables: dict[str, list[dict]] = {t: [] for t in LB_BY_NAME}
        self._ids = {t: itertools.count(1) for t in LB_BY_NAME}
        self._lock = threading.RLock()
        self.fail = False          # tests: simulate an outage

    def _check(self):
        if self.fail:
            raise StoreUnavailable("memory store marked unavailable")

    def migrate(self):
        return None

    def select(self, table, where=None, order_by=None, limit=None, desc=False):
        self._check()
        with self._lock:
            rows = [copy.deepcopy(r) for r in self.tables[table] if _match(r, where)]
        if order_by:
            keys = order_by if isinstance(order_by, (list, tuple)) else [order_by]
            rows.sort(key=lambda r: tuple((r.get(k) is None, r.get(k) if r.get(k) is not None else "") for k in keys), reverse=desc)
        return rows[:limit] if limit else rows

    def insert(self, table, row, ignore_conflict_on: tuple | None = None):
        self._check()
        spec = LB_BY_NAME[table]
        with self._lock:
            r = {c: None for c, _t, _ in spec["columns"]}
            r.update(copy.deepcopy(row))
            serial = spec.get("serial")
            if serial and r.get(serial) is None:
                r[serial] = next(self._ids[table])
            pk = tuple(r[k] for k in spec["pk"])
            if any(tuple(x[k] for k in spec["pk"]) == pk for x in self.tables[table]):
                if ignore_conflict_on:
                    return None
                raise Conflict(f"duplicate key in {table}: {pk}")
            if ignore_conflict_on and any(all(x.get(k) == r.get(k) for k in ignore_conflict_on) for x in self.tables[table]):
                return None
            if table == "mapping_entry" and r.get("status") in ("APPROVED", "PENDING"):
                if any(x["mapping_type"] == r["mapping_type"] and x["source_key"] == r["source_key"]
                       and x["status"] in ("APPROVED", "PENDING") for x in self.tables[table]):
                    raise Conflict("a live mapping already exists for this source value")
            self.tables[table].append(r)
            return copy.deepcopy(r)

    def update(self, table, where, changes) -> int:
        self._check()
        n = 0
        with self._lock:
            for r in self.tables[table]:
                if _match(r, where):
                    if table == "mapping_entry" and changes.get("status") in ("APPROVED", "PENDING"):
                        key = (r["mapping_type"], changes.get("source_key", r["source_key"]))
                        if any(x is not r and (x["mapping_type"], x["source_key"]) == key and x["status"] in ("APPROVED", "PENDING")
                               for x in self.tables[table]):
                            raise Conflict("a live mapping already exists for this source value")
                    r.update(copy.deepcopy(changes))
                    n += 1
        return n

    def delete(self, table, where) -> int:
        self._check()
        with self._lock:
            before = len(self.tables[table])
            self.tables[table] = [r for r in self.tables[table] if not _match(r, where)]
            return before - len(self.tables[table])

    def count(self, table, where=None) -> int:
        return len(self.select(table, where))

    @contextmanager
    def tx(self):
        self._check()
        with self._lock:
            snapshot = copy.deepcopy(self.tables)
            try:
                yield self
            except Exception:
                self.tables = snapshot
                raise

    def healthy(self) -> bool:
        return not self.fail


class PgStore:
    """Lakebase Postgres implementation."""

    kind = "lakebase"

    def __init__(self, cfg, workspace_client_factory):
        self.cfg = cfg
        self._wc = workspace_client_factory
        self._pool = None
        self._pool_lock = threading.Lock()
        self._token: tuple[str, float] | None = None
        self.schema = cfg.pg_schema
        self.last_error: str | None = None

    # ── connection management ──────────────────────────────────────────────────────────────────
    def _password(self) -> str:
        if self._token and time.time() < self._token[1]:
            return self._token[0]
        w = self._wc()
        cred = w.postgres.generate_database_credential(endpoint=self.cfg.lakebase_endpoint)
        self._token = (cred.token, time.time() + 50 * 60)
        return cred.token

    def _conn_kwargs(self) -> dict:
        w = self._wc()
        ep = w.postgres.get_endpoint(name=self.cfg.lakebase_endpoint)
        host = ep.status.hosts.host
        user = os.getenv("PGUSER") or os.getenv("DATABRICKS_CLIENT_ID") or w.current_user.me().user_name
        kw = {"host": host, "dbname": self.cfg.pg_database, "user": user, "sslmode": "require", "connect_timeout": 10,
              "application_name": self.cfg.app_name}
        if sys.platform == "darwin":
            try:
                ip = subprocess.run(["dig", "+short", host], capture_output=True, text=True, timeout=10).stdout.split()
                ip = [x for x in ip if x[0].isdigit()]
                if ip:
                    kw["hostaddr"] = ip[-1]
            except Exception:
                pass
        return kw

    def _get_pool(self):
        if self._pool is not None:
            return self._pool
        with self._pool_lock:
            if self._pool is not None:
                return self._pool
            import psycopg
            from psycopg.rows import dict_row
            from psycopg_pool import ConnectionPool

            store = self

            class TokenConnection(psycopg.Connection):
                @classmethod
                def connect(cls, conninfo="", **kwargs):
                    kwargs["password"] = store._password()
                    return super().connect(conninfo, **kwargs)

            self._pool = ConnectionPool(kwargs={**self._conn_kwargs(), "row_factory": dict_row}, connection_class=TokenConnection,
                                        min_size=1, max_size=6, max_lifetime=3000, timeout=20,
                                        check=ConnectionPool.check_connection, open=True, name="uc13")
            return self._pool

    @contextmanager
    def _conn(self, conn=None):
        if conn is not None:
            yield conn
            return
        try:
            pool = self._get_pool()
        except Exception as e:
            self.last_error = f"{type(e).__name__}: {e}"
            raise StoreUnavailable(self.last_error) from e
        try:
            with pool.connection() as c:
                yield c
        except StoreUnavailable:
            raise
        except Exception as e:
            import psycopg
            if isinstance(e, psycopg.errors.UniqueViolation):
                raise Conflict(str(e).split("\n")[0]) from e
            if isinstance(e, (psycopg.OperationalError, psycopg.InterfaceError)) or e.__class__.__name__ == "PoolTimeout":
                self.last_error = f"{type(e).__name__}: {e}"
                raise StoreUnavailable(self.last_error) from e
            raise

    def migrate(self):
        with self._conn() as c:
            for stmt in ddl_statements(self.schema):
                c.execute(stmt)
            # let the deployer's workspace identity (databricks_superuser) inspect the SP-owned schema
            for g in (f'GRANT USAGE ON SCHEMA "{self.schema}" TO databricks_superuser',
                      f'GRANT SELECT ON ALL TABLES IN SCHEMA "{self.schema}" TO databricks_superuser',
                      f'ALTER DEFAULT PRIVILEGES IN SCHEMA "{self.schema}" GRANT SELECT ON TABLES TO databricks_superuser'):
                try:
                    c.execute(g)
                except Exception as e:  # not fatal: only affects out-of-app inspection
                    log.warning("grant skipped: %s", e)
                    c.rollback()

    # ── generic table API ─────────────────────────────────────────────────────────────────────
    def _fq(self, table):
        return f'"{self.schema}"."{table}"'

    def _adapt(self, table, row: dict) -> dict:
        from psycopg.types.json import Jsonb
        jc = JSON_COLUMNS.get(table, set())
        return {k: (Jsonb(v) if k in jc and v is not None else v) for k, v in row.items()}

    def _where(self, where):
        parts, params = [], []
        for k, v in (where or {}).items():
            if isinstance(v, tuple):
                op, val = v
                if op == "in":
                    parts.append(f'"{k}" = ANY(%s)')
                    params.append(list(val))
                else:
                    parts.append(f'"{k}" {op} %s')
                    params.append(val)
            elif v is None:
                parts.append(f'"{k}" IS NULL')
            else:
                parts.append(f'"{k}" = %s')
                params.append(v)
        return (" WHERE " + " AND ".join(parts)) if parts else "", params

    def select(self, table, where=None, order_by=None, limit=None, desc=False, conn=None):
        w, p = self._where(where)
        sql = f"SELECT * FROM {self._fq(table)}{w}"
        if order_by:
            keys = order_by if isinstance(order_by, (list, tuple)) else [order_by]
            sql += " ORDER BY " + ", ".join(f'"{k}" {"DESC" if desc else "ASC"}' for k in keys)
        if limit:
            sql += f" LIMIT {int(limit)}"
        with self._conn(conn) as c:
            rows = c.execute(sql, p).fetchall()
        return [_plain(r) for r in rows]

    def insert(self, table, row, ignore_conflict_on: tuple | None = None, conn=None):
        row = self._adapt(table, row)
        cols = list(row)
        sql = (f"INSERT INTO {self._fq(table)} ({', '.join(chr(34) + c + chr(34) for c in cols)}) "
               f"VALUES ({', '.join(['%s'] * len(cols))})")
        if ignore_conflict_on:
            sql += " ON CONFLICT DO NOTHING"
        sql += " RETURNING *"
        with self._conn(conn) as c:
            r = c.execute(sql, [row[k] for k in cols]).fetchone()
        return _plain(r) if r else None

    def update(self, table, where, changes, conn=None) -> int:
        changes = self._adapt(table, changes)
        w, p = self._where(where)
        sets = ", ".join(f'"{k}" = %s' for k in changes)
        with self._conn(conn) as c:
            cur = c.execute(f"UPDATE {self._fq(table)} SET {sets}{w}", list(changes.values()) + p)
            return cur.rowcount

    def delete(self, table, where, conn=None) -> int:
        w, p = self._where(where)
        with self._conn(conn) as c:
            return c.execute(f"DELETE FROM {self._fq(table)}{w}", p).rowcount

    def count(self, table, where=None, conn=None) -> int:
        w, p = self._where(where)
        with self._conn(conn) as c:
            return int(c.execute(f"SELECT count(*) AS n FROM {self._fq(table)}{w}", p).fetchone()["n"])

    def query(self, sql: str, params=None) -> list[dict]:
        with self._conn() as c:
            return [_plain(r) for r in c.execute(sql, params or []).fetchall()]

    @contextmanager
    def tx(self):
        with self._conn() as c:
            with c.transaction():
                yield _TxView(self, c)

    def healthy(self) -> bool:
        try:
            with self._conn() as c:
                c.execute("SELECT 1")
            return True
        except Exception:
            return False


class _TxView:
    """The PgStore API bound to one connection inside a transaction."""

    kind = "lakebase"

    def __init__(self, store: PgStore, conn):
        self.s, self.c = store, conn

    def select(self, *a, **k):
        return self.s.select(*a, conn=self.c, **k)

    def insert(self, *a, **k):
        return self.s.insert(*a, conn=self.c, **k)

    def update(self, *a, **k):
        return self.s.update(*a, conn=self.c, **k)

    def delete(self, *a, **k):
        return self.s.delete(*a, conn=self.c, **k)

    def count(self, *a, **k):
        return self.s.count(*a, conn=self.c, **k)


def _plain(r: dict | None) -> dict | None:
    if r is None:
        return None
    out = {}
    for k, v in r.items():
        if isinstance(v, Decimal):
            v = float(v)
        out[k] = v
    return out


def jsonable(v):
    if isinstance(v, datetime):
        return v.isoformat()
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, dict):
        return {k: jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [jsonable(x) for x in v]
    return v


def dumps(v) -> str:
    return json.dumps(jsonable(v))
