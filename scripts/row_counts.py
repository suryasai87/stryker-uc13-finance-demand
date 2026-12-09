"""Row counts of every UC table and Lakebase table this app created (acceptance: each 1-100)."""
import pathlib, subprocess, sys
ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app")); sys.path.insert(0, str(ROOT / "scripts"))
from uc13.lakebase_schema import LB_TABLES  # noqa: E402
from uc13.schema_spec import TABLES  # noqa: E402
from lb_query import query  # noqa: E402
import os
sql = " UNION ALL ".join(f"SELECT '{t['name']}' AS t, count(*) AS n FROM serverless_stable_bico5u_catalog.stryker_uc13_finance_demand.{t['name']}" for t in TABLES)
out = subprocess.run([str(ROOT / ".venv/bin/python"), str(ROOT / "scripts/sql.py"), sql], capture_output=True, text=True, env={**os.environ, "DATABRICKS_CONFIG_PROFILE": ""}).stdout.splitlines()[1:]
bad = 0
print("UNITY CATALOG serverless_stable_bico5u_catalog.stryker_uc13_finance_demand")
for line in out:
    t, n = [x.strip() for x in line.split("|")]
    ok = 1 <= int(n) <= 100
    bad += not ok
    print(f"  {'ok ' if ok else 'BAD'} {t:36s} {n:>4}")
print("LAKEBASE databricks_postgres.stryker_uc13_finance_demand")
for t in LB_TABLES:
    n = query(f'SELECT count(*) AS n FROM "stryker_uc13_finance_demand"."{t["name"]}"')[0]["n"]
    ok = 1 <= n <= 100
    bad += not ok
    print(f"  {'ok ' if ok else 'BAD'} {t['name']:36s} {n:>4}")
print(f"{len(TABLES)} UC + {len(LB_TABLES)} Lakebase tables, {bad} outside 1-100")
sys.exit(1 if bad else 0)
