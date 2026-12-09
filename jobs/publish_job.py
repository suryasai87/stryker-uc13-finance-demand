"""stryker-uc13-finance-demand-publish: downstream processing after a finance pack passes validation (§11).

Three steps (one task each, same file):
  land    - read the manifest the app wrote next to the submission in the UC volume; re-validate the cleansed
            values-only workbook against the approved mapping snapshot; land its rows in bronze (replace the
            period, keep the last two periods) and MERGE finance actuals / projection into silver. In rollback
            mode it restores the finance silver tables to an earlier published period from bronze instead.
  build   - conform every bronze dataset through the approved mappings, build all gold tables and run the §10
            data-quality and reconciliation checks. Gold is (re)written ONLY if no CRITICAL check fails, so
            reporting outputs keep their last successfully validated data otherwise. Writes gold_dq_results and
            ops_publish_runs.
  record  - (run_if ALL_DONE) records a FAILED run if an earlier task failed before writing its outcome.

Every write is idempotent (period replace / key MERGE / INSERT OVERWRITE), so a task retry or a re-run of the
same manifest never duplicates records. Exits only on error (a Python task's sys.exit(0) counts as FAILED).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone


def _bootstrap_path(root: str | None):
    here = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
    for cand in filter(None, [root and os.path.join(root, "app"), os.path.join(here, "..", "app")]):
        if os.path.isdir(os.path.join(cand, "uc13")):
            sys.path.insert(0, os.path.abspath(cand))
            return
    raise RuntimeError("uc13 package not found next to the job")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--step", required=True, choices=["land", "build", "record"])
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--catalog", required=True)
    ap.add_argument("--schema", required=True)
    ap.add_argument("--root", default=None)
    args = ap.parse_args(argv)
    _bootstrap_path(args.root)

    from pyspark.sql import SparkSession
    from pyspark.sql import types as T

    from uc13 import gold, pipeline, workbook
    from uc13.mapping import MappingIndex
    from uc13.schema_spec import BY_NAME, GOLD_TABLES
    from uc13.typing_uc import col_types, spark_value

    spark = SparkSession.builder.getOrCreate()
    fq = lambda t: f"`{args.catalog}`.`{args.schema}`.`{t}`"  # noqa: E731
    now = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
    with open(args.manifest) as fh:
        man = json.load(fh)
    period, sub_id, version = man["period"], man["submission_id"], int(man["version"])
    mode = man.get("mode", "publish")
    publish_key = man["publish_key"]
    index = MappingIndex(man["mapping_snapshot"])
    print(f"[{args.step}] run {args.run_id} mode={mode} period={period} submission={sub_id} v{version} key={publish_key}")

    def spark_type(ty: str):
        if ty.startswith("DECIMAL"):
            p, s = ty[8:-1].split(",")
            return T.DecimalType(int(p), int(s))
        return {"STRING": T.StringType(), "INT": T.IntegerType(), "BIGINT": T.LongType(), "DOUBLE": T.DoubleType(),
                "BOOLEAN": T.BooleanType(), "TIMESTAMP": T.TimestampType(), "DATE": T.DateType()}[ty]

    def read(table: str) -> list[dict]:
        return [r.asDict() for r in spark.table(fq(table)).collect()]

    def overwrite(table: str, rows: list[dict]):
        types = col_types(table)
        schema = T.StructType([T.StructField(c, spark_type(t), True) for c, t in types.items()])
        data = [tuple(spark_value(r.get(c), t) for c, t in types.items()) for r in rows]
        df = spark.createDataFrame(data, schema)
        view = f"v_{table}_{args.run_id}".replace("-", "_")
        df.createOrReplaceTempView(view)
        spark.sql(f"INSERT OVERWRITE TABLE {fq(table)} SELECT * FROM {view}")
        print(f"  wrote {len(rows):3d} rows -> {table}")

    def record(status: str, message: str, checks: list[dict] | None, tables: int, rows: int, started: datetime):
        checks = checks or []
        existing = [r for r in read("ops_publish_runs") if r["publish_run_id"] != args.run_id]
        row = {"publish_run_id": args.run_id, "publish_key": publish_key, "submission_id": sub_id, "version": version,
               "reporting_period": period, "mode": mode, "status": status, "message": message[:900],
               "checks_passed": sum(c["status"] == "PASS" for c in checks), "checks_warned": sum(c["status"] == "WARN" for c in checks),
               "checks_failed": sum(c["status"] == "FAIL" for c in checks), "tables_written": tables, "rows_written": rows,
               "started_at": started, "finished_at": datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)}
        keep = sorted(existing, key=lambda r: str(r["started_at"]), reverse=True)[:49]
        overwrite("ops_publish_runs", keep + [row])

    if args.step == "land":
        fin = {t: read(t) for t in ("silver_fin_actuals_fy2025", "silver_fin_actuals_fy2026", "silver_fin_projection")}
        bronze_fin = read("bronze_finance_workbook_rows")
        if mode == "rollback":
            # restore the finance silver tables to `period` from the landed rows of that period's latest version
            fin["silver_fin_actuals_fy2026"] = [r for r in fin["silver_fin_actuals_fy2026"] if r["month"] <= period]
            rows = [r for r in bronze_fin if r["reporting_period"] == period]
            if not rows:
                raise RuntimeError(f"no landed finance rows for {period}; cannot roll back")
            pack = _pack_from_bronze(rows)
            src = rows[0]["submission_id"]
            fin = pipeline.apply_finance_pack(fin, pack, period, src)
            bronze_fin = [r for r in bronze_fin if r["reporting_period"] <= period]
        else:
            with open(man["cleansed_path"], "rb") as fh:
                cleansed = fh.read()
            pack = workbook.extract_records(cleansed, index, period)      # raises if it no longer validates
            fin = pipeline.apply_finance_pack(fin, pack, period, sub_id)
            landed = pipeline.bronze_finance_rows(pack, sub_id, version, period, now.isoformat())
            keep_periods = sorted({r["reporting_period"] for r in bronze_fin if r["reporting_period"] != period} | {period})[-2:]
            bronze_fin = [r for r in bronze_fin if r["reporting_period"] != period and r["reporting_period"] in keep_periods] + landed
        overwrite("bronze_finance_workbook_rows", bronze_fin)
        for t, rows in fin.items():
            overwrite(t, rows)
        overwrite("silver_ref_business_mapping", pipeline.mapping_snapshot_rows(man["mapping_snapshot"]))
        print(f"[land] finance pack for {period} landed; actual rows FY26={len(fin['silver_fin_actuals_fy2026'])}")
        return

    if args.step == "build":
        started = now
        try:
            bronze_names = [n for n in BY_NAME if n.startswith("bronze_") and n != "bronze_finance_workbook_rows"]
            bronze = {n: read(n) for n in bronze_names}
            silver_ops, findings, resolved = pipeline.standardize(bronze, index)
            fin = {t: read(t) for t in ("silver_fin_actuals_fy2025", "silver_fin_actuals_fy2026", "silver_fin_projection")}
            landed = [r for r in read("bronze_finance_workbook_rows") if r["reporting_period"] == period]
            pack = _pack_from_bronze(landed) if landed else None
            silver = {**silver_ops, **fin}
            gold_tables, checks = gold.build(silver, {"period": period, "publish_run_id": args.run_id,
                                                      "published_at": now.isoformat(), "pack": pack,
                                                      "mapping_findings": findings, "mapping_resolved": resolved,
                                                      "submission_id": sub_id})
            failed = gold.critical_failures(checks)
            dq_old = [r for r in read("gold_dq_results") if r["publish_run_id"] != args.run_id]
            recent_runs = sorted({(str(r["checked_at"]), r["publish_run_id"]) for r in dq_old}, reverse=True)[:5]
            keep_ids = {rid for _t, rid in recent_runs}
            dq_rows = [r for r in dq_old if r["publish_run_id"] in keep_ids] + [
                {**c, "publish_run_id": args.run_id, "publish_key": publish_key, "checked_at": now} for c in checks]
            overwrite("gold_dq_results", dq_rows)
            if failed:
                msg = "Publish blocked by critical DQ checks: " + ", ".join(c["check_code"] for c in failed) + \
                      ". Reporting outputs keep their last successfully validated data."
                record("FAILED", msg, checks, 0, 0, started)
                raise RuntimeError(msg)
            n_rows = 0
            for name, rows in silver_ops.items():
                overwrite(name, rows)
            for name in GOLD_TABLES:
                overwrite(name, gold_tables[name])
                n_rows += len(gold_tables[name])
            record("SUCCEEDED", f"Published finance period {period} ({sub_id} v{version}); {len(GOLD_TABLES)} gold tables refreshed; "
                   f"{sum(c['status'] == 'PASS' for c in checks)}/{len(checks)} checks passed.", checks, len(GOLD_TABLES), n_rows, started)
            print(f"[build] SUCCEEDED: {n_rows} gold rows")
        except Exception as e:
            if not any(r["publish_run_id"] == args.run_id for r in read("ops_publish_runs")):
                record("FAILED", f"{type(e).__name__}: {e}", None, 0, 0, started)
            raise
        return

    if args.step == "record":
        if not any(r["publish_run_id"] == args.run_id for r in read("ops_publish_runs")):
            record("FAILED", "An earlier task failed before the build step recorded an outcome (see the job run).", None, 0, 0, now)
            print("[record] recorded FAILED outcome")
        else:
            print("[record] outcome already recorded by the build step")


def _pack_from_bronze(rows: list[dict]) -> dict:
    from decimal import Decimal
    latest_v = max(int(r["version"]) for r in rows)
    rows = [r for r in rows if int(r["version"]) == latest_v]
    out = {"actuals": [], "budget": [], "projection": [], "summary": []}
    key = {"Actuals": "actuals", "Budget": "budget", "Projection": "projection", "Finance Summary": "summary"}
    for r in sorted(rows, key=lambda x: (x["worksheet"], int(x["record_no"]))):
        rec = json.loads(r["record_json"])
        for k in ("net_sales", "vmc", "cts", "gross_sales", "deductions", "actual", "budget"):
            if rec.get(k) is not None:
                rec[k] = Decimal(str(rec[k]))
        out[key[r["worksheet"]]].append(rec)
    return out


if __name__ == "__main__":
    main()
