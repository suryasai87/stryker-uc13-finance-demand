"""Readiness & Performance (the five §16 questions) and the Monitoring & Audit view (§12)."""
from __future__ import annotations

from datetime import datetime, timezone

from . import analytics as A
from . import reference as R

FRESHNESS_SQL = """
SELECT 'actual_sales' AS dataset_id, max(concat(fiscal_year, '-', lpad(posting_period, 2, '0'))) AS latest, max(loaded_at) AS loaded_at, count(*) AS row_count FROM {fq}.bronze_sales_fy2026
UNION ALL SELECT 'demand_plan', max(cutoff_month), max(loaded_at), count(*) FROM {fq}.bronze_demand_plan
UNION ALL SELECT 'adjustments', max(cutoff_month_src), max(loaded_at), count(*) FROM (SELECT d.cutoff_month AS cutoff_month_src, a.loaded_at FROM {fq}.bronze_forecast_adjustments a JOIN (SELECT DISTINCT submission_id, cutoff_month FROM {fq}.bronze_demand_plan) d ON a.submission_id = d.submission_id)
UNION ALL SELECT 'budget', max(period_month), max(loaded_at), count(*) FROM {fq}.bronze_budget
UNION ALL SELECT 'lrfp', max(concat(fiscal_year, '-12')), max(loaded_at), count(*) FROM {fq}.bronze_lrfp
UNION ALL SELECT 'inventory', max(snapshot_month), max(loaded_at), count(*) FROM {fq}.bronze_inventory
UNION ALL SELECT 'eo_inventory', max(snapshot_month), max(loaded_at), count(*) FROM {fq}.bronze_eo_inventory
UNION ALL SELECT 'backorders', max(snapshot_month), max(loaded_at), count(*) FROM {fq}.bronze_backorders
UNION ALL SELECT 'planning_performance', max(period_month), max(loaded_at), count(*) FROM {fq}.bronze_planning_performance
UNION ALL SELECT 'product_master', max(launch_date), max(loaded_at), count(*) FROM {fq}.bronze_product_master
UNION ALL SELECT 'npi', max(launch_date), max(loaded_at), count(*) FROM {fq}.bronze_npi_register
UNION ALL SELECT 'finance_workbooks', max(reporting_period), max(landed_at), count(*) FROM {fq}.bronze_finance_workbook_rows
UNION ALL SELECT 'projection', max(month), NULL, count(*) FROM {fq}.silver_fin_projection
UNION ALL SELECT 'business_mapping', NULL, NULL, count(*) FROM {fq}.silver_ref_business_mapping
"""


def next_period(p: str) -> str:
    y, m = int(p[:4]), int(p[5:7])
    return f"{y + 1}-01" if m == 12 else f"{y}-{m + 1:02d}"


def current_period(periods: list[str], published: str | None) -> str:
    """The reporting period in progress: a submitted period after the last published one, else the next period
    once its ERP month is closed, else the last published period itself."""
    published = published or R.BASELINE_PUBLISHED_PERIOD
    later = [p for p in periods if p > published]
    if later:
        return max(later)
    nxt = next_period(published)
    return nxt if nxt <= R.LATEST_ACTUAL_MONTH else published


def dataset_freshness(registry: list[dict], fresh_rows: list[dict], current_period: str) -> list[dict]:
    by = {r["dataset_id"]: r for r in fresh_rows}
    out = []
    for d in registry:
        f = by.get(d["dataset_id"], {})
        latest = f.get("latest")
        sla = d.get("freshness_sla_days") or 1
        if d["dataset_id"] in ("budget", "lrfp"):
            fresh = bool(latest) and latest[:4] >= current_period[:4]
        elif sla >= 99:
            fresh = int(f.get("row_count") or 0) > 0
        elif d["dataset_id"] == "projection":
            fresh = bool(latest) and latest >= f"{current_period[:4]}-12"
        elif d["dataset_id"] == "finance_workbooks":
            fresh = bool(latest) and latest >= current_period
        else:
            fresh = bool(latest) and latest >= current_period
        certified = d.get("certified_period") and d["certified_period"] >= current_period
        needs_cert = d["owner_role"] == "DEMAND_PLANNER"
        out.append({**d, "latest_period": latest, "loaded_at": f.get("loaded_at"), "row_count": int(f["row_count"]) if f.get("row_count") is not None else None,
                    "fresh": fresh, "certified": bool(certified) if needs_cert else None, "needs_certification": needs_cert})
    return out


