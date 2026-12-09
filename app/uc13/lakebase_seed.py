"""Seed-if-empty for the Lakebase operational schema (run by the app's service principal at startup, so the SP owns
everything). Deterministic: the history submissions are produced by running the real processor over the shipped
history workbooks, so their checks and issues are exactly what the engine reports. No e-mail addresses are seeded:
seeded actors are persona labels; real identities only ever come from the request.
"""
from __future__ import annotations

import pathlib
from datetime import timedelta

from . import mapping as M
from . import reference as R
from . import workbook as W
from .config import HISTORY, Config
from .store import now

SAMPLES = pathlib.Path(__file__).resolve().parents[1] / "samples"
SEED_ACTOR = {"finance": "Finance Operations (seed persona)", "owner": "Mapping governance board (seed persona)",
              "system": "system"}

DATASETS = [
    ("finance_workbooks", "Monthly Finance Workbooks", "Actuals, Budget, Projection and operational financial measures", "FINANCE_SUBMITTER", "Finance pack (Excel)", "Monthly", "country x BU x month", "bronze_finance_workbook_rows", 1),
    ("demand_plan", "Demand Planning Data", "Monthly forecast revenue and volume across forecast submissions (L0/L1/L2)", "DEMAND_PLANNER", "SAP IBP", "Monthly", "market x SKU x month x submission", "bronze_demand_plan", 1),
    ("actual_sales", "Actual Sales", "Historical sales revenue and quantities", "REPORTING_ADMIN", "SAP ECC", "Monthly", "country x SKU x month", "bronze_sales_fy2026", 1),
    ("budget", "Financial Budget", "Approved annual financial targets with monthly phasing", "FINANCE_SUBMITTER", "Anaplan", "Annual (monthly phasing)", "country x BU x month", "bronze_budget", 12),
    ("projection", "Financial Projection", "Latest financial expectations for the reporting period", "FINANCE_SUBMITTER", "Finance pack (Excel)", "Monthly", "country x BU x month", "bronze_finance_workbook_rows", 1),
    ("lrfp", "Long Range Financial Plan", "Future financial targets and growth expectations", "FINANCE_SUBMITTER", "Anaplan", "Annual", "country x BU x year", "bronze_lrfp", 12),
    ("adjustments", "Forecast Adjustments", "Business-driven adjustments to demand forecasts (no SKU)", "DEMAND_PLANNER", "SAP IBP", "Monthly", "market x franchise x BU x month", "bronze_forecast_adjustments", 1),
    ("inventory", "Inventory Data", "Inventory quantities, values and stock classifications", "REPORTING_ADMIN", "SAP ECC (MM)", "Monthly", "plant x SKU x month-end", "bronze_inventory", 1),
    ("eo_inventory", "Excess & Obsolete Inventory", "Inventory exposure and provisions", "FINANCE_SUBMITTER", "Controllership reserve review", "Monthly", "SKU x month-end", "bronze_eo_inventory", 1),
    ("backorders", "Backorder Data", "Outstanding customer orders and backorder performance", "DEMAND_PLANNER", "SAP ECC (SD)", "Monthly", "country x SKU x month-end", "bronze_backorders", 1),
    ("planning_performance", "Demand Planning Performance", "Forecast accuracy, bias and NRP accuracy", "DEMAND_PLANNER", "SAP IBP analytics", "Monthly", "BU x month", "bronze_planning_performance", 1),
    ("product_master", "Product Master", "SKU, product hierarchy, franchise and BU attributes", "MAPPING_OWNER", "SAP MDG", "On change", "SKU", "bronze_product_master", 99),
    ("business_mapping", "Business Mapping Data", "Standardised measures, geographical and product hierarchy mappings", "MAPPING_OWNER", "This app (Lakebase)", "On change", "mapping entry", "silver_ref_business_mapping", 99),
    ("npi", "NPI Data", "Identification and classification of New Product Introductions", "DEMAND_PLANNER", "NPI governance tracker", "On change", "SKU", "bronze_npi_register", 99),
]


def mapping_rows(t0) -> list[dict]:
    rows = []
    for e in M.seed_entries():
        pending = e["status"] == "PENDING"
        rows.append({
            "mapping_type": e["mapping_type"], "source_value": e["source_value"], "source_key": M._norm(e["source_value"]),
            "canonical_value": e["canonical_value"], "canonical_code": e["canonical_code"], "parent_code": e.get("parent_code"),
            "attributes": e.get("attributes") or {}, "is_canonical": bool(e.get("is_canonical")), "source_system": e.get("source_system"),
            "status": e["status"], "owner_role": M.OWNER_ROLE,
            "proposed_by": "validation engine (FIN-2026-08-V1)" if pending else SEED_ACTOR["owner"],
            "proposed_at": t0 - timedelta(days=6 if pending else 340),
            "decided_by": None if pending else SEED_ACTOR["owner"], "decided_at": None if pending else t0 - timedelta(days=338),
            "decision_reason": None if pending else "Go-live reference load", "origin_submission_id": "FIN-2026-08-V1" if pending else None,
            "confidence": 0.84 if pending else None, "version": 1, "updated_at": t0 - timedelta(days=6 if pending else 338)})
    return rows


