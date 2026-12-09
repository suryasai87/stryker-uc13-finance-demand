"""Deterministic synthetic source data (seed 1313), calibrated so the requirement's scenarios actually occur.

Every source dataset of §4 is generated here in its SOURCE naming (ERP / IBP / Anaplan / plant systems), so the
conform step has real work to do through the central mapping repository. The numbers are calibrated to the
requirement's illustrative examples, to the cent:

* §8.4 L1 -> L0 decomposition: start $1,647.6M, actualization -$4.7M, base -$9.0M, NPI +$0.2M, other $0.0M,
  end $1,634.1M (the exact unrounded targets are in ``reference.TARGETS``);
* §8.6 L0 / Q4 / MedSurg & Neurotechnology: $109.74M without adjustments, $6.89M adjustments, $116.63M with.

Scenarios built in: an NPI (Gamma4) with a supply-constrained backorder spike, NPI under-forecasting (bias),
historical naming conventions in the budget extract ("Surgical Instruments", "Joint Repl."), a pending header
alias older than its approval SLA, and finance actuals that reconcile exactly with ERP sales (cross-reporting).
Nothing here is real Stryker data.
"""
from __future__ import annotations

import random
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache

from . import reference as R

CENT = Decimal("0.01")
SEED = 1313


def D(x) -> Decimal:
    return Decimal(str(x)).quantize(CENT, rounding=ROUND_HALF_UP)


def _units(revenue: Decimal, asp: float) -> int:
    return max(0, int((revenue / Decimal(str(asp))).quantize(Decimal("1"), rounding=ROUND_HALF_UP)))


class _Gen:
    def __init__(self, base_scale: float = 1.0):
        self.rng = random.Random(SEED)
        self.base_scale = base_scale

    def u(self, a: float, b: float) -> float:
        return self.rng.uniform(a, b)

    # FY2026 trajectory (USD) per item and month index 1..12
    def traj(self, item_id: str, m: int) -> float:
        it = R.item(item_id)
        if item_id in R.NPI_RAMP:
            return R.NPI_RAMP[item_id][m - 1] * 1e6
        return it["annual"] * self.base_scale / 12 * R.SEASON[m - 1]

    def traj_py(self, item_id: str, m: int) -> float:
        it = R.item(item_id)
        if item_id in R.NPI_RAMP_PY:
            return R.NPI_RAMP_PY[item_id][m - 1] * 1e6
        return it["annual"] * self.base_scale / 1.065 / 12 * R.SEASON[m - 1]