def readiness(subs, issues, mappings, runs_lb, uc: dict, registry, fresh_rows) -> dict:
    monthly, ops, annual = uc["monthly"], uc["ops"], uc["annual"]
    P = A.published_period(monthly) or R.BASELINE_PUBLISHED_PERIOD
    periods = sorted({s["reporting_period"] for s in subs})
    current = current_period(periods, P)
    cur_subs = sorted([s for s in subs if s["reporting_period"] == current], key=lambda s: s["version"])
    latest = cur_subs[-1] if cur_subs else None
    open_block = [i for i in issues if i["status"] == "OPEN" and i["blocking"]]
    pending = [m for m in mappings if m["status"] == "PENDING"]
    now = datetime.now(timezone.utc)
    oldest_h = max(((now - m["proposed_at"]).total_seconds() / 3600 for m in pending if m.get("proposed_at")), default=None)
    dq_runs = sorted(uc["runs"], key=lambda r: str(r["started_at"]), reverse=True)
    last_run = dq_runs[0] if dq_runs else None
    ds = dataset_freshness(registry, fresh_rows, current)
    stale = [d["name"] for d in ds if not d["fresh"]]
    uncert = [d["name"] for d in ds if d["needs_certification"] and not d["certified"]]
    published = [s for s in cur_subs if s["status"] == "PUBLISHED"]
    pub = published[-1] if published else None
    reasons, notes = [], []
    if not latest:
        reasons.append(f"No finance pack received yet for {current}")
    elif not pub:
        reasons.append(f"No validated finance pack published yet for {current}: {latest['submission_id']} is {latest['status'].replace('_', ' ').lower()}"
                       + (f" with {latest['blocking_issues']} blocking issue(s)" if latest["status"] == "VALIDATION_FAILED" else ""))
    elif latest["submission_id"] != pub["submission_id"]:
        notes.append(f"Newer version {latest['submission_id']} is {latest['status'].replace('_', ' ').lower()}; reporting keeps the published {pub['submission_id']}")
    if last_run and last_run["status"] != "SUCCEEDED":
        reasons.append("The latest publish run failed: reporting shows the last good data")
    if stale:
        reasons.append("Stale datasets: " + ", ".join(stale))
    if uncert:
        reasons.append("Awaiting owner certification: " + ", ".join(uncert))
    if pending:
        notes.append(f"{len(pending)} mapping proposal(s) awaiting the mapping owner"
                     + (f" (oldest {oldest_h / 24:.1f} days)" if oldest_h else ""))
    ready = not reasons
    latest = pub or latest
    stages = []
    if latest:
        for k, lab in (("cleansing_status", "Cleansing"), ("format_status", "Format"), ("mapping_status", "Mapping"), ("dq_status", "DQ"),
                       ("publish_status", "Publish")):
            stages.append({"stage": lab, "status": latest.get(k)})
    q1 = {"verdict": "READY" if ready else "NOT READY", "ready": ready, "current_period": current, "last_published_period": P,
          "latest_submission": latest, "stages": stages, "open_blocking_exceptions": len(open_block), "pending_mappings": len(pending),
          "oldest_pending_mapping_hours": round(oldest_h, 1) if oldest_h is not None else None, "last_publish_run": last_run,
          "reasons": reasons, "notes": notes, "datasets_fresh": len(ds) - len(stale), "datasets_total": len(ds), "uncertified": uncert,
          "showing": f"Reporting shows validated finance data through {P}" + ("" if ready else " (last good data retained)")}
    k = A.kpis(monthly, ops, P, "YTD", {}, "franchise")
    km = {x["code"]: x for x in k["kpis"]}
    q2 = {"period": P, "view": "YTD", "kpis": [km[c] for c in ("SALES", "VMC", "BACKORDER_PCT", "GROSS_DII", "EO_INVENTORY", "FORECAST_ACCURACY", "FORECAST_BIAS")
                                               if c in km]}
    dfin = A.demand_financial(monthly, annual, {}, "franchise", True)
    q3 = {"fy": dfin["fy"], "by_franchise": dfin["breakdown"], "actual_cutoff": dfin["actual_cutoff"]}
    evo = A.plan_evolution(uc["evo"], uc["seg"], {}, True)
    q4 = {"submissions": evo["submissions"], "comparisons": evo["comparisons"],
          "fy_by_label": {s["label"]: next((c["to_revenue"] for c in evo["comparisons"] if c["to"] == s["label"]),
                                           next((c["from_revenue"] for c in evo["comparisons"] if c["from"] == s["label"]), None)) for s in evo["submissions"]}}
    dec = A.decomposition(uc["dec"], "L1_L0", {})
    top_bu = sorted(dec["by_bu"], key=lambda b: abs(b["net_movement"] or 0), reverse=True)
    q5 = {"comparison": dec["comparison_label"], "steps": dec["steps"], "net_movement": dec["net_movement"], "reconciles": dec["reconciles"],
          "residual": dec["residual"], "main_driver": dec["main_driver"], "top_bu": top_bu[0] if top_bu else None}
    return {"q1_ready": q1, "q2_performance": q2, "q3_commitments": q3, "q4_forecast_change": q4, "q5_drivers": q5,
            "datasets": ds, **A.freshness(monthly)}