def seed(store, cfg: Config, baseline_run_id: str | None = None) -> dict:
    """Insert the seed when the schema is empty. Returns counts. Idempotent (skips non-empty tables)."""
    t0 = now()
    counts = {}
    if store.count("mapping_entry") == 0:
        ids = {}
        for r in mapping_rows(t0):
            ins = store.insert("mapping_entry", r)
            ids[(r["mapping_type"], r["source_key"])] = ins["mapping_id"]
        pend = ids[("HEADER", M._norm("Cost-to-Serve USD"))]
        store.insert("mapping_change", {"mapping_id": None, "at": t0 - timedelta(days=338), "actor": SEED_ACTOR["owner"], "action": "SEED",
                                        "before": None, "after": {"entries": len(ids) - 1}, "reason": "Go-live reference load of approved mappings"})
        hist_alias = ids[("BUSINESS_UNIT", M._norm("Surgical Instruments"))]
        store.insert("mapping_change", {"mapping_id": hist_alias, "at": t0 - timedelta(days=120), "actor": SEED_ACTOR["owner"], "action": "APPROVE",
                                        "before": None, "after": {"source_value": "Surgical Instruments", "canonical_value": "Instruments"},
                                        "reason": "BU renamed in FY25; Anaplan budget still uses the historical name"})
        store.insert("mapping_change", {"mapping_id": pend, "at": t0 - timedelta(days=6), "actor": "validation engine (FIN-2026-08-V1)",
                                        "action": "PROPOSE", "before": None,
                                        "after": {"source_value": "Cost-to-Serve USD", "canonical_value": "CTS USD", "confidence": 0.84},
                                        "reason": "Header not in the approved mapping (FY26 P08 v1)"})
        counts["mapping_entry"] = len(ids)
    if store.count("dataset_registry") == 0:
        for d in DATASETS:
            store.insert("dataset_registry", {"dataset_id": d[0], "name": d[1], "description": d[2], "owner_role": d[3], "source_system": d[4],
                                              "frequency": d[5], "grain": d[6], "uc_table": d[7], "freshness_sla_days": d[8],
                                              "certified_period": R.BASELINE_PUBLISHED_PERIOD if d[3] == "DEMAND_PLANNER" else None,
                                              "certified_by": "Demand Planning (seed persona)" if d[3] == "DEMAND_PLANNER" else None,
                                              "certified_at": t0 - timedelta(days=5) if d[3] == "DEMAND_PLANNER" else None})
        counts["dataset_registry"] = len(DATASETS)
    if store.count("submission") == 0:
        entries = store.select("mapping_entry")
        index = M.MappingIndex([{**e, "status": e["status"]} for e in entries])
        live = {(e["mapping_type"], e["source_key"]): e["mapping_id"] for e in entries}
        for h in HISTORY:
            content = (SAMPLES / h["file"]).read_bytes()
            res = W.process(content, h["file"], h["period"], index, [])
            at = t0 - timedelta(days=h["days_ago"])
            sid = h["submission_id"]
            status = h["status"]
            store.insert("submission", {
                "submission_id": sid, "reporting_period": h["period"], "category": W.CATEGORY, "scope": W.SCOPE, "file_name": h["file"],
                "submitted_by": SEED_ACTOR["finance"], "submitted_at": at, "version": h["version"], "status": status, "checksum": res.checksum,
                "file_size": len(content), "original_path": cfg.original_path(h["period"], sid, h["file"]),
                "cleansed_path": cfg.cleansed_path(h["period"], sid, h["file"]),
                "manifest_path": cfg.baseline_manifest if sid == "FIN-2026-08-V2" else None,
                "supersedes": "FIN-2026-08-V1" if sid == "FIN-2026-08-V2" else None,
                "superseded_by": "FIN-2026-08-V2" if sid == "FIN-2026-08-V1" else None,
                "cleansing_status": "PASSED", "format_status": "PASS",
                "mapping_status": "FAIL" if res.blocking else "PASS", "dq_status": "PASS" if status == "PUBLISHED" else "NOT_RUN",
                "publish_status": "SUCCEEDED" if status == "PUBLISHED" else "BLOCKED",
                "job_run_id": (baseline_run_id or "baseline-setup") if sid == "FIN-2026-08-V2" else ("pre-go-live" if status == "PUBLISHED" else None),
                "blocking_issues": 0, "total_issues": len(res.issues), "cleansing_report": res.cleansing, "notes": None,
                "updated_at": at + timedelta(hours=2)})
            for c in res.checks:
                store.insert("validation_check", {"submission_id": sid, **{k: c[k] for k in ("check_code", "check_name", "requirement", "status", "detail", "issue_count")},
                                                  "checked_at": at + timedelta(minutes=1)})
            for i in res.issues:
                mid = live.get((i["mapping_type"], M._norm(i["received"]))) if i.get("mapping_type") else None
                resolved = status == "SUPERSEDED" and i["blocking"]
                store.insert("validation_issue", {
                    "submission_id": sid, "check_code": i["check_code"], "worksheet": i["worksheet"], "column_name": i["column_name"],
                    "cell_refs": i["cell_refs"], "issue_type": i["issue_type"], "description": i["description"], "expected": i["expected"],
                    "received": i["received"], "severity": i["severity"], "blocking": i["blocking"], "recommended_action": i["recommended_action"],
                    "mapping_type": i.get("mapping_type"), "mapping_id": mid,
                    "status": "RESOLVED" if resolved else ("OPEN" if i["blocking"] else "RESOLVED"),
                    "resolved_by": "resubmission FIN-2026-08-V2" if resolved else ("system (informational)" if not i["blocking"] else None),
                    "resolved_at": at + timedelta(days=1) if (resolved or not i["blocking"]) else None,
                    "resolution_note": "Finance resubmitted with the approved header 'CTS USD'" if resolved else None,
                    "created_at": at + timedelta(minutes=1)})
            steps = [("RECEIVED", "DONE", "File received and original retained in the UC volume"),
                     ("CLEANSING", "PASSED", "Values-only copy produced"),
                     ("FORMAT", "PASS", "File structure and format validated"),
                     ("MAPPING", "FAIL" if res.blocking else "PASS", f"{res.blocking} blocking mapping issue(s)" if res.blocking else "All values mapped")]
            if status == "PUBLISHED":
                steps += [("PUBLISH", "SUCCEEDED", "Publish job completed"), ("DQ", "PASS", "15/15 checks passed"),
                          ("NOTIFY", "SENT", "Completion notification to stakeholders")]
            elif status == "SUPERSEDED":
                steps += [("NOTIFY", "SENT", "Exception report sent to Finance"), ("SUPERSEDED", "DONE", "Replaced by FIN-2026-08-V2")]
            for k, (stage, st, detail) in enumerate(steps):
                store.insert("submission_event", {"submission_id": sid, "at": at + timedelta(minutes=k * 3), "stage": stage, "status": st,
                                                  "actor": SEED_ACTOR["finance"] if stage == "RECEIVED" else SEED_ACTOR["system"], "detail": detail})
        for h in HISTORY:
            if h["status"] == "PUBLISHED":
                rid = (baseline_run_id or "baseline-setup") if h["submission_id"] == "FIN-2026-08-V2" else f"pre-go-live-{h['period']}"
                at = t0 - timedelta(days=h["days_ago"])
                store.insert("publish_run", {"run_id": rid, "submission_id": h["submission_id"], "period": h["period"], "mode": "publish",
                                             "status": "SUCCEEDED", "triggered_by": "system (auto after validation)", "triggered_at": at + timedelta(minutes=10),
                                             "finished_at": at + timedelta(minutes=16), "message": f"Published finance period {h['period']}",
                                             "checks_passed": 15, "checks_failed": 0, "checks_warned": 0, "retry_of": None, "run_page_url": None})
        counts["submission"] = len(HISTORY)
    if store.count("notification_outbox") == 0:
        t = t0
        for key, days, ch, aud, subj, sev, rel, rid, rule in [
            ("seed:feedback:FIN-2026-08-V1", 6, "EMAIL", "Finance submitter", "[Action required] FY26 P08 finance pack v1: 1 blocking issue", "ACTION", "submission", "FIN-2026-08-V1", "exception_feedback"),
            ("seed:approval:cts-alias", 6, "TEAMS", "role:MAPPING_OWNER", "Mapping approval requested: HEADER 'Cost-to-Serve USD' -> 'CTS USD'", "ACTION", "mapping", "Cost-to-Serve USD", "approval_request"),
            ("seed:published:FIN-2026-08-V2", 5, "EMAIL", "role:FINANCE_SUBMITTER,DEMAND_PLANNER,REPORTING_ADMIN", "[Published] FY26 P08 finance data is available for reporting", "INFO", "submission", "FIN-2026-08-V2", "publish_completed"),
        ]:
            store.insert("notification_outbox", {"dedupe_key": key, "created_at": t - timedelta(days=days), "channel": ch, "audience": aud,
                                                 "recipients": aud + " (seed personas)", "subject": subj,
                                                 "body": subj + "\n\n(Historical notification from before go-live of the in-app outbox.)",
                                                 "payload": {"related": rid}, "severity": sev, "related_type": rel, "related_id": rid,
                                                 "status": "SIMULATED", "attempts": 1, "sent_at": t - timedelta(days=days), "last_error": None, "rule": rule})
        counts["notification_outbox"] = 3
    return counts
