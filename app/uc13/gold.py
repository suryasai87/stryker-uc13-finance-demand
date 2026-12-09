"""Silver -> gold (analytics) build plus the §10 data-quality and reconciliation checks.

``build(silver, meta)`` returns ``(gold_tables, checks)``. The publish job writes the gold tables ONLY when no
CRITICAL check fails, so reporting outputs keep their last successfully validated data otherwise (§11). Grain is
preserved (§6): finance stays at country x BU x month, product-level data is aggregated UP to that grain before
it is combined, inventory stays at BU (it is held at plant level, never allocated to countries), and adjustments
stay at market x franchise x BU (no SKU) - so nothing is duplicated by a fan-out join.
"""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from . import calc
from . import reference as R

Z = calc.ZERO
ADDITIVE_MONTHLY = ("fin_net_sales_actual", "py_net_sales", "budget_net_sales", "demand_plan_l0", "adjustments_l0")


def _label_submissions(dp_rows: list[dict]) -> list[dict]:
    subs = {}
    for r in dp_rows:
        subs.setdefault(r["submission_id"], {"submission_id": r["submission_id"], "cycle_month": r["cycle_month"],
                                             "cutoff_month": r["cutoff_month"]})
    ordered = sorted(subs.values(), key=lambda s: s["cycle_month"], reverse=True)
    for k, s in enumerate(ordered):
        s["label"] = f"L{k}"
        months = sorted({r["month"] for r in dp_rows if r["submission_id"] == s["submission_id"]})
        s["forecast_from"], s["forecast_to"] = (months[0], months[-1]) if months else (None, None)
    return ordered


def _bu_fr(bu_code: str) -> str:
    return R.bu(bu_code)["franchise_code"]


class _Checks:
    def __init__(self):
        self.rows: list[dict] = []

    def add(self, code, name, category, ok, severity, expected, actual, detail, warn=False):
        status = "PASS" if ok else ("WARN" if warn else "FAIL")
        diff = None
        try:
            diff = str(calc.money(Decimal(str(actual)) - Decimal(str(expected))))
        except Exception:
            diff = None
        self.rows.append({"check_code": code, "check_name": name, "category": category, "status": status,
                          "severity": severity, "expected": str(expected), "actual": str(actual), "difference": diff,
                          "detail": detail})


