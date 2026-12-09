"""Bronze -> silver standardisation through the approved mapping snapshot (§6, §11 "approved business mappings are
applied"). Pure Python over lists of dicts so the publish job, the app's labelled synthetic fallback and the offline
tests run exactly the same conform logic.

Every coded value of every source dataset is resolved through ``MappingIndex``; anything unresolved is collected
as a mapping-completeness finding (a CRITICAL DQ check: the run does not publish). Finance silver tables are
incremental (MERGE by key for the submitted period); the operational silver tables are rebuilt from bronze.
"""
from __future__ import annotations

import calendar
import json
from decimal import Decimal

from . import calc
from . import reference as R
from .mapping import MappingIndex


class Conformer:
    def __init__(self, index: MappingIndex):
        self.index = index
        self.findings: list[dict] = []
        self.resolved = 0

    def code(self, dataset: str, column: str, mtype: str, value, want_parent: bool = False):
        r = self.index.resolve(mtype, value)
        if r.ok:
            self.resolved += 1
            return (r.entry["canonical_code"], r.entry.get("parent_code")) if want_parent else r.entry["canonical_code"]
        self.findings.append({"dataset": dataset, "column": column, "mapping_type": mtype, "value": value,
                              "status": r.status})
        return (None, None) if want_parent else None


def _fy_month(fy: int, period: int) -> str:
    return f"{fy}-{period:02d}"


