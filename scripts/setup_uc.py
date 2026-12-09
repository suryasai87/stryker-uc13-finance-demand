"""Create + seed the Unity Catalog side of UC-13 (run locally as the deployer; idempotent).

  uv run python scripts/setup_uc.py [--reseed] [--grant-sp <client-id>]

* schema + volume (COMMENTs), all 40 tables from uc13.schema_spec with table/column COMMENTs;
* seed rows: every bronze source dataset (deterministic seed 1313) and the finance history published before the
  demo window (FY2025, FY2026 Jan-Jul actuals, projections Jan-Aug). Silver/gold are produced by the publish job;
* the history finance packs (P07 v1, P08 v1, P08 v2) into the volume as originals + values-only cleansed copies,
  and the baseline manifest (P08 v2) the first publish run uses;
* optional UC grants for the app service principal.
"""
from __future__ import annotations

import argparse
import io
import json
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from databricks.sdk import WorkspaceClient  # noqa: E402
from databricks.sdk.service.sql import StatementState  # noqa: E402

from uc13 import mapping, pipeline, seed, workbook  # noqa: E402
from uc13.config import HISTORY, Config  # noqa: E402
from uc13.schema_spec import TABLES, ddl  # noqa: E402
from uc13.typing_uc import insert_sql  # noqa: E402

PROFILE = "fevm-serverless-stable-bico5u"


def run_sql(w: WorkspaceClient, wh: str, sql: str) -> list:
    r = w.statement_execution.execute_statement(warehouse_id=wh, statement=sql, wait_timeout="50s")
    while r.status.state in (StatementState.PENDING, StatementState.RUNNING):
        time.sleep(2)
        r = w.statement_execution.get_statement(r.statement_id)
    if r.status.state != StatementState.SUCCEEDED:
        raise RuntimeError(f"SQL failed: {r.status.error.message if r.status.error else r.status.state}\n{sql[:400]}")
    return r.result.data_array if r.result and r.result.data_array else []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reseed", action="store_true", help="CREATE OR REPLACE every table and reload the seed")
    ap.add_argument("--grant-sp", default=None, help="app service principal client id to grant")
    ap.add_argument("--skip-files", action="store_true")
    args = ap.parse_args()
    cfg = Config()
    w = WorkspaceClient(profile=PROFILE)
    wh = "caa78c73ee203340"
    run_sql(w, wh, f"CREATE SCHEMA IF NOT EXISTS {cfg.fq_schema} COMMENT 'Stryker UC-13 Unified Finance, Operations & "
                   f"Demand Planning platform: bronze sources, silver conformed, gold analytics, publish runs (app {cfg.app_name})'")
    run_sql(w, wh, f"CREATE VOLUME IF NOT EXISTS {cfg.fq_schema}.`{cfg.volume}` COMMENT 'UC-13 finance submissions: original "
                   f"workbooks (retained for audit), values-only cleansed copies, publish manifests'")
    for t in TABLES:
        stmt = ddl(cfg.catalog, cfg.schema, t)
        if args.reseed:
            stmt = stmt.replace("CREATE TABLE IF NOT EXISTS", "CREATE OR REPLACE TABLE")
        run_sql(w, wh, stmt)
    print(f"tables ready: {len(TABLES)}")

    if args.reseed:
        data = {**seed.bronze_tables(), **seed.finance_history()}
        for name, rows in data.items():
            run_sql(w, wh, insert_sql(cfg.fq(name), name, rows))
            print(f"  seeded {name}: {len(rows)}")

    if not args.skip_files:
        ix = mapping.MappingIndex(mapping.seed_entries())
        for h in HISTORY:
            content = (ROOT / "app" / "samples" / h["file"]).read_bytes()
            res = workbook.process(content, h["file"], h["period"], ix, [])
            w.files.upload(cfg.original_path(h["period"], h["submission_id"], h["file"]), io.BytesIO(content), overwrite=True)
            w.files.upload(cfg.cleansed_path(h["period"], h["submission_id"], h["file"]), io.BytesIO(res.cleansed), overwrite=True)
            print(f"  uploaded {h['submission_id']} ({'passes' if res.passed else str(res.blocking) + ' blocking'})")
        base = next(h for h in HISTORY if h["submission_id"] == "FIN-2026-08-V2")
        manifest = {"mode": "publish", "submission_id": base["submission_id"], "version": base["version"],
                    "period": base["period"], "publish_key": f"{base['submission_id']}:baseline",
                    "cleansed_path": cfg.cleansed_path(base["period"], base["submission_id"], base["file"]),
                    "mapping_snapshot": [e for e in mapping.seed_entries() if e["status"] == "APPROVED"],
                    "requested_by": "setup (baseline publish)"}
        w.files.upload(cfg.baseline_manifest, io.BytesIO(json.dumps(manifest, default=str).encode()), overwrite=True)
        print(f"  baseline manifest -> {cfg.baseline_manifest}")
        _ = pipeline  # imported so a broken pipeline module fails setup early

    if args.grant_sp:
        sp = args.grant_sp
        for g in (f"GRANT USE CATALOG ON CATALOG `{cfg.catalog}` TO `{sp}`",
                  f"GRANT USE SCHEMA, SELECT ON SCHEMA {cfg.fq_schema} TO `{sp}`",
                  f"GRANT READ VOLUME, WRITE VOLUME ON VOLUME {cfg.fq_schema}.`{cfg.volume}` TO `{sp}`"):
            run_sql(w, wh, g)
            print(f"  {g}")


if __name__ == "__main__":
    main()