def build(silver: dict[str, list[dict]], meta: dict) -> tuple[dict[str, list[dict]], list[dict]]:
    """``meta``: publish_run_id, published_at, period (finance period being published), pack (extracted records or
    None), mapping_findings (list), approved budget for the pack period comes from ``silver_fin_budget``."""
    ck = _Checks()
    run_meta = {"published_period": meta["period"], "publish_run_id": meta["publish_run_id"], "published_at": meta["published_at"]}
    fin26 = silver["silver_fin_actuals_fy2026"]
    fin25 = silver["silver_fin_actuals_fy2025"]
    P = max((r["month"] for r in fin26), default=None) or meta["period"]
    sales26, sales25 = silver["silver_sales_fy2026"], silver["silver_sales_fy2025"]
    erp_close = max(r["month"] for r in sales26)
    dp_rows, adj_rows = silver["silver_demand_plan"], silver["silver_forecast_adjustments"]
    subs = _label_submissions(dp_rows)
    by_label = {s["label"]: s for s in subs}
    L0 = by_label.get("L0")
    seg_of_sku = {p["sku"]: p["segment"] for p in silver["silver_dim_product"]}

    combos = R.FIN_COMBOS
    key3 = lambda r: (r["country_code"], r["bu_code"], r["month"])  # noqa: E731

    def index(rows, val, keyf=key3):
        acc: dict = defaultdict(lambda: Z)
        for r in rows:
            if r.get(val) is not None:
                acc[keyf(r)] += Decimal(str(r[val]))
        return acc

    fin_net, fin_vmc, fin_cts = index(fin26, "net_sales"), index(fin26, "vmc"), index(fin26, "cts")
    py_net, py_vmc, py_cts = index(fin25, "net_sales"), index(fin25, "vmc"), index(fin25, "cts")
    bud_net, bud_vmc, bud_cts = (index(silver["silver_fin_budget"], k) for k in ("net_sales", "vmc", "cts"))
    proj_net = index(silver["silver_fin_projection"], "net_sales")
    erp_rev, erp_units = index(sales26, "revenue"), index(sales26, "units")
    erp_py_units = index(sales25, "units")
    erp_py_rev = index(sales25, "revenue")
    bo_val = index(silver["silver_backorders"], "open_value")
    l0_fc = index([r for r in dp_rows if L0 and r["submission_id"] == L0["submission_id"]], "revenue")
    l0_units = index([r for r in dp_rows if L0 and r["submission_id"] == L0["submission_id"]], "units")
    l0_adj = index([r for r in adj_rows if L0 and r["submission_id"] == L0["submission_id"]], "amount")
    l0_cut = L0["cutoff_month"] if L0 else erp_close

    # ── gold_business_performance_monthly (country x BU x month) ──────────────────────────────────
    monthly = []
    for (cc, bu) in combos:
        g = R.geo(cc)
        for m in R.MONTHS:
            k, pk = (cc, bu, m), (cc, bu, calc.py_month(m))
            is_fin = m <= P
            is_erp = m <= l0_cut
            dp = erp_rev.get(k, Z) if is_erp else l0_fc.get(k, Z)
            dpu = erp_units.get(k, Z) if is_erp else l0_units.get(k, Z)
            monthly.append({
                "country_code": cc, "region_code": g["region_code"], "bu_code": bu, "franchise_code": _bu_fr(bu),
                "month": m, "quarter": R.quarter_of(m),
                "fin_net_sales_actual": calc.money(fin_net.get(k)) if is_fin and k in fin_net else None,
                "fin_vmc_actual": calc.money(fin_vmc.get(k)) if is_fin and k in fin_vmc else None,
                "fin_cts_actual": calc.money(fin_cts.get(k)) if is_fin and k in fin_cts else None,
                "py_net_sales": calc.money(py_net.get(pk, Z)), "py_vmc": calc.money(py_vmc.get(pk, Z)),
                "py_cts": calc.money(py_cts.get(pk, Z)), "py_units": int(erp_py_units.get(pk, Z)),
                "budget_net_sales": calc.money(bud_net.get(k, Z)), "budget_vmc": calc.money(bud_vmc.get(k, Z)),
                "budget_cts": calc.money(bud_cts.get(k, Z)), "projection_net_sales": calc.money(proj_net.get(k)) if k in proj_net else None,
                "erp_sales_actual": calc.money(erp_rev.get(k)) if m <= erp_close else None,
                "erp_units_actual": int(erp_units.get(k, Z)) if m <= erp_close else None,
                "demand_plan_l0": calc.money(dp), "demand_plan_l0_units": int(dpu),
                "adjustments_l0": calc.money(l0_adj.get(k, Z)) if not is_erp else Z,
                "backorder_value": calc.money(bo_val.get(k)) if k in bo_val else None,
                "is_fin_actual": is_fin, "is_erp_actual": is_erp, **run_meta})

    # ── gold_ops_performance_monthly (BU x month-end) ─────────────────────────────────────────────
    inv = silver["silver_inventory_position"]
    perf = {(r["bu_code"], r["month"]): r for r in silver["silver_planning_performance"]}
    vmc_bu: dict = defaultdict(lambda: Z)
    vmc_known: set = set()
    for r in fin26 + fin25:
        vmc_bu[(r["bu_code"], r["month"])] += Decimal(str(r["vmc"]))
        vmc_known.add((r["bu_code"], r["month"]))
    erp_bu: dict = defaultdict(lambda: Z)
    for r in sales26:
        erp_bu[(r["bu_code"], r["month"])] += Decimal(str(r["revenue"]))
    bo_bu: dict = defaultdict(lambda: Z)
    for r in silver["silver_backorders"]:
        bo_bu[(r["bu_code"], r["month"])] += Decimal(str(r["open_value"]))
    ops = []
    inv_months = sorted({r["month"] for r in inv})
    for b in R.BUSINESS_UNITS:
        bu = b["bu_code"]
        for m in inv_months:
            rows = [r for r in inv if r["bu_code"] == bu and r["month"] == m]
            gross = calc.dsum(r["gross_inventory"] for r in rows)
            prov = calc.dsum(r["provision_value"] for r in rows)
            net = calc.net_inventory(gross, prov)
            t3 = calc.trailing_months(m, 3)
            known = all((bu, x) in vmc_known for x in t3) and all(x <= P or x[:4] == "2025" for x in t3)
            vmc3 = calc.dsum(vmc_bu[(bu, x)] for x in t3) if known else None
            days = calc.days_in(t3)
            pf = perf.get((bu, m))
            bo = calc.money(bo_bu[(bu, m)]) if (bu, m) in bo_bu else None
            sales_m = calc.money(erp_bu[(bu, m)]) if (bu, m) in erp_bu else None
            ops.append({
                "bu_code": bu, "franchise_code": b["franchise_code"], "month": m,
                "gross_inventory": gross, "provision_value": prov, "net_inventory": net,
                "excess_value": calc.dsum(r["excess_value"] for r in rows), "obsolete_value": calc.dsum(r["obsolete_value"] for r in rows),
                "eo_value": calc.dsum(r["eo_value"] for r in rows), "vmc_t3m": vmc3, "days_t3m": days,
                "gross_dii": calc.days_in_inventory(gross, vmc3, days), "net_dii": calc.days_in_inventory(net, vmc3, days),
                "backorder_value": bo, "erp_sales": sales_m, "backorder_pct": calc.backorder_pct_of_sales(bo, sales_m),
                "actual_units": pf["actual_units"] if pf else None, "forecast_units": pf["forecast_units"] if pf else None,
                "abs_error_units": pf["abs_error_units"] if pf else None,
                "forecast_accuracy": calc.forecast_accuracy(pf["abs_error_units"], pf["actual_units"]) if pf else None,
                "forecast_bias": calc.forecast_bias(pf["forecast_units"], pf["actual_units"]) if pf else None,
                "nrp_accuracy": float(pf["nrp_accuracy"]) if pf else None, **run_meta})

    # ── gold_quarterly_performance + gold_annual_outlook (independent aggregation from silver) ────
    def q_sum(idx, cc, bu, q, py=False):
        months = [m for m in (R.PY_MONTHS if py else R.MONTHS) if R.quarter_of(m) == q]
        return calc.dsum(idx.get((cc, bu, m), Z) for m in months)

    quarterly, annual = [], []
    lrfp = {(r["country_code"], r["bu_code"], r["fiscal_year"]): r["net_sales"] for r in silver["silver_lrfp"]}
    fy_budget_combo = {(cc, bu): calc.dsum(bud_net.get((cc, bu, m), Z) for m in R.MONTHS) for cc, bu in combos}
    for (cc, bu) in combos:
        g = R.geo(cc)
        for q in ("Q1", "Q2", "Q3", "Q4"):
            months = [m for m in R.MONTHS if R.quarter_of(m) == q]
            dp_base = calc.dsum((erp_rev.get((cc, bu, m), Z) if m <= l0_cut else l0_fc.get((cc, bu, m), Z)) for m in months)
            dp_adj = calc.dsum(l0_adj.get((cc, bu, m), Z) for m in months if m > l0_cut)
            budget = q_sum(bud_net, cc, bu, q)
            pyv = q_sum(py_net, cc, bu, q, py=True)
            fin_a = calc.dsum(fin_net.get((cc, bu, m)) for m in months if m <= P)
            proj_o = calc.dsum((fin_net.get((cc, bu, m)) if m <= P else proj_net.get((cc, bu, m))) for m in months)
            dp_total = calc.adjusted_plan(dp_base, dp_adj)
            quarterly.append({
                "country_code": cc, "region_code": g["region_code"], "bu_code": bu, "franchise_code": _bu_fr(bu),
                "fiscal_year": R.FY, "quarter": q, "py_actual": pyv, "budget": budget, "demand_plan_base": dp_base,
                "adjustments": dp_adj, "demand_plan": dp_total, "fin_actual": fin_a, "projection_outlook": proj_o,
                "dp_vs_budget": calc.variance(dp_total, budget), "dp_vs_budget_pct": calc.variance_pct(dp_total, budget),
                "budget_vs_py": calc.variance(budget, pyv), "budget_vs_py_pct": calc.variance_pct(budget, pyv),
                "budget_phasing_pct": calc.ratio(budget, fy_budget_combo[(cc, bu)]),
                "dp_growth_vs_py_pct": calc.yoy_growth(dp_total, pyv), **run_meta})
        act_by_m = {m: erp_rev.get((cc, bu, m), Z) for m in R.MONTHS}
        fc_by_m = {m: l0_fc.get((cc, bu, m), Z) for m in R.MONTHS}
        ytd = calc.ytd(act_by_m, l0_cut)
        roy = calc.roy(fc_by_m, l0_cut)
        adjv = calc.dsum(l0_adj.get((cc, bu, m), Z) for m in R.MONTHS if m > l0_cut)
        outlook_ex = calc.full_year_outlook(act_by_m, fc_by_m, l0_cut)
        outlook = calc.adjusted_plan(outlook_ex, adjv)
        units = int(sum(erp_units.get((cc, bu, m), Z) for m in R.MONTHS if m <= l0_cut)
                    + sum(l0_units.get((cc, bu, m), Z) for m in R.MONTHS if m > l0_cut))
        pyfy = calc.dsum(py_net.get((cc, bu, m), Z) for m in R.PY_MONTHS)
        py_units = int(sum(erp_py_units.get((cc, bu, m), Z) for m in R.PY_MONTHS))
        projfy = calc.dsum((fin_net.get((cc, bu, m)) if m <= P else proj_net.get((cc, bu, m))) for m in R.MONTHS)
        budfy = fy_budget_combo[(cc, bu)]
        lr = lrfp.get((cc, bu, R.FY))
        annual.append({
            "country_code": cc, "region_code": g["region_code"], "bu_code": bu, "franchise_code": _bu_fr(bu),
            "fiscal_year": R.FY, "actual_cutoff": l0_cut, "ytd_actual": ytd, "roy_forecast": roy, "adjustments": adjv,
            "fy_outlook_excl_adj": outlook_ex, "fy_outlook": outlook, "fy_units": units,
            "asp": calc.average_selling_price(outlook_ex, units), "fin_actual_ytd": calc.dsum(fin_net.get((cc, bu, m)) for m in R.MONTHS if m <= P),
            "fin_published_period": P, "budget_fy": budfy, "projection_fy": projfy, "lrfp_fy": calc.money(lr) if lr is not None else None,
            "lrfp_next_fy": calc.money(lrfp.get((cc, bu, R.FY + 1))) if (cc, bu, R.FY + 1) in lrfp else None,
            "py_actual_fy": pyfy, "py_units": py_units, "py_asp": calc.average_selling_price(calc.dsum(erp_py_rev.get((cc, bu, m), Z) for m in R.PY_MONTHS), py_units),
            "dp_vs_budget": calc.variance(outlook, budfy), "dp_vs_budget_pct": calc.variance_pct(outlook, budfy),
            "dp_vs_projection": calc.variance(outlook, projfy), "dp_vs_projection_pct": calc.variance_pct(outlook, projfy),
            "dp_vs_lrfp": calc.variance(outlook, lr), "yoy_growth_pct": calc.yoy_growth(outlook, pyfy), **run_meta})

    # ── demand-plan evolution, outlook by segment, decomposition, adjustments ────────────────────
    actuals_item = {(f"{r['country_code']}|{r['sku']}", r["month"]): Decimal(str(r["revenue"])) for r in sales26}
    units_item = {(f"{r['country_code']}|{r['sku']}", r["month"]): int(r["units"]) for r in sales26}
    fc_item = {(r["submission_id"], f"{r['country_code']}|{r['sku']}", r["month"]): Decimal(str(r["revenue"])) for r in dp_rows}
    fcu_item = {(r["submission_id"], f"{r['country_code']}|{r['sku']}", r["month"]): int(r["units"]) for r in dp_rows}
    adj_ctx = {(r["submission_id"], f"{r['country_code']}|{r['franchise_code']}|{r['bu_code']}", r["month"]): Decimal(str(r["amount"]))
               for r in adj_rows}
    item_bu = {f"{r['country_code']}|{r['sku']}": r["bu_code"] for r in sales26 + dp_rows}
    seg_item = {k: seg_of_sku.get(k.split("|")[1], "BASE") for k in item_bu}
    evo = []
    for s in subs:
        sid, cut = s["submission_id"], s["cutoff_month"]
        for fr in R.FRANCHISES:
            fcode = fr["franchise_code"]
            for m in R.MONTHS:
                its = [i for i, b in item_bu.items() if _bu_fr(b) == fcode]
                if m <= cut:
                    rev = calc.dsum(actuals_item.get((i, m)) for i in its)
                    un = sum(units_item.get((i, m), 0) for i in its)
                    a = Z
                else:
                    rev = calc.dsum(fc_item.get((sid, i, m)) for i in its)
                    un = sum(fcu_item.get((sid, i, m), 0) for i in its)
                    a = calc.dsum(v for (s2, ctx, m2), v in adj_ctx.items() if s2 == sid and m2 == m and ctx.split("|")[1] == fcode)
                evo.append({"submission_id": sid, "submission_label": s["label"], "cycle_month": s["cycle_month"],
                            "cutoff_month": cut, "franchise_code": fcode, "month": m, "is_actual": m <= cut,
                            "revenue": rev, "units": int(un), "adjustments": a, "revenue_with_adj": calc.adjusted_plan(rev, a),
                            **run_meta})

    seg_rows = []
    q4 = [m for m in R.MONTHS if R.quarter_of(m) == "Q4"]
    sep_dec = [m for m in R.MONTHS if m >= f"{R.FY}-09"]
    for s in subs:
        sid, cut = s["submission_id"], s["cutoff_month"]
        for b in R.BUSINESS_UNITS:
            bu = b["bu_code"]
            for seg in ("BASE", "NPI"):
                its = [i for i, x in item_bu.items() if x == bu and seg_item[i] == seg]
                if not its:
                    continue
                ytd = calc.dsum(actuals_item.get((i, m)) for i in its for m in R.MONTHS if m <= cut)
                roy = calc.dsum(fc_item.get((sid, i, m)) for i in its for m in R.MONTHS if m > cut)
                units = sum(units_item.get((i, m), 0) for i in its for m in R.MONTHS if m <= cut) + \
                    sum(fcu_item.get((sid, i, m), 0) for i in its for m in R.MONTHS if m > cut)
                seg_rows.append({"submission_id": sid, "submission_label": s["label"], "cutoff_month": cut, "bu_code": bu,
                                 "franchise_code": b["franchise_code"], "segment": seg, "ytd_actual": ytd, "roy_forecast": roy,
                                 "fy_outlook": calc.money(ytd + roy), "units_fy": int(units),
                                 "fcst_oct_dec": calc.dsum(fc_item.get((sid, i, m)) for i in its for m in q4),
                                 "fcst_sep_dec": calc.dsum(fc_item.get((sid, i, m)) for i in its for m in sep_dec) if cut < f"{R.FY}-09" else None,
                                 **run_meta})
            adjs = [v for (s2, ctx, m), v in adj_ctx.items() if s2 == sid and ctx.split("|")[2] == bu and m > cut]
            if adjs:
                seg_rows.append({"submission_id": sid, "submission_label": s["label"], "cutoff_month": cut, "bu_code": bu,
                                 "franchise_code": b["franchise_code"], "segment": "ADJ", "ytd_actual": Z,
                                 "roy_forecast": calc.dsum(adjs), "fy_outlook": calc.dsum(adjs), "units_fy": 0,
                                 "fcst_oct_dec": calc.dsum(v for (s2, ctx, m), v in adj_ctx.items() if s2 == sid and ctx.split("|")[2] == bu and m in q4),
                                 "fcst_sep_dec": calc.dsum(v for (s2, ctx, m), v in adj_ctx.items() if s2 == sid and ctx.split("|")[2] == bu and m in sep_dec) if cut < f"{R.FY}-09" else None,
                                 **run_meta})

    comps_rows, recon_total = [], []
    pairs = [("L1", "L0"), ("L2", "L1"), ("L2", "L0")]
    for a, b in pairs:
        if a not in by_label or b not in by_label:
            continue
        prev, new = by_label[a], by_label[b]
        total: dict[str, Decimal] = defaultdict(lambda: Z)
        for bu_d in R.BUSINESS_UNITS:
            bu = bu_d["bu_code"]
            act = {k: v for k, v in actuals_item.items() if item_bu.get(k[0]) == bu}
            fcs = {k: v for k, v in fc_item.items() if item_bu.get(k[1]) == bu}
            adjs = {k: v for k, v in adj_ctx.items() if k[1].split("|")[2] == bu}
            comps = calc.decompose(prev, new, act, fcs, adjs, seg_item)
            for order, comp in enumerate(calc.COMPONENTS):
                comps_rows.append({"comparison_id": f"{a}_{b}", "comparison_label": f"{a} -> {b}",
                                   "from_submission": prev["submission_id"], "to_submission": new["submission_id"],
                                   "from_label": a, "to_label": b, "bu_code": bu, "franchise_code": bu_d["franchise_code"],
                                   "component": comp, "component_label": calc.COMPONENT_LABEL[comp],
                                   "value": comps[comp], "sort_order": order, **run_meta})
                total[comp] += comps[comp]
            total["RESIDUAL"] += comps["RESIDUAL"]
        total_full = calc.decompose(prev, new, actuals_item, fc_item, adj_ctx, seg_item)
        recon_total.append((f"{a} -> {b}", dict(total), total_full))

    adj_an = []
    for s in subs:
        sid, cut = s["submission_id"], s["cutoff_month"]
        fmonths = [m for m in R.MONTHS if m > cut]
        for (cc, bu) in combos:
            for q in sorted({R.quarter_of(m) for m in fmonths}):
                qm = [m for m in fmonths if R.quarter_of(m) == q]
                base = calc.dsum(fc_item.get((sid, i, m)) for i, x in item_bu.items() if x == bu and i.startswith(cc + "|") for m in qm)
                recs = [(k, v) for k, v in adj_ctx.items() if k[0] == sid and k[2] in qm and k[1].startswith(cc + "|") and k[1].endswith("|" + bu)]
                av = calc.dsum(v for _k, v in recs)
                adj_an.append({"submission_id": sid, "submission_label": s["label"], "country_code": cc,
                               "region_code": R.geo(cc)["region_code"], "bu_code": bu, "franchise_code": _bu_fr(bu),
                               "quarter": q, "months": ",".join(qm), "plan_without_adj": base, "adjustments": av,
                               "plan_with_adj": calc.adjusted_plan(base, av), "adjustment_records": len(recs), **run_meta})

    gold = {
        "gold_business_performance_monthly": monthly, "gold_ops_performance_monthly": ops,
        "gold_quarterly_performance": quarterly, "gold_annual_outlook": annual,
        "gold_plan_evolution_monthly": evo, "gold_plan_outlook_bu": seg_rows,
        "gold_forecast_decomposition": comps_rows, "gold_adjustment_analysis": adj_an,
    }

    # ═══ §10 data-quality and reconciliation checks ═══════════════════════════════════════════════
    pack = meta.get("pack")
    period = meta["period"]
    # 1 source-to-output
    if pack:
        src = calc.dsum(r["net_sales"] for r in pack["actuals"])
        sil = calc.dsum(r["net_sales"] for r in fin26 + fin25 if r["month"] == period)
        out = calc.dsum(r["fin_net_sales_actual"] for r in monthly if r["month"] == period)
        ck.add("SOURCE_TO_OUTPUT", "Source-to-Output Reconciliation", "Reconciliation", src == sil == out, "CRITICAL",
               src, out, f"Cleansed workbook Actuals {src:,.2f} = silver {sil:,.2f} = gold {out:,.2f} for {period}")
    else:
        tot_s = calc.dsum(r["net_sales"] for r in fin26)
        tot_g = calc.dsum(r["fin_net_sales_actual"] for r in monthly)
        ck.add("SOURCE_TO_OUTPUT", "Source-to-Output Reconciliation", "Reconciliation", tot_s == tot_g, "CRITICAL",
               tot_s, tot_g, "Silver finance actuals = gold monthly actuals (no pack in this run)")
    # 2 mapping completeness
    findings = meta.get("mapping_findings") or []
    ck.add("MAPPING_COMPLETENESS", "Mapping Completeness", "Data quality", not findings, "CRITICAL", 0, len(findings),
           f"{meta.get('mapping_resolved', 0)} coded values resolved through approved mappings; "
           + (f"unmapped: {', '.join(sorted({str(f['value']) for f in findings})[:6])}" if findings else "none unmapped"))
    # 3 duplicates
    def dups(rows, keys):
        seen, d = set(), 0
        for r in rows:
            k = tuple(r[x] for x in keys)
            d += k in seen
            seen.add(k)
        return d
    dup_total = sum([dups(fin26, ("country_code", "bu_code", "month")), dups(fin25, ("country_code", "bu_code", "month")),
                     dups(silver["silver_fin_projection"], ("country_code", "bu_code", "month")),
                     dups(sales26, ("country_code", "sku", "month")), dups(dp_rows, ("submission_id", "country_code", "sku", "month")),
                     dups(adj_rows, ("adjustment_id",)), dups(monthly, ("country_code", "bu_code", "month")),
                     dups(comps_rows, ("comparison_id", "bu_code", "component"))])
    ck.add("DUPLICATE_VALIDATION", "Duplicate Validation", "Data quality", dup_total == 0, "CRITICAL", 0, dup_total,
           "Unique keys in finance, sales, demand plan, adjustments and gold facts")
    # 4 reporting period
    bad_period = [r["month"] for r in fin26 if r["month"] > erp_close]
    proj_bad = [r for r in silver["silver_fin_projection"] if pack and r.get("source_submission_id") == meta.get("submission_id") and r["month"] <= period]
    ok4 = not bad_period and not proj_bad and P == period
    ck.add("REPORTING_PERIOD", "Reporting Period Validation", "Data quality", ok4, "CRITICAL", period, P,
           f"Latest finance actual month {P}; ERP closed through {erp_close}; projection rows of this pack all after {period}")
    # 5 financial values
    nulls = sum(1 for r in fin26 if r["net_sales"] is None or Decimal(str(r["net_sales"])) < 0)
    ratios = [float(Decimal(str(r["vmc"])) / Decimal(str(r["net_sales"]))) for r in fin26 if r["net_sales"]]
    bad_ratio = sum(1 for x in ratios if not 0.05 < x < 0.8)
    outliers = []
    for r in fin26:
        b = bud_net.get(key3(r))
        if b and abs(Decimal(str(r["net_sales"])) / b - 1) > Decimal("0.25"):
            outliers.append(f"{r['country_code']}-{r['bu_code']}-{r['month']}")
    ck.add("FINANCIAL_VALUE", "Financial Value Validation", "Data quality", nulls == 0 and bad_ratio == 0, "CRITICAL", 0,
           nulls + bad_ratio, f"{len(fin26)} finance rows: no missing/negative net sales, VMC ratio in range")
    ck.add("FINANCIAL_VALUE_OUTLIERS", "Financial Value Validation (vs budget +/-25%)", "Data quality", not outliers, "WARNING",
           0, len(outliers), "Rows deviating from budget by more than 25%: " + (", ".join(outliers[:5]) or "none"), warn=True)
    # 6 forecast submission completeness
    active_items = {f"{r['country_code']}|{r['sku']}" for r in sales26 if r["month"] == erp_close}
    gaps = []
    for s in subs:
        fm = [m for m in R.MONTHS if m > s["cutoff_month"]]
        have = {(r["country_code"] + "|" + r["sku"], r["month"]) for r in dp_rows if r["submission_id"] == s["submission_id"]}
        miss = [(i, m) for i in active_items for m in fm if (i, m) not in have]
        if miss:
            gaps.append(f"{s['label']}: {len(miss)} item-months missing")
    cyc = [s["cycle_month"] for s in subs]
    consecutive = all(R.prev_month(cyc[k]) == cyc[k + 1] for k in range(len(cyc) - 1))
    ok6 = len(subs) >= 3 and consecutive and not gaps
    ck.add("FORECAST_SUBMISSION_COMPLETENESS", "Forecast Submission Completeness", "Data quality", ok6, "CRITICAL", 3, len(subs),
           f"Submissions {', '.join(s['label'] + '=' + s['cycle_month'] for s in subs)}; consecutive={consecutive}; "
           + ("; ".join(gaps) or "every active item forecast for every forecast month"))
    # 7 adjustment reconciliation
    bad_adj = sum(1 for r in adj_an if calc.money(r["plan_without_adj"] + r["adjustments"]) != r["plan_with_adj"])
    n_in = sum(1 for r in adj_rows if r["month"] > next(s["cutoff_month"] for s in subs if s["submission_id"] == r["submission_id"]))
    n_out = sum(r["adjustment_records"] for r in adj_an)
    amt_in = calc.dsum(r["amount"] for r in adj_rows)
    amt_out = calc.dsum(r["adjustments"] for r in adj_an)
    no_sku = sum(1 for r in adj_rows if not r.get("sku"))
    ck.add("ADJUSTMENT_RECONCILIATION", "Adjustment Reconciliation", "Reconciliation",
           bad_adj == 0 and n_in == n_out and amt_in == amt_out, "CRITICAL", amt_in, amt_out,
           f"Base + adjustments = adjusted in all {len(adj_an)} rows; {n_out}/{n_in} adjustment records retained "
           f"({no_sku} without SKU kept at market/franchise/BU)")
    # 8 forecast movement reconciliation (per BU and total, to the cent; START/END cross-checked with evolution)
    worst = Z
    lines = []
    for label, tot, full in recon_total:
        a, b = label.split(" -> ")
        evo_start = calc.dsum(r["revenue_with_adj"] for r in evo if r["submission_label"] == a)
        evo_end = calc.dsum(r["revenue_with_adj"] for r in evo if r["submission_label"] == b)
        resid = abs(tot["RESIDUAL"]) + abs(full["RESIDUAL"]) + abs(tot["START"] - evo_start) + abs(tot["END"] - evo_end) \
            + abs(tot["END"] - full["END"])
        worst = max(worst, resid)
        lines.append(f"{label}: {calc.money(tot['START']):,.2f} + movements = {calc.money(tot['END']):,.2f} (residual {calc.money(tot['RESIDUAL']):,.2f})")
    ck.add("FORECAST_MOVEMENT_RECONCILIATION", "Forecast Movement Reconciliation", "Reconciliation", worst == 0, "CRITICAL",
           "0.00", calc.money(worst), "; ".join(lines))
    # 9 monthly vs quarterly, 10 quarterly vs annual (additive measures)
    mq_bad = 0
    for qr in quarterly:
        ms = [r for r in monthly if (r["country_code"], r["bu_code"], r["quarter"]) == (qr["country_code"], qr["bu_code"], qr["quarter"])]
        mq_bad += calc.dsum(r["budget_net_sales"] for r in ms) != qr["budget"]
        mq_bad += calc.dsum(r["py_net_sales"] for r in ms) != qr["py_actual"]
        mq_bad += calc.dsum(r["fin_net_sales_actual"] for r in ms) != qr["fin_actual"]
        mq_bad += calc.adjusted_plan(calc.dsum(r["demand_plan_l0"] for r in ms), calc.dsum(r["adjustments_l0"] for r in ms)) != qr["demand_plan"]
    ck.add("MONTHLY_QUARTERLY_RECONCILIATION", "Monthly and Quarterly Reconciliation", "Reconciliation", mq_bad == 0, "CRITICAL",
           0, mq_bad, f"{len(quarterly)} combo-quarters x 4 additive measures (budget, PY, finance actual, demand plan)")
    qa_bad = 0
    for an in annual:
        qs = [q for q in quarterly if (q["country_code"], q["bu_code"]) == (an["country_code"], an["bu_code"])]
        qa_bad += calc.dsum(q["budget"] for q in qs) != an["budget_fy"]
        qa_bad += calc.dsum(q["py_actual"] for q in qs) != an["py_actual_fy"]
        qa_bad += calc.dsum(q["demand_plan"] for q in qs) != an["fy_outlook"]
        qa_bad += calc.dsum(q["projection_outlook"] for q in qs) != an["projection_fy"]
    ck.add("ANNUAL_RECONCILIATION", "Annual Reconciliation", "Reconciliation", qa_bad == 0, "CRITICAL", 0, qa_bad,
           f"{len(annual)} combos x 4 additive measures: quarters sum to the annual total")
    # 11 cross-reporting
    diffs = []
    for r in fin26:
        e = erp_rev.get(key3(r))
        if e is not None and calc.money(e) != calc.money(r["net_sales"]):
            diffs.append((key3(r), calc.money(Decimal(str(r["net_sales"])) - e)))
    max_rel = max((abs(d) / abs(fin_net[k]) for k, d in diffs if fin_net.get(k)), default=Decimal(0))
    ck.add("CROSS_REPORTING_FIN_ERP", "Cross-Reporting: finance net sales = ERP sales", "Reconciliation", not diffs, "WARNING",
           calc.dsum(erp_rev.get(key3(r)) for r in fin26), calc.dsum(r["net_sales"] for r in fin26),
           f"{len(fin26)} country x BU x month cells compared; {len(diffs)} differ (max {float(max_rel):.4%})",
           warn=bool(diffs) and max_rel <= Decimal("0.005"))
    if pack:
        pb = calc.dsum(r["net_sales"] for r in pack["budget"])
        ab = calc.dsum(bud_net.get((cc, bu, period), Z) for cc, bu in combos)
        ck.add("CROSS_REPORTING_BUDGET", "Cross-Reporting: workbook budget = approved budget", "Reconciliation", pb == ab,
               "WARNING", ab, pb, f"Finance pack Budget sheet vs approved FY{R.FY % 100} AOP for {period}", warn=True)
    kpi_fy = calc.dsum(r["fy_outlook"] for r in annual)
    evo_fy = calc.dsum(r["revenue_with_adj"] for r in evo if r["submission_label"] == "L0")
    seg_fy = calc.dsum(r["fy_outlook"] for r in seg_rows if r["submission_label"] == "L0")
    ck.add("CROSS_REPORTING_OUTLOOK", "Cross-Reporting: one full-year outlook everywhere", "Reconciliation",
           kpi_fy == evo_fy == seg_fy, "CRITICAL", kpi_fy, evo_fy,
           f"Demand vs Financial {kpi_fy:,.2f} = Plan Evolution L0 {evo_fy:,.2f} = Base/NPI/ADJ {seg_fy:,.2f}")
    # 12 freshness
    latest = {
        "ERP sales": erp_close, "Demand plan L0 cutoff": l0_cut, "Inventory": max(inv_months) if inv_months else None,
        "Backorders": max((r["month"] for r in silver["silver_backorders"]), default=None),
        "Planning performance": max((r["month"] for r in silver["silver_planning_performance"]), default=None),
        "Finance actuals": P,
    }
    stale = [f"{k} ({v})" for k, v in latest.items() if not v or v < period]
    ck.add("DATA_FRESHNESS", "Data Freshness", "Data quality", not stale, "WARNING", period,
           min((v for v in latest.values() if v), default="-"),
           "Latest month per dataset: " + ", ".join(f"{k} {v}" for k, v in latest.items()), warn=True)
    return gold, ck.rows


def critical_failures(checks: list[dict]) -> list[dict]:
    return [c for c in checks if c["status"] == "FAIL" and c["severity"] == "CRITICAL"]