def _generate(base_scale: float) -> dict:
    g = _Gen(base_scale)
    items = [i["item_id"] for i in R.ITEMS]
    asp = {i: R.product(R.item(i)["sku"])["asp"] for i in items}
    out: dict = {}

    # ── ERP actual sales ─────────────────────────────────────────────────────────────────────────
    sales26: dict[tuple[str, str], Decimal] = {}
    for i in items:
        for m in range(1, 10):
            sales26[(i, R.MONTHS[m - 1])] = D(g.traj(i, m) * (1 + g.u(-0.025, 0.025)))
    sales25: dict[tuple[str, str], Decimal] = {}
    for i in items:
        for m in range(1, 13):
            t = g.traj_py(i, m)
            sales25[(i, R.PY_MONTHS[m - 1])] = D(t * (1 + g.u(-0.02, 0.02))) if t else D(0)

    # ── demand plan submissions (forecast months only; actual months come from ERP) ──────────────
    l2, l1, l0 = "DP-2026-08", "DP-2026-09", "DP-2026-10"
    fc: dict[tuple[str, str, str], Decimal] = {}
    for i in items:
        npi = R.item_segment(i) == "NPI"
        b2, b1 = (-0.04, -0.02) if npi else (0.006, 0.004)
        for m in range(8, 13):
            fc[(l2, i, R.MONTHS[m - 1])] = D(g.traj(i, m) * (1 + b2 + g.u(-0.008, 0.008)))
        for m in range(9, 13):
            fc[(l1, i, R.MONTHS[m - 1])] = D(g.traj(i, m) * (1 + b1 + g.u(-0.006, 0.006)))
        r0 = 0.007 if npi else -0.021
        for m in range(10, 13):
            fc[(l0, i, R.MONTHS[m - 1])] = D(fc[(l1, i, R.MONTHS[m - 1])] * Decimal(str(1 + r0 + g.u(-0.004, 0.004))))

    # ── adjustments (no SKU): L0 and L1 agree on Oct-Dec so "other" L1->L0 is exactly zero ────────
    adj_amount = {
        l2: {"US-JR": D("1100000"), "US-INST": D("800000"), "GB-INST": D("900000")},
        l1: {"US-JR": D("1250000"), "US-INST": D("1050000"), "GB-INST": D("1247068.22")},
        l0: {"US-JR": D("1250000"), "US-INST": D("1050000"), "GB-INST": D("1247068.22")},
    }
    sub_months = {s["submission_id"]: R.months_between(s["forecast_from"], s["forecast_to"])
                  for s in R.DEMAND_SUBMISSIONS}
    adj: dict[tuple[str, str, str], Decimal] = {}
    for s, ctxs in adj_amount.items():
        for ctx, v in ctxs.items():
            for mo in sub_months[s]:
                adj[(s, ctx, mo)] = v

    T = {k: Decimal(v) for k, v in R.TARGETS.items()}
    q4 = ["2026-10", "2026-11", "2026-12"]
    msnt = [i for i in items if R.bu(R.item_bu(i))["franchise_code"] == "MSNT"]
    base = [i for i in items if R.item_segment(i) == "BASE"]
    npis = [i for i in items if R.item_segment(i) == "NPI"]

    # T5: L0 / Q4 / MedSurg without adjustments
    cur = sum(fc[(l0, i, mo)] for i in msnt for mo in q4)
    f = T["q4_medsurg_l0_without_adj"] / cur
    for i in msnt:
        for mo in q4:
            fc[(l0, i, mo)] = D(fc[(l0, i, mo)] * f)
    cur = sum(fc[(l0, i, mo)] for i in msnt for mo in q4)
    fc[(l0, "GB-SYS9", "2026-10")] += T["q4_medsurg_l0_without_adj"] - cur
    assert sum(adj[(l0, c, mo)] for c in ("US-INST", "GB-INST") for mo in q4) == T["q4_medsurg_l0_adjustments"]

    # T3: base revision L1 -> L0 (fix on a non-MedSurg base item so T5 holds)
    cur = sum(fc[(l0, i, mo)] - fc[(l1, i, mo)] for i in base for mo in q4)
    fc[(l0, "US-T2A", "2026-12")] += T["base_revision_l1_l0"] - cur
    # T4: NPI revision L1 -> L0
    cur = sum(fc[(l0, i, mo)] - fc[(l1, i, mo)] for i in npis for mo in q4)
    fc[(l0, "US-INS", "2026-11")] += T["npi_revision_l1_l0"] - cur
    # T2: actualization (Sep actual vs L1 Sep plan incl. adjustments)
    sep = "2026-09"
    cur = (sum(sales26[(i, sep)] for i in items) - sum(fc[(l1, i, sep)] for i in items)
           - sum(v for (s, _c, mo), v in adj.items() if s == l1 and mo == sep))
    sales26[("US-TRI", sep)] += T["actualization_l1_l0"] - cur
    # T1: starting outlook (L1 full year) - fixed on January so no component moves
    jan_aug = R.months_between("2026-01", "2026-08")
    start = (sum(sales26[(i, mo)] for i in items for mo in jan_aug)
             + sum(v for (s, _i, _m), v in fc.items() if s == l1)
             + sum(v for (s, _c, _m), v in adj.items() if s == l1))
    out["start_gap"] = T["start_outlook_l1"] - start
    sales26[("US-TRI", "2026-01")] += T["start_outlook_l1"] - start

    # units (ASP varies a little month to month)
    def units_for(i: str, rev: Decimal) -> int:
        return _units(rev, asp[i] * (1 + g.u(-0.015, 0.015)))

    out["sales_fy2026"] = [{"item_id": i, "month": mo, "revenue": v, "units": units_for(i, v)}
                           for (i, mo), v in sorted(sales26.items(), key=lambda kv: (kv[0][1], kv[0][0]))]
    out["sales_fy2025"] = [{"item_id": i, "month": mo, "revenue": v, "units": units_for(i, v) if v else 0}
                           for (i, mo), v in sorted(sales25.items(), key=lambda kv: (kv[0][1], kv[0][0]))]
    out["demand_plan"] = [{"submission_id": s, "item_id": i, "month": mo, "revenue": v,
                           "units": _units(v, asp[i])}
                          for (s, i, mo), v in sorted(fc.items(), key=lambda kv: (kv[0][0], kv[0][2], kv[0][1]))]
    out["adjustments"] = [{"submission_id": s, "ctx": c, "month": mo, "amount": v}
                          for (s, c, mo), v in sorted(adj.items())]

    # ── finance: actuals (exactly = ERP by country x BU), budget, projection, LRFP ────────────────
    ded = {"JR": 0.065, "TE": 0.052, "INST": 0.038}

    def by_combo(src: dict, months: list[str]) -> dict[tuple[str, str, str], Decimal]:
        acc: dict[tuple[str, str, str], Decimal] = {}
        for (i, mo), v in src.items():
            if mo in months:
                key = (R.item(i)["country_code"], R.item_bu(i), mo)
                acc[key] = acc.get(key, D(0)) + v
        return acc

    def fin_rows(net: dict) -> list[dict]:
        rows = []
        for (c, b, mo), v in sorted(net.items(), key=lambda kv: (kv[0][2], R.FIN_COMBOS.index(kv[0][:2]))):
            gross = D(v / Decimal(str(1 - ded[b]))) if v else D(0)
            rows.append({"country_code": c, "bu_code": b, "month": mo, "gross_sales": gross,
                         "deductions": gross - v, "net_sales": v,
                         "vmc": D(v * Decimal(str(R.VMC_RATE[b] * (1 + g.u(-0.015, 0.015))))),
                         "cts": D(v * Decimal(str(R.CTS_RATE[b] * (1 + g.u(-0.02, 0.02)))))})
        return rows

    out["fin_actuals_fy2026"] = fin_rows(by_combo(sales26, R.MONTHS[:9]))
    out["fin_actuals_fy2025"] = fin_rows(by_combo(sales25, R.PY_MONTHS))

    budget: dict[tuple[str, str, str], Decimal] = {}
    for i in items:
        uplift = 1.08 if R.item_segment(i) == "NPI" else 1.012
        for m in range(1, 13):
            key = (R.item(i)["country_code"], R.item_bu(i), R.MONTHS[m - 1])
            budget[key] = budget.get(key, D(0)) + D(g.traj(i, m) * uplift)
    out["budget"] = [{"country_code": c, "bu_code": b, "month": mo, "net_sales": v,
                      "vmc": D(v * Decimal(str(R.VMC_RATE[b] - 0.005))),
                      "cts": D(v * Decimal(str(R.CTS_RATE[b] - 0.003)))}
                     for (c, b, mo), v in sorted(budget.items(), key=lambda kv: (kv[0][2], R.FIN_COMBOS.index(kv[0][:2])))]

    def plan_by_combo(sub: str, months: list[str], factor: float) -> dict[tuple[str, str, str], Decimal]:
        acc: dict[tuple[str, str, str], Decimal] = {}
        for (s, i, mo), v in fc.items():
            if s == sub and mo in months:
                key = (R.item(i)["country_code"], R.item_bu(i), mo)
                acc[key] = acc.get(key, D(0)) + v
        for (s, ctx, mo), v in adj.items():
            if s == sub and mo in months:
                cc = next(x for x in R.ADJUSTMENT_CONTEXTS if x["ctx"] == ctx)
                key = (cc["country_code"], cc["bu_code"], mo)
                acc[key] = acc.get(key, D(0)) + v
        return {k: D(v * Decimal(str(factor))) for k, v in acc.items()}

    def proj_rows(net: dict, version: str) -> list[dict]:
        return [{"country_code": c, "bu_code": b, "month": mo, "net_sales": v,
                 "vmc": D(v * Decimal(str(R.VMC_RATE[b]))), "cts": D(v * Decimal(str(R.CTS_RATE[b]))),
                 "projection_version": version}
                for (c, b, mo), v in sorted(net.items(), key=lambda kv: (kv[0][2], R.FIN_COMBOS.index(kv[0][:2])))]

    act_combo = by_combo(sales26, R.MONTHS[:8])
    hist = {k: D(v * Decimal(str(1 + g.u(-0.012, 0.012)))) for k, v in act_combo.items()}
    out["projection_history"] = proj_rows(hist, "FY26 P01-P07 packs")
    out["projection_p07"] = proj_rows(plan_by_combo(l2, R.MONTHS[7:], 1.002), "FY26 P07 pack")
    out["projection_p08"] = proj_rows(plan_by_combo(l1, R.MONTHS[8:], 1.003), "FY26 P08 pack")
    out["projection_p09"] = proj_rows(plan_by_combo(l0, R.MONTHS[9:], 1.0045), "FY26 P09 pack")

    fy_budget: dict[tuple[str, str], Decimal] = {}
    for (c, b, _mo), v in budget.items():
        fy_budget[(c, b)] = fy_budget.get((c, b), D(0)) + v
    lrfp = []
    for (c, b) in R.FIN_COMBOS:
        v26 = D(fy_budget[(c, b)] * Decimal("1.018"))
        v27 = D(v26 * Decimal("1.072"))
        v28 = D(v27 * Decimal("1.064"))
        for fy, v, gr in ((2026, v26, None), (2027, v27, "0.072"), (2028, v28, "0.064")):
            lrfp.append({"country_code": c, "bu_code": b, "fiscal_year": fy, "net_sales": v, "growth": gr})
    out["lrfp"] = lrfp

    # ── inventory + E&O (SKU x month-end, Dec-2025 opening + Jan..Sep) ────────────────────────────
    inv_base = {"TRI-TKA-5510": 212e6, "INS-HIP-6020": 22e6, "T2A-FEM-3300": 93e6, "GAM4-HFN-3400": 26e6,
                "SYS9-SAG-0910": 57e6}
    split = {"INST": (0.55, 0.15, 0.30)}
    inv, eo = [], []
    snaps = ["2025-12"] + R.MONTHS[:9]
    for p in R.PRODUCTS:
        sku = p["sku"]
        fg_s, wip_s, raw_s = split.get(p["bu_code"], (0.68, 0.11, 0.21))
        for k, mo in enumerate(snaps):
            growth = 1 + (0.055 if p["segment"] == "NPI" else 0.004) * k
            gross = inv_base[sku] * growth * (1 + g.u(-0.015, 0.015))
            fg, wip = D(gross * fg_s), D(gross * wip_s)
            raw = D(gross) - fg - wip
            std_cost = p["asp"] * 0.32
            inv.append({"sku": sku, "plant": p["plant"], "month": mo, "fg_value": fg, "wip_value": wip,
                        "raw_value": raw, "fg_qty": int(float(fg) / std_cost),
                        "wip_qty": int(float(wip) / std_cost), "raw_qty": int(float(raw) / (std_cost * 0.4))})
            obs_rate = 0.025 if sku == "T2A-FEM-3300" else 0.012
            excess = D(gross * (0.035 + g.u(-0.006, 0.006)))
            obsolete = D(gross * (obs_rate + g.u(-0.002, 0.002)))
            eo.append({"sku": sku, "month": mo, "excess_value": excess, "obsolete_value": obsolete,
                       "provision_value": D(obsolete + excess * Decimal("0.5"))})
    out["inventory"], out["eo"] = inv, eo

    # ── backorders (item x month-end Jan..Sep) ───────────────────────────────────────────────────
    bo = []
    for i in items:
        for m in range(1, 10):
            mo = R.MONTHS[m - 1]
            rate = g.u(0.010, 0.022)
            if i == "US-GAM4" and m >= 6:
                rate = 0.06 + 0.008 * (m - 6)          # supply constraint at Schoenkirchen
            if i == "GB-SYS9" and m == 8:
                rate = 0.045                            # NHS capital order surge
            val = D(sales26[(i, mo)] * Decimal(str(rate)))
            qty = _units(val, asp[i])
            bo.append({"item_id": i, "month": mo, "open_value": val, "open_qty": qty,
                       "open_lines": qty // 3 + 1, "avg_days_late": round(g.u(4, 18) + (9 if rate > 0.04 else 0), 1)})
    out["backorders"] = bo

    # ── demand planning performance (BU x month, lag-1) ──────────────────────────────────────────
    bias = {"JR": 0.025, "TE": -0.035, "INST": 0.012}
    units26 = {(r["item_id"], r["month"]): r["units"] for r in out["sales_fy2026"]}
    perf = []
    for b in [x["bu_code"] for x in R.BUSINESS_UNITS]:
        for m in range(1, 10):
            mo = R.MONTHS[m - 1]
            a_tot = f_tot = err = 0
            for i in items:
                if R.item_bu(i) != b:
                    continue
                a = units26[(i, mo)]
                spread = 0.38 if R.item_segment(i) == "NPI" else 0.24
                fcu = int(round(a * (1 + bias[b] + g.u(-spread, spread))))
                a_tot, f_tot, err = a_tot + a, f_tot + fcu, err + abs(fcu - a)
            perf.append({"bu_code": b, "month": mo, "actual_units": a_tot, "forecast_units_lag1": f_tot,
                         "abs_error_units": err, "nrp_accuracy": round(g.u(0.86, 0.955), 4)})
    out["planning_performance"] = perf
    return out


@lru_cache(maxsize=1)
def generate() -> dict:
    """The calibrated synthetic dataset (deterministic; cached)."""
    first = _generate(1.0)
    base_total = sum(r["revenue"] for r in first["sales_fy2026"]) * 12 / 9
    scale = 1.0 + float(first["start_gap"]) / float(base_total) * 1.08
    data = _generate(scale)
    data.pop("start_gap", None)
    return data


# ── source (bronze) renderings: each source keeps its own naming conventions ───────────────────────
ERP_COMPANY = {"US": "US01", "CA": "CA01", "DE": "DE01", "GB": "GB01"}
IBP_MARKET = {"US": "US", "CA": "Canada", "DE": "DACH", "GB": "UK&I"}
ANAPLAN_COUNTRY = {"US": "USA", "CA": "Canada", "DE": "Germany", "GB": "UK"}
ANAPLAN_BU = {"JR": "Joint Repl.", "TE": "Trauma & Extremities", "INST": "Surgical Instruments"}
SHORT_BU = {"JR": "JR", "TE": "T&E", "INST": "INSTR"}
SHORT_FRANCHISE = {"ORTHO": "Ortho", "MSNT": "MedSurg"}
LOADED_AT = "2026-10-07T06:00:00"


def bronze_tables() -> dict[str, list[dict]]:
    """Every non-finance bronze table, as landed from its source system."""
    d = generate()
    item_sku = {i["item_id"]: i["sku"] for i in R.ITEMS}
    item_cc = {i["item_id"]: i["country_code"] for i in R.ITEMS}
    subs = {s["submission_id"]: s for s in R.DEMAND_SUBMISSIONS}
    t: dict[str, list[dict]] = {}

    def sales(rows, fy):
        return [{"erp_company_code": ERP_COMPANY[item_cc[r["item_id"]]], "ship_to_country": item_cc[r["item_id"]],
                 "material": item_sku[r["item_id"]], "fiscal_year": fy, "posting_period": int(r["month"][5:7]),
                 "net_revenue_usd": r["revenue"], "quantity_ea": r["units"], "source_system": "SAP ECC (P01)",
                 "loaded_at": LOADED_AT} for r in rows]

    t["bronze_sales_fy2025"] = sales(d["sales_fy2025"], 2025)
    t["bronze_sales_fy2026"] = sales(d["sales_fy2026"], 2026)
    t["bronze_demand_plan"] = [
        {"plan_version": f"IBP_{subs[r['submission_id']]['cycle_month'].replace('-', '_')}_CONSENSUS",
         "submission_id": r["submission_id"], "cycle_month": subs[r["submission_id"]]["cycle_month"],
         "cutoff_month": subs[r["submission_id"]]["cutoff_month"], "planning_market": IBP_MARKET[item_cc[r["item_id"]]],
         "material": item_sku[r["item_id"]], "period_month": r["month"], "revenue_usd": r["revenue"],
         "quantity_ea": r["units"], "source_system": "SAP IBP", "loaded_at": LOADED_AT}
        for r in d["demand_plan"]]
    ctx = {c["ctx"]: c for c in R.ADJUSTMENT_CONTEXTS}
    t["bronze_forecast_adjustments"] = [
        {"adjustment_id": f"ADJ-{r['submission_id'][3:]}-{r['ctx']}-{r['month'][5:]}",
         "plan_version": f"IBP_{subs[r['submission_id']]['cycle_month'].replace('-', '_')}_CONSENSUS",
         "submission_id": r["submission_id"], "planning_market": IBP_MARKET[ctx[r["ctx"]]["country_code"]],
         "franchise": SHORT_FRANCHISE[R.bu(ctx[r["ctx"]]["bu_code"])["franchise_code"]],
         "business_unit": SHORT_BU[ctx[r["ctx"]]["bu_code"]], "material": None, "period_month": r["month"],
         "adjustment_usd": r["amount"], "reason": ctx[r["ctx"]]["reason"], "source_system": "SAP IBP",
         "loaded_at": LOADED_AT}
        for r in d["adjustments"]]
    t["bronze_budget"] = [
        {"plan_version": "FY26 AOP v3 (approved)", "entity_country": ANAPLAN_COUNTRY[r["country_code"]],
         "business_unit": ANAPLAN_BU[r["bu_code"]], "period_month": r["month"], "net_sales_usd": r["net_sales"],
         "vmc_usd": r["vmc"], "cts_usd": r["cts"], "source_system": "Anaplan", "loaded_at": LOADED_AT}
        for r in d["budget"]]
    t["bronze_lrfp"] = [
        {"plan_version": "LRFP 2026-2028 (Board approved)", "country": r["country_code"],
         "business_unit": SHORT_BU[r["bu_code"]], "fiscal_year": r["fiscal_year"], "net_sales_usd": r["net_sales"],
         "growth_assumption": Decimal(r["growth"]) if r["growth"] else None, "source_system": "Anaplan",
         "loaded_at": LOADED_AT}
        for r in d["lrfp"]]
    t["bronze_inventory"] = [
        {"plant": r["plant"], "material": r["sku"], "snapshot_month": r["month"], "fg_value_usd": r["fg_value"],
         "wip_value_usd": r["wip_value"], "raw_value_usd": r["raw_value"], "fg_qty": r["fg_qty"],
         "wip_qty": r["wip_qty"], "raw_qty": r["raw_qty"], "source_system": "SAP ECC (MM)", "loaded_at": LOADED_AT}
        for r in d["inventory"]]
    t["bronze_eo_inventory"] = [
        {"material": r["sku"], "snapshot_month": r["month"], "excess_value_usd": r["excess_value"],
         "obsolete_value_usd": r["obsolete_value"], "provision_value_usd": r["provision_value"],
         "reserve_class": "E&O quarterly review", "source_system": "Inventory reserve workbook (Controllership)",
         "loaded_at": LOADED_AT}
        for r in d["eo"]]
    t["bronze_backorders"] = [
        {"ship_to_country": item_cc[r["item_id"]], "material": item_sku[r["item_id"]], "snapshot_month": r["month"],
         "open_qty": r["open_qty"], "open_value_usd": r["open_value"], "open_lines": r["open_lines"],
         "avg_days_late": Decimal(str(r["avg_days_late"])), "source_system": "SAP ECC (SD)", "loaded_at": LOADED_AT}
        for r in d["backorders"]]
    t["bronze_planning_performance"] = [
        {"planning_bu": SHORT_BU[r["bu_code"]], "period_month": r["month"], "actual_units": r["actual_units"],
         "forecast_units_lag1": r["forecast_units_lag1"], "abs_error_units": r["abs_error_units"],
         "nrp_accuracy_pct": Decimal(str(r["nrp_accuracy"])), "source_system": "SAP IBP analytics",
         "loaded_at": LOADED_AT}
        for r in d["planning_performance"]]
    t["bronze_product_master"] = [
        {"material": p["sku"], "description": p["description"], "product_line": p["product_line"],
         "bu_code": SHORT_BU[p["bu_code"]], "franchise": SHORT_FRANCHISE[R.bu(p["bu_code"])["franchise_code"]],
         "launch_date": p["launch_date"], "lifecycle_status": "Active", "plant": p["plant"],
         "list_price_usd": D(p["asp"] * 1.18), "source_system": "SAP MDG", "loaded_at": LOADED_AT}
        for p in R.PRODUCTS]
    t["bronze_npi_register"] = [
        {"material": p["sku"], "launch_date": p["launch_date"], "classification": "New Product Introduction",
         "npi_window_end": f"{int(p['launch_date'][:4]) + 2}{p['launch_date'][4:]}",
         "launch_markets": "US", "source_system": "NPI governance tracker", "loaded_at": LOADED_AT}
        for p in R.PRODUCTS if p["segment"] == "NPI"]
    return t


def finance_history() -> dict[str, list[dict]]:
    """Silver finance history published before the demo window (FY2025, FY2026 Jan-Jul, projections Jan-Aug)."""
    d = generate()
    hist_months = R.months_between("2026-01", "2026-07")

    def fin(r, sub):
        return {**r, "source_submission_id": sub, "published_period": r["month"]}

    return {
        "silver_fin_actuals_fy2025": [fin(r, "FY25-CLOSE") for r in d["fin_actuals_fy2025"]],
        "silver_fin_actuals_fy2026": [fin(r, f"FIN-{r['month']}-HIST") for r in d["fin_actuals_fy2026"]
                                      if r["month"] in hist_months],
        "silver_fin_projection": [{**r, "source_submission_id": "FIN-HIST"} for r in d["projection_history"]],
    }


def finance_pack(period: str) -> dict[str, list[dict]]:
    """The canonical content of the monthly finance pack for a period (used by the sample workbook generator)."""
    d = generate()
    actuals = [r for r in d["fin_actuals_fy2026"] if r["month"] == period]
    budget = [r for r in d["budget"] if r["month"] == period]
    proj = {"2026-07": d["projection_p07"], "2026-08": d["projection_p08"], "2026-09": d["projection_p09"]}[period]
    fy_budget: dict[tuple[str, str], Decimal] = {}
    for r in d["budget"]:
        fy_budget[(r["country_code"], r["bu_code"])] = fy_budget.get((r["country_code"], r["bu_code"]), D(0)) + r["net_sales"]
    return {"actuals": actuals, "budget": budget, "projection": proj,
            "fy_budget": [{"country_code": c, "bu_code": b, "net_sales": v} for (c, b), v in fy_budget.items()]}