def standardize(bronze: dict[str, list[dict]], index: MappingIndex) -> tuple[dict[str, list[dict]], list[dict], int]:
    """Operational silver tables + dimensions from bronze. Returns (silver, mapping findings, values resolved)."""
    c = Conformer(index)
    s: dict[str, list[dict]] = {}

    # dimensions
    s["silver_dim_geography"] = [dict(g) for g in R.GEOGRAPHY
                                 if c.code("reference", "country", "COUNTRY", g["country"]) == g["country_code"]]
    npi = {r["material"]: r for r in bronze.get("bronze_npi_register", [])}
    prods = []
    for p in bronze.get("bronze_product_master", []):
        bu_code, fr_parent = c.code("bronze_product_master", "bu_code", "BUSINESS_UNIT", p["bu_code"], True)
        fr_code = c.code("bronze_product_master", "franchise", "FRANCHISE", p["franchise"])
        if bu_code and fr_code and fr_parent != fr_code:
            c.findings.append({"dataset": "bronze_product_master", "column": "franchise", "mapping_type": "BUSINESS_UNIT",
                               "value": f"{p['bu_code']} under {p['franchise']}", "status": "CONFLICT"})
        prod_bu = c.code("bronze_product_master", "material", "PRODUCT", p["material"])
        reg = npi.get(p["material"])
        segment = c.code("bronze_npi_register", "classification", "SEGMENT", reg["classification"]) if reg else "BASE"
        prods.append({"sku": p["material"], "description": p["description"], "product_line": p["product_line"],
                      "bu_code": bu_code, "business_unit": R.bu(bu_code)["business_unit"] if bu_code else None,
                      "franchise_code": fr_code, "franchise": R.franchise(fr_code)["franchise"] if fr_code else None,
                      "segment": segment, "launch_date": p["launch_date"],
                      "npi_window_end": reg["npi_window_end"] if reg else None, "plant": p["plant"],
                      "mapped_sku": prod_bu})
    s["silver_dim_product"] = prods
    prod = {p["sku"]: p for p in prods}
    s["silver_dim_calendar"] = [
        {"month": m, "fiscal_year": int(m[:4]), "quarter": R.quarter_of(m), "month_num": int(m[5:]),
         "month_name": calendar.month_abbr[int(m[5:])], "days_in_month": calendar.monthrange(int(m[:4]), int(m[5:]))[1],
         "erp_closed": m <= R.LATEST_ACTUAL_MONTH}
        for m in R.PY_MONTHS + R.MONTHS]

    def pfields(sku):
        p = prod.get(sku) or {}
        return {"bu_code": p.get("bu_code"), "franchise_code": p.get("franchise_code"), "segment": p.get("segment")}

    for fy in (2025, 2026):
        src = f"bronze_sales_fy{fy}"
        s[f"silver_sales_fy{fy}"] = [
            {"country_code": c.code(src, "ship_to_country", "COUNTRY", r["ship_to_country"]), "sku": r["material"],
             **pfields(r["material"]), "month": _fy_month(r["fiscal_year"], r["posting_period"]),
             "revenue": calc.money(r["net_revenue_usd"]), "units": int(r["quantity_ea"]), "source_system": r["source_system"]}
            for r in bronze.get(src, [])]

    dp = []
    for r in bronze.get("bronze_demand_plan", []):
        mk, cc = c.code("bronze_demand_plan", "planning_market", "MARKET", r["planning_market"], True)
        dp.append({"submission_id": r["submission_id"], "cycle_month": r["cycle_month"], "cutoff_month": r["cutoff_month"],
                   "country_code": cc, "market_code": mk, "sku": r["material"], **pfields(r["material"]),
                   "month": r["period_month"], "revenue": calc.money(r["revenue_usd"]), "units": int(r["quantity_ea"])})
    s["silver_demand_plan"] = dp

    adj = []
    for r in bronze.get("bronze_forecast_adjustments", []):
        mk, cc = c.code("bronze_forecast_adjustments", "planning_market", "MARKET", r["planning_market"], True)
        fr = c.code("bronze_forecast_adjustments", "franchise", "FRANCHISE", r["franchise"])
        bu_code, bu_parent = c.code("bronze_forecast_adjustments", "business_unit", "BUSINESS_UNIT", r["business_unit"], True)
        if bu_code and fr and bu_parent != fr:
            c.findings.append({"dataset": "bronze_forecast_adjustments", "column": "business_unit",
                               "mapping_type": "BUSINESS_UNIT", "value": f"{r['business_unit']} under {r['franchise']}",
                               "status": "CONFLICT"})
        adj.append({"adjustment_id": r["adjustment_id"], "submission_id": r["submission_id"], "country_code": cc,
                    "market_code": mk, "franchise_code": fr, "bu_code": bu_code, "sku": r.get("material"),
                    "month": r["period_month"], "amount": calc.money(r["adjustment_usd"]), "reason": r["reason"]})
    s["silver_forecast_adjustments"] = adj

    s["silver_fin_budget"] = []
    for r in bronze.get("bronze_budget", []):
        cc = c.code("bronze_budget", "entity_country", "COUNTRY", r["entity_country"])
        bu_code, fr = c.code("bronze_budget", "business_unit", "BUSINESS_UNIT", r["business_unit"], True)
        s["silver_fin_budget"].append({"country_code": cc, "bu_code": bu_code, "franchise_code": fr,
                                       "region_code": R.geo(cc)["region_code"] if cc else None, "month": r["period_month"],
                                       "net_sales": calc.money(r["net_sales_usd"]), "vmc": calc.money(r["vmc_usd"]),
                                       "cts": calc.money(r["cts_usd"]), "plan_version": r["plan_version"]})
    s["silver_lrfp"] = [
        {"country_code": c.code("bronze_lrfp", "country", "COUNTRY", r["country"]),
         "bu_code": c.code("bronze_lrfp", "business_unit", "BUSINESS_UNIT", r["business_unit"]),
         "fiscal_year": int(r["fiscal_year"]), "net_sales": calc.money(r["net_sales_usd"]),
         "growth_assumption": r.get("growth_assumption"), "plan_version": r["plan_version"]}
        for r in bronze.get("bronze_lrfp", [])]

    eo = {(r["material"], r["snapshot_month"]): r for r in bronze.get("bronze_eo_inventory", [])}
    inv = []
    for r in bronze.get("bronze_inventory", []):
        c.code("bronze_inventory", "material", "PRODUCT", r["material"])
        e = eo.get((r["material"], r["snapshot_month"]), {})
        gross = calc.dsum([r["fg_value_usd"], r["wip_value_usd"], r["raw_value_usd"]])
        prov = calc.money(e.get("provision_value_usd") or 0)
        inv.append({"sku": r["material"], "plant": r["plant"], "bu_code": pfields(r["material"])["bu_code"],
                    "franchise_code": pfields(r["material"])["franchise_code"], "month": r["snapshot_month"],
                    "fg_value": calc.money(r["fg_value_usd"]), "wip_value": calc.money(r["wip_value_usd"]),
                    "raw_value": calc.money(r["raw_value_usd"]), "gross_inventory": gross,
                    "excess_value": calc.money(e.get("excess_value_usd") or 0),
                    "obsolete_value": calc.money(e.get("obsolete_value_usd") or 0),
                    "eo_value": calc.dsum([e.get("excess_value_usd"), e.get("obsolete_value_usd")]),
                    "provision_value": prov, "net_inventory": calc.net_inventory(gross, prov)})
    s["silver_inventory_position"] = inv
    s["silver_backorders"] = [
        {"country_code": c.code("bronze_backorders", "ship_to_country", "COUNTRY", r["ship_to_country"]),
         "sku": r["material"], **{k: v for k, v in pfields(r["material"]).items() if k != "segment"},
         "month": r["snapshot_month"], "open_value": calc.money(r["open_value_usd"]), "open_qty": int(r["open_qty"]),
         "open_lines": int(r["open_lines"]), "avg_days_late": Decimal(str(r["avg_days_late"]))}
        for r in bronze.get("bronze_backorders", [])]
    perf = []
    for r in bronze.get("bronze_planning_performance", []):
        bu_code, fr = c.code("bronze_planning_performance", "planning_bu", "BUSINESS_UNIT", r["planning_bu"], True)
        perf.append({"bu_code": bu_code, "franchise_code": fr, "month": r["period_month"],
                     "actual_units": int(r["actual_units"]), "forecast_units": int(r["forecast_units_lag1"]),
                     "abs_error_units": int(r["abs_error_units"]), "nrp_accuracy": Decimal(str(r["nrp_accuracy_pct"]))})
    s["silver_planning_performance"] = perf
    s["silver_ref_kpi_definition"] = calc.kpi_definition_rows()
    for p in s["silver_dim_product"]:
        p.pop("mapped_sku", None)
    return s, c.findings, c.resolved


