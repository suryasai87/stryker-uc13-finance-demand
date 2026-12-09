"""Adapters to the Databricks platform the app runs on: UC volume files, the publish job and the SQL warehouse.
Each has an in-memory twin used by the offline tests (and the synthetic fallback for UC reads)."""
from __future__ import annotations

import io
import logging
import threading
import time
from functools import lru_cache

from .config import Config
from .typing_uc import typed_rows

log = logging.getLogger("uc13.platform")


class PlatformUnavailable(RuntimeError):
    pass


def workspace_client_factory(cfg: Config):
    lock = threading.Lock()
    holder: dict = {}

    def get():
        with lock:
            if "w" not in holder:
                from databricks.sdk import WorkspaceClient
                holder["w"] = WorkspaceClient(profile=cfg.profile) if cfg.profile else WorkspaceClient()
            return holder["w"]
    return get


# ── files ─────────────────────────────────────────────────────────────────────────────────────────
class VolumeFiles:
    def __init__(self, wc):
        self._wc = wc

    def put(self, path: str, content: bytes):
        try:
            self._wc().files.upload(path, io.BytesIO(content), overwrite=True)
        except Exception as e:
            raise PlatformUnavailable(f"UC volume write failed: {type(e).__name__}: {e}") from e

    def get(self, path: str) -> bytes:
        try:
            return self._wc().files.download(path).contents.read()
        except Exception as e:
            raise PlatformUnavailable(f"UC volume read failed: {type(e).__name__}: {e}") from e


# ── jobs ──────────────────────────────────────────────────────────────────────────────────────────
class JobRunner:
    def __init__(self, wc, job_id: str):
        self._wc, self.job_id = wc, job_id

    def run(self, manifest_path: str) -> str:
        if not self.job_id:
            raise PlatformUnavailable("PUBLISH_JOB_ID is not configured")
        try:
            r = self._wc().jobs.run_now(job_id=int(self.job_id), job_parameters={"manifest_path": manifest_path})
            return str(r.run_id)
        except Exception as e:
            raise PlatformUnavailable(f"could not trigger the publish job: {type(e).__name__}: {e}") from e

    def state(self, run_id: str) -> dict:
        """{'terminal': bool, 'result': SUCCESS|FAILED|..., 'message': str, 'url': str, 'tasks': [...]}"""
        try:
            r = self._wc().jobs.get_run(run_id=int(run_id))
        except Exception as e:
            raise PlatformUnavailable(f"could not read job run {run_id}: {e}") from e
        st = r.state
        life = st.life_cycle_state.value if st and st.life_cycle_state else "UNKNOWN"
        res = st.result_state.value if st and st.result_state else None
        return {"terminal": life in ("TERMINATED", "SKIPPED", "INTERNAL_ERROR"), "life_cycle": life, "result": res,
                "message": (st.state_message if st else "") or "", "url": r.run_page_url,
                "tasks": [{"task_key": t.task_key, "state": (t.state.result_state.value if t.state and t.state.result_state else
                                                           (t.state.life_cycle_state.value if t.state and t.state.life_cycle_state else None))}
                          for t in (r.tasks or [])]}


# ── warehouse (UC reads) ─────────────────────────────────────────────────────────────────────────
class Warehouse:
    """Typed reads of the UC tables through the SQL warehouse, cached for ``ttl`` seconds (invalidate on publish)."""

    def __init__(self, wc, cfg: Config, ttl: int = 120):
        self._wc, self.cfg, self.ttl = wc, cfg, ttl
        self._cache: dict[str, tuple[float, object]] = {}
        self._lock = threading.Lock()
        self.last_error: str | None = None

    def invalidate(self):
        with self._lock:
            self._cache.clear()

    def _exec(self, sql: str) -> tuple[list[str], list[list]]:
        from databricks.sdk.service.sql import StatementState
        if not self.cfg.warehouse_id:
            raise PlatformUnavailable("WAREHOUSE_ID is not configured")
        w = self._wc()
        try:
            r = w.statement_execution.execute_statement(warehouse_id=self.cfg.warehouse_id, statement=sql, wait_timeout="30s")
            deadline = time.time() + 60
            while r.status.state in (StatementState.PENDING, StatementState.RUNNING) and time.time() < deadline:
                time.sleep(1.5)
                r = w.statement_execution.get_statement(r.statement_id)
        except Exception as e:
            self.last_error = f"{type(e).__name__}: {e}"
            raise PlatformUnavailable(self.last_error) from e
        if r.status.state != StatementState.SUCCEEDED:
            self.last_error = r.status.error.message if r.status.error else str(r.status.state)
            raise PlatformUnavailable(f"warehouse statement failed: {self.last_error}")
        cols = [c.name for c in r.manifest.schema.columns]
        data = r.result.data_array if r.result and r.result.data_array else []
        return cols, data

    def table(self, name: str, where: str = "", fresh: bool = False) -> list[dict]:
        key = f"t:{name}:{where}"
        with self._lock:
            hit = self._cache.get(key)
        if hit and not fresh and time.time() - hit[0] < self.ttl:
            return hit[1]
        cols, data = self._exec(f"SELECT * FROM {self.cfg.fq(name)}" + (f" WHERE {where}" if where else ""))
        rows = typed_rows(name, cols, data)
        with self._lock:
            self._cache[key] = (time.time(), rows)
        return rows

    def query(self, sql: str, fresh: bool = False) -> list[dict]:
        key = f"q:{sql}"
        with self._lock:
            hit = self._cache.get(key)
        if hit and not fresh and time.time() - hit[0] < self.ttl:
            return hit[1]
        cols, data = self._exec(sql)
        rows = [dict(zip(cols, r)) for r in data]
        with self._lock:
            self._cache[key] = (time.time(), rows)
        return rows


class MemoryWarehouse:
    """Offline twin backed by the in-process synthetic UC state."""

    def __init__(self, tables: dict[str, list[dict]] | None = None):
        from . import synthetic
        self.tables = tables if tables is not None else synthetic.uc_state()
        self.fail = False
        self.last_error = None

    def invalidate(self):
        return None

    def table(self, name, where="", fresh=False):
        if self.fail:
            raise PlatformUnavailable("memory warehouse unavailable")
        rows = [dict(r) for r in self.tables.get(name, [])]
        if where:
            k, v = where.split("=", 1)
            rows = [r for r in rows if str(r.get(k.strip())) == v.strip().strip("'")]
        return rows

    def query(self, sql, fresh=False):
        if self.fail:
            raise PlatformUnavailable("memory warehouse unavailable")
        if "row_count" in sql:
            return [{"table_name": n, "row_count": len(v)} for n, v in self.tables.items()]
        return []


@lru_cache(maxsize=1)
def _synthetic_warehouse():
    return MemoryWarehouse()
