"""The labelled synthetic fallback: the UC state the platform would hold at the published baseline (FY26 P08),
computed in-process from the deterministic seed with the SAME pipeline and gold code the publish job runs. Served
(with an amber "Synthetic" source pill) only when the warehouse cannot be reached."""
from __future__ import annotations

import pathlib
from functools import lru_cache

from . import gold, mapping, pipeline, seed, workbook
from . import reference as R

SAMPLES = pathlib.Path(__file__).resolve().parents[1] / "samples"


@lru_cache(maxsize=1)
def uc_state() -> dict[str, list[dict]]:
    ix = mapping.MappingIndex(mapping.seed_entries())
    bronze = seed.bronze_tables()
    silver, findings, resolved = pipeline.standardize(bronze, ix)
    fin = seed.finance_history()
    content = (SAMPLES / "FY26_P08_Finance_Pack_v2.xlsx").read_bytes()
    res = workbook.process(content, "FY26_P08_Finance_Pack_v2.xlsx", R.BASELINE_PUBLISHED_PERIOD, ix, [])
    pack = workbook.extract_records(res.cleansed, ix, R.BASELINE_PUBLISHED_PERIOD)
    fin = pipeline.apply_finance_pack(fin, pack, R.BASELINE_PUBLISHED_PERIOD, "FIN-2026-08-V2")
    meta = {"period": R.BASELINE_PUBLISHED_PERIOD, "publish_run_id": "synthetic", "published_at": "2026-12-01T00:00:00",
            "pack": pack, "mapping_findings": findings, "mapping_resolved": resolved, "submission_id": "FIN-2026-08-V2"}
    g, checks = gold.build({**silver, **fin}, meta)
    out = {**bronze, **silver, **fin, **g}
    out["silver_ref_business_mapping"] = pipeline.mapping_snapshot_rows(mapping.seed_entries())
    out["bronze_finance_workbook_rows"] = pipeline.bronze_finance_rows(pack, "FIN-2026-08-V2", 2, R.BASELINE_PUBLISHED_PERIOD, meta["published_at"])
    out["gold_dq_results"] = [{**c, "publish_run_id": "synthetic", "publish_key": "synthetic", "checked_at": meta["published_at"]} for c in checks]
    out["ops_publish_runs"] = [{"publish_run_id": "synthetic", "publish_key": "synthetic", "submission_id": "FIN-2026-08-V2", "version": 2,
                                "reporting_period": R.BASELINE_PUBLISHED_PERIOD, "mode": "publish", "status": "SUCCEEDED",
                                "message": "Synthetic baseline computed in-process", "checks_passed": sum(c["status"] == "PASS" for c in checks),
                                "checks_warned": sum(c["status"] == "WARN" for c in checks), "checks_failed": sum(c["status"] == "FAIL" for c in checks),
                                "tables_written": 8, "rows_written": sum(len(v) for v in g.values()), "started_at": meta["published_at"],
                                "finished_at": meta["published_at"]}]
    return out
