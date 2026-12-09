"""Type coercion between Python values and the UC table spec (SQL literals for seeding, typed rows from the
Statement Execution API, Spark schemas for the publish job)."""
from __future__ import annotations

from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal

from .schema_spec import BY_NAME


def col_types(table: str) -> dict[str, str]:
    return {n: t for n, t, _c in BY_NAME[table]["columns"]}


def literal(v, ty: str) -> str:
    if v is None:
        return "NULL"
    if ty.startswith("DECIMAL"):
        scale = int(ty.split(",")[1].rstrip(")"))
        return str(Decimal(str(v)).quantize(Decimal(1).scaleb(-scale), rounding=ROUND_HALF_UP))
    if ty in ("INT", "BIGINT"):
        return str(int(v))
    if ty == "DOUBLE":
        return repr(float(v))
    if ty == "BOOLEAN":
        return "true" if v else "false"
    if ty == "TIMESTAMP":
        s = v.isoformat(sep=" ") if isinstance(v, datetime) else str(v).replace("T", " ")
        return f"TIMESTAMP'{s[:19]}'"
    if ty == "DATE":
        return f"DATE'{v.isoformat() if isinstance(v, date) else str(v)[:10]}'"
    return "'" + str(v).replace("\\", "\\\\").replace("'", "\\'") + "'"


def insert_sql(fqn: str, table: str, rows: list[dict]) -> str:
    types = col_types(table)
    cols = list(types)
    vals = ",\n".join("(" + ", ".join(literal(r.get(c), types[c]) for c in cols) + ")" for r in rows)
    return f"INSERT INTO {fqn} ({', '.join('`' + c + '`' for c in cols)}) VALUES\n{vals}"


def coerce(v, ty: str):
    """Statement Execution API values arrive as strings: convert per the spec type."""
    if v is None:
        return None
    if ty.startswith("DECIMAL"):
        return Decimal(str(v))
    if ty in ("INT", "BIGINT"):
        return int(v)
    if ty == "DOUBLE":
        return float(v)
    if ty == "BOOLEAN":
        return v if isinstance(v, bool) else str(v).lower() == "true"
    if ty == "TIMESTAMP":
        return str(v).replace(" ", "T")[:19]
    return v


def typed_rows(table: str, columns: list[str], data: list[list]) -> list[dict]:
    types = col_types(table)
    return [{c: coerce(v, types.get(c, "STRING")) for c, v in zip(columns, row)} for row in data]


def spark_value(v, ty: str):
    if v is None:
        return None
    if ty.startswith("DECIMAL"):
        scale = int(ty.split(",")[1].rstrip(")"))
        return Decimal(str(v)).quantize(Decimal(1).scaleb(-scale), rounding=ROUND_HALF_UP)
    if ty in ("INT", "BIGINT"):
        return int(v)
    if ty == "DOUBLE":
        return float(v)
    if ty == "BOOLEAN":
        return bool(v)
    if ty == "TIMESTAMP":
        return v if isinstance(v, datetime) else datetime.fromisoformat(str(v)[:19])
    return str(v)