def mapping_snapshot_rows(entries: list[dict]) -> list[dict]:
    return [{"mapping_id": e.get("mapping_id"), "mapping_type": e["mapping_type"], "source_value": e["source_value"],
             "canonical_value": e["canonical_value"], "canonical_code": e["canonical_code"],
             "parent_code": e.get("parent_code"), "is_canonical": bool(e.get("is_canonical")),
             "source_system": e.get("source_system"), "approved_by": e.get("decided_by") or "mapping governance (seed)",
             "approved_at": str(e.get("decided_at") or "2026-01-05T09:00:00")}
            for e in entries if e.get("status") == "APPROVED"]


def merge(existing: list[dict], new: list[dict], key: tuple[str, ...]) -> list[dict]:
    """Idempotent upsert: rows of ``new`` replace rows with the same key; re-running yields the same table."""
    idx = {tuple(r[k] for k in key): r for r in existing}
    for r in new:
        idx[tuple(r[k] for k in key)] = r
    return sorted(idx.values(), key=lambda r: tuple(str(r[k]) for k in key))


def apply_finance_pack(silver_fin: dict[str, list[dict]], pack: dict, period: str, submission_id: str) -> dict[str, list[dict]]:
    """MERGE a validated pack into the finance silver tables (actuals for the period, projection after it)."""
    out = {k: list(v) for k, v in silver_fin.items()}
    acts = [{"country_code": r["country_code"], "bu_code": r["bu_code"], "month": r["month"],
             "gross_sales": r.get("gross_sales"), "deductions": r.get("deductions"), "net_sales": r["net_sales"],
             "vmc": r["vmc"], "cts": r["cts"], "source_submission_id": submission_id, "published_period": period}
            for r in pack["actuals"]]
    tbl = "silver_fin_actuals_fy2026" if period[:4] == "2026" else "silver_fin_actuals_fy2025"
    out[tbl] = merge(out.get(tbl, []), acts, ("country_code", "bu_code", "month"))
    proj = [{"country_code": r["country_code"], "bu_code": r["bu_code"], "month": r["month"], "net_sales": r["net_sales"],
             "vmc": r["vmc"], "cts": r["cts"], "projection_version": f"FY{period[2:4]} P{period[5:7]} pack",
             "source_submission_id": submission_id} for r in pack["projection"]]
    out["silver_fin_projection"] = merge(out.get("silver_fin_projection", []), proj, ("country_code", "bu_code", "month"))
    return out


def bronze_finance_rows(pack_records: dict, submission_id: str, version: int, period: str, landed_at: str) -> list[dict]:
    rows = []
    for sheet, recs in (("Actuals", pack_records["actuals"]), ("Budget", pack_records["budget"]),
                        ("Projection", pack_records["projection"]), ("Finance Summary", pack_records["summary"])):
        for n, r in enumerate(recs, start=1):
            rows.append({"submission_id": submission_id, "version": version, "reporting_period": period,
                         "worksheet": sheet, "record_no": n,
                         "record_json": json.dumps({k: (str(v) if isinstance(v, Decimal) else v) for k, v in r.items()},
                                                   sort_keys=True),
                         "landed_at": landed_at})
    return rows