def monitoring(subs, issues, events, runs_lb, uc_runs, registry, fresh_rows, dq_rows) -> dict:
    P = max((r["reporting_period"] for r in uc_runs if r["status"] == "SUCCEEDED" and r.get("mode", "publish") == "publish"), default=None)
    subs_sorted = sorted(subs, key=lambda s: s["submitted_at"], reverse=True)
    periods = sorted({s["reporting_period"] for s in subs})
    current = current_period(periods, P)
    open_issues = sorted([i for i in issues if i["status"] == "OPEN"], key=lambda i: (not i["blocking"], i["severity"], i["issue_id"]))
    ds = dataset_freshness(registry, fresh_rows, current)
    dq_latest = {}
    if uc_runs:
        lr = sorted(uc_runs, key=lambda r: str(r["started_at"]), reverse=True)[0]
        cs = [c for c in dq_rows if c["publish_run_id"] == lr["publish_run_id"]]
        dq_latest = {"run": lr, "pass": sum(c["status"] == "PASS" for c in cs), "warn": sum(c["status"] == "WARN" for c in cs),
                     "fail": sum(c["status"] == "FAIL" for c in cs)}
    return {"last_published_period": P, "current_period": current, "latest_files": subs_sorted[:6], "submissions": subs_sorted,
            "open_exceptions": open_issues, "events": sorted(events, key=lambda e: e["at"], reverse=True)[:40],
            "publish_runs": sorted(runs_lb, key=lambda r: r["triggered_at"], reverse=True), "uc_publish_runs": sorted(uc_runs, key=lambda r: str(r["started_at"]), reverse=True),
            "datasets": ds, "dq_latest": dq_latest,
            "counts": {"submissions": len(subs), "open_exceptions": len(open_issues), "blocking": sum(1 for i in open_issues if i["blocking"]),
                       "published": sum(1 for s in subs if s["status"] == "PUBLISHED")}}
