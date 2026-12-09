"""Analytics read models over the published gold tables (§7, §8). Every number goes through ``uc13.calc`` so the
pages, the publish job and the DQ checks share one definition. Functions are pure: rows in, JSON-able dict out."""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from . import calc
from . import reference as R

Z = calc.ZERO
DIMS = {"region": "region_code", "country": "country_code", "franchise": "franchise_code", "bu": "bu_code"}
LABELS = {
    "region_code": {r["region_code"]: r["region"] for r in R.REGIONS},
    "country_code": {g["country_code"]: g["country"] for g in R.GEOGRAPHY},
    "franchise_code": {f["franchise_code"]: f["franchise"] for f in R.FRANCHISES},
    "bu_code": {b["bu_code"]: b["business_unit"] for b in R.BUSINESS_UNITS},
}


def f(x):
    """JSON number for money (float with cents) / passthrough."""
    if x is None:
        return None
    if isinstance(x, Decimal):
        return float(x)
    return x


def filt(rows: list[dict], flt: dict) -> list[dict]:
    out = []
    for r in rows:
        ok = True
        for k, col in DIMS.items():
            v = flt.get(k)
            if v and col in r and r[col] != v:
                ok = False
                break
        if ok:
            out.append(r)
    return out


def geo_filtered(flt: dict) -> bool:
    return bool(flt.get("region") or flt.get("country"))


def published_period(monthly: list[dict]) -> str | None:
    ms = [r["month"] for r in monthly if r.get("is_fin_actual")]
    return max(ms) if ms else None


def freshness(rows: list[dict]) -> dict:
    r = rows[0] if rows else {}
    return {"published_period": r.get("published_period"), "publish_run_id": r.get("publish_run_id"), "published_at": r.get("published_at")}


def options() -> dict:
    return {"regions": [{"code": r["region_code"], "label": r["region"]} for r in R.REGIONS],
            "countries": [{"code": g["country_code"], "label": g["country"], "region": g["region_code"]} for g in R.GEOGRAPHY],
            "franchises": [{"code": x["franchise_code"], "label": x["franchise"]} for x in R.FRANCHISES],
            "bus": [{"code": b["bu_code"], "label": b["business_unit"], "franchise": b["franchise_code"]} for b in R.BUSINESS_UNITS],
            "months": R.MONTHS, "views": list(calc.VIEWS)}


def _status(value, good, warn, higher_better=True):
    if value is None:
        return "na"
    if higher_better:
        return "good" if value >= good else "warn" if value >= warn else "bad"
    return "good" if value <= good else "warn" if value <= warn else "bad"


# ── §7 KPI performance ─────────────────────────────────────────────────────────────────────────────
def kpis(monthly: list[dict], ops: list[dict], month: str | None, view: str, flt: dict, by: str) -> dict:
    P = published_period(monthly) or R.BASELINE_PUBLISHED_PERIOD
    month = month or P
    view = view if view in calc.VIEWS else "YTD"
    win = calc.period_window(month, view)
    rows = filt(monthly, flt)
    act_months = [m for m in win if m <= P]
    fy_view = view == "FY"

    def s(col, months, rs=rows):
        return calc.dsum(r[col] for r in rs if r["month"] in months)

    sales = s("fin_net_sales_actual", act_months)
    if fy_view:
        sales = calc.money(sales + s("projection_net_sales", [m for m in win if m > P]))
    budget, proj = s("budget_net_sales", win), s("projection_net_sales", win)
    py = s("py_net_sales", win)
    vmc_a, cts_a = s("fin_vmc_actual", act_months), s("fin_cts_actual", act_months)
    vmc_b, cts_b = s("budget_vmc", act_months if not fy_view else win), s("budget_cts", act_months if not fy_view else win)
    vmc_py, cts_py = s("py_vmc", act_months), s("py_cts", act_months)
    sales_for_cost = s("fin_net_sales_actual", act_months)
    bud_for_cost = s("budget_net_sales", act_months)
    end = max([m for m in win if m <= R.LATEST_ACTUAL_MONTH] or [win[0]])
    bo_end = calc.dsum(r["backorder_value"] for r in rows if r["month"] == end)
    sales_end = calc.dsum((r["fin_net_sales_actual"] if r["month"] <= P else r["erp_sales_actual"]) for r in rows if r["month"] == end)
    bo_prev_m = R.prev_month(end)
    bo_prev = calc.dsum(r["backorder_value"] for r in rows if r["month"] == bo_prev_m) if bo_prev_m[:4] == end[:4] else None
    sales_prev = calc.dsum((r["fin_net_sales_actual"] if r["month"] <= P else r["erp_sales_actual"]) for r in rows if r["month"] == bo_prev_m)

    o = filt(ops, {k: v for k, v in flt.items() if k in ("franchise", "bu")})
    inv_end = max([m for m in {r["month"] for r in o} if m <= end] or [None]) if o else None
    oe = [r for r in o if r["month"] == inv_end]
    oy = [r for r in o if r["month"] == f"{int(month[:4]) - 1}-12"]

    def agg_ops(rs):
        if not rs:
            return {}
        gross, net = calc.dsum(r["gross_inventory"] for r in rs), calc.dsum(r["net_inventory"] for r in rs)
        vmc = None if any(r["vmc_t3m"] is None for r in rs) else calc.dsum(r["vmc_t3m"] for r in rs)
        days = rs[0]["days_t3m"]
        return {"gross": gross, "net": net, "eo": calc.dsum(r["eo_value"] for r in rs), "prov": calc.dsum(r["provision_value"] for r in rs),
                "gdii": calc.days_in_inventory(gross, vmc, days), "ndii": calc.days_in_inventory(net, vmc, days)}
    ae, ay = agg_ops(oe), agg_ops(oy)
    pw = [r for r in o if r["month"] in win and r.get("actual_units") is not None]
    acc = calc.forecast_accuracy(sum(r["abs_error_units"] for r in pw), sum(r["actual_units"] for r in pw)) if pw else None
    bias = calc.forecast_bias(sum(r["forecast_units"] for r in pw), sum(r["actual_units"] for r in pw)) if pw else None
    nrp = (sum(r["nrp_accuracy"] * r["actual_units"] for r in pw) / sum(r["actual_units"] for r in pw)) if pw else None
    geo = geo_filtered(flt)
    grain_note = "Inventory KPIs are held at plant / BU level and are not allocated to regions or countries" if geo else None

    def k(code, value, unit, **kw):
        d = next(x for x in calc.KPI_DEFINITIONS if x[0] == code)
        return {"code": code, "name": d[1], "category": d[2], "definition": d[3], "formula": d[4], "aggregation": d[5], "unit": unit,
                "value": f(value), **{a: f(b) for a, b in kw.items()}}
    vmc_pct, vmc_bpct = calc.ratio(vmc_a, sales_for_cost), calc.ratio(vmc_b, bud_for_cost if not fy_view else budget)
    cts_pct, cts_bpct = calc.ratio(cts_a, sales_for_cost), calc.ratio(cts_b, bud_for_cost if not fy_view else budget)
    bo_pct = calc.backorder_pct_of_sales(bo_end, sales_end)
    out_k = [
        k("SALES", sales, "usd", budget=budget, projection=proj, py=py, var_budget=calc.variance(sales, budget),
          var_budget_pct=calc.variance_pct(sales, budget), var_projection=calc.variance(sales, proj),
          var_projection_pct=calc.variance_pct(sales, proj), yoy_pct=calc.yoy_growth(sales, py),
          status=_status(calc.variance_pct(sales, budget), 0, -0.02),
          note=("FY = finance actuals through " + P + " + projection") if fy_view else (None if act_months == win else f"Actuals published through {P}")),
        k("VMC", vmc_a, "usd", budget=vmc_b, py=vmc_py, pct_of_sales=vmc_pct, budget_pct_of_sales=vmc_bpct,
          var_budget=calc.variance(vmc_a, vmc_b), status=_status(None if vmc_pct is None or vmc_bpct is None else vmc_pct - vmc_bpct, 0, 0.01, False),
          note="Actual months only"),
        k("CTS", cts_a, "usd", budget=cts_b, py=cts_py, pct_of_sales=cts_pct, budget_pct_of_sales=cts_bpct,
          var_budget=calc.variance(cts_a, cts_b), status=_status(None if cts_pct is None or cts_bpct is None else cts_pct - cts_bpct, 0, 0.005, False),
          note="Actual months only"),
        k("BACKORDER", bo_end, "usd", prior=bo_prev, as_of=end, status=_status(bo_pct, 0.02, 0.04, False)),
        k("BACKORDER_PCT", bo_pct, "pct", prior=calc.backorder_pct_of_sales(bo_prev, sales_prev) if bo_prev is not None else None, as_of=end,
          status=_status(bo_pct, 0.02, 0.04, False)),
    ]
    if not geo and ae:
        out_k += [
            k("GROSS_INVENTORY", ae["gross"], "usd", year_start=ay.get("gross"), as_of=inv_end, status=_status(calc.variance_pct(ae["gross"], ay.get("gross")), 0.03, 0.06, False)),
            k("NET_INVENTORY", ae["net"], "usd", year_start=ay.get("net"), provision=ae["prov"], as_of=inv_end,
              status=_status(calc.variance_pct(ae["net"], ay.get("net")), 0.03, 0.06, False)),
            k("GROSS_DII", ae["gdii"], "days", year_start=ay.get("gdii"), as_of=inv_end,
              status=_status(None if ae["gdii"] is None or ay.get("gdii") is None else ae["gdii"] - ay["gdii"], 0, 10, False),
              note=None if ae["gdii"] is not None else "Awaiting validated VMC for the trailing quarter"),
            k("NET_DII", ae["ndii"], "days", year_start=ay.get("ndii"), as_of=inv_end,
              status=_status(None if ae["ndii"] is None or ay.get("ndii") is None else ae["ndii"] - ay["ndii"], 0, 10, False),
              note=None if ae["ndii"] is not None else "Awaiting validated VMC for the trailing quarter"),
            k("EO_INVENTORY", ae["eo"], "usd", year_start=ay.get("eo"), provision=ae["prov"], pct_of_gross=calc.ratio(ae["eo"], ae["gross"]),
              as_of=inv_end, status=_status(calc.ratio(ae["eo"], ae["gross"]), 0.05, 0.07, False)),
            k("FORECAST_ACCURACY", acc, "pct", target=R.KPI_TARGETS["forecast_accuracy"], status=_status(acc, R.KPI_TARGETS["forecast_accuracy"], 0.8)),
            k("FORECAST_BIAS", bias, "pct", target=R.KPI_TARGETS["forecast_bias_abs"],
              status=_status(abs(bias) if bias is not None else None, R.KPI_TARGETS["forecast_bias_abs"], 0.08, False)),
            k("NRP_ACCURACY", nrp, "pct", target=R.KPI_TARGETS["nrp_accuracy"], status=_status(nrp, R.KPI_TARGETS["nrp_accuracy"], 0.85)),
        ]
    col = DIMS.get(by, "region_code")
    members = sorted({r[col] for r in rows})
    breakdown = []
    for mbr in members:
        rs = [r for r in rows if r[col] == mbr]
        a = s("fin_net_sales_actual", act_months, rs)
        if fy_view:
            a = calc.money(a + s("projection_net_sales", [m for m in win if m > P], rs))
        b, p_, pyv = s("budget_net_sales", win, rs), s("projection_net_sales", win, rs), s("py_net_sales", win, rs)
        bo = calc.dsum(r["backorder_value"] for r in rs if r["month"] == end)
        se = calc.dsum((r["fin_net_sales_actual"] if r["month"] <= P else r["erp_sales_actual"]) for r in rs if r["month"] == end)
        breakdown.append({"code": mbr, "label": LABELS[col].get(mbr, mbr), "sales": f(a), "budget": f(b), "projection": f(p_), "py": f(pyv),
                          "var_budget": f(calc.variance(a, b)), "var_budget_pct": calc.variance_pct(a, b), "yoy_pct": calc.yoy_growth(a, pyv),
                          "vmc_pct": calc.ratio(s("fin_vmc_actual", act_months, rs), s("fin_net_sales_actual", act_months, rs)),
                          "cts_pct": calc.ratio(s("fin_cts_actual", act_months, rs), s("fin_net_sales_actual", act_months, rs)),
                          "backorder": f(bo), "backorder_pct": calc.backorder_pct_of_sales(bo, se)})
    trend = []
    for m in R.MONTHS:
        rs = [r for r in rows if r["month"] == m]
        trend.append({"month": m, "actual": f(calc.dsum(r["fin_net_sales_actual"] for r in rs)) if m <= P else None,
                      "erp_actual": f(calc.dsum(r["erp_sales_actual"] for r in rs)) if m <= R.LATEST_ACTUAL_MONTH else None,
                      "budget": f(calc.dsum(r["budget_net_sales"] for r in rs)), "projection": f(calc.dsum(r["projection_net_sales"] for r in rs)),
                      "py": f(calc.dsum(r["py_net_sales"] for r in rs))})
    ops_trend = []
    for m in sorted({r["month"] for r in o}):
        a_ = agg_ops([r for r in o if r["month"] == m])
        pm = [r for r in o if r["month"] == m and r.get("actual_units") is not None]
        ops_trend.append({"month": m, "gross_inventory": f(a_["gross"]), "net_inventory": f(a_["net"]), "eo": f(a_["eo"]),
                          "gross_dii": a_["gdii"], "net_dii": a_["ndii"],
                          "forecast_accuracy": calc.forecast_accuracy(sum(r["abs_error_units"] for r in pm), sum(r["actual_units"] for r in pm)) if pm else None,
                          "forecast_bias": calc.forecast_bias(sum(r["forecast_units"] for r in pm), sum(r["actual_units"] for r in pm)) if pm else None})
    return {"period": month, "view": view, "window": win, "published_period": P, "by": by, "filters": flt, "kpis": out_k,
            "breakdown": breakdown, "trend": trend, "ops_trend": ops_trend, "grain_note": grain_note,
            "pending_note": None if month <= P else f"Finance actuals for {month} are not yet validated; actuals shown through {P}",
            **freshness(monthly)}


# ── §8.1 demand vs financial ──────────────────────────────────────────────────────────────────────
def demand_financial(monthly, annual, flt: dict, by: str, adjusted: bool = True) -> dict:
    rows, an = filt(monthly, flt), filt(annual, flt)
    P = published_period(monthly)
    months = []
    for m in R.MONTHS:
        rs = [r for r in rows if r["month"] == m]
        dp = calc.dsum(r["demand_plan_l0"] for r in rs)
        adj = calc.dsum(r["adjustments_l0"] for r in rs)
        dpa = calc.adjusted_plan(dp, adj) if adjusted else dp
        units = sum(r["demand_plan_l0_units"] for r in rs)
        bud, proj, pyv = (calc.dsum(r[c] for r in rs) for c in ("budget_net_sales", "projection_net_sales", "py_net_sales"))
        pyu = sum(r["py_units"] for r in rs)
        months.append({"month": m, "quarter": R.quarter_of(m), "is_actual": all(r["is_erp_actual"] for r in rs) if rs else False,
                       "demand_plan": f(dpa), "demand_plan_excl_adj": f(dp), "adjustments": f(adj), "units": units,
                       "asp": f(calc.average_selling_price(dp, units)), "fin_actual": f(calc.dsum(r["fin_net_sales_actual"] for r in rs)) if P and m <= P else None,
                       "erp_actual": f(calc.dsum(r["erp_sales_actual"] for r in rs)) if m <= R.LATEST_ACTUAL_MONTH else None,
                       "budget": f(bud), "projection": f(proj), "py": f(pyv), "py_asp": f(calc.average_selling_price(pyv, pyu)),
                       "dp_vs_budget": f(calc.variance(dpa, bud)), "dp_vs_budget_pct": calc.variance_pct(dpa, bud),
                       "dp_vs_projection": f(calc.variance(dpa, proj)), "dp_vs_projection_pct": calc.variance_pct(dpa, proj),
                       "yoy_pct": calc.yoy_growth(dpa, pyv)})
    quarters = []
    for q in ("Q1", "Q2", "Q3", "Q4"):
        ms = [x for x in months if x["quarter"] == q]
        dp = calc.dsum(x["demand_plan"] for x in ms)
        bud, proj, pyv = (calc.dsum(x[c] for x in ms) for c in ("budget", "projection", "py"))
        quarters.append({"quarter": q, "demand_plan": f(dp), "budget": f(bud), "projection": f(proj), "py": f(pyv),
                         "dp_vs_budget": f(calc.variance(dp, bud)), "dp_vs_budget_pct": calc.variance_pct(dp, bud),
                         "dp_vs_projection": f(calc.variance(dp, proj)), "dp_vs_projection_pct": calc.variance_pct(dp, proj),
                         "yoy_pct": calc.yoy_growth(dp, pyv)})

    def fy(rs):
        ytd, roy, adj = (calc.dsum(r[c] for r in rs) for c in ("ytd_actual", "roy_forecast", "adjustments"))
        outlook = calc.adjusted_plan(calc.money(ytd + roy), adj) if adjusted else calc.money(ytd + roy)
        units = sum(r["fy_units"] for r in rs)
        bud, proj, pyv = (calc.dsum(r[c] for r in rs) for c in ("budget_fy", "projection_fy", "py_actual_fy"))
        lr = calc.dsum(r["lrfp_fy"] for r in rs)
        lr2 = calc.dsum(r["lrfp_next_fy"] for r in rs)
        pyu = sum(r["py_units"] for r in rs)
        return {"ytd_actual": f(ytd), "roy_forecast": f(calc.adjusted_plan(roy, adj) if adjusted else roy), "adjustments": f(adj),
                "fy_outlook": f(outlook), "units": units, "asp": f(calc.average_selling_price(calc.money(ytd + roy), units)),
                "py_asp": f(calc.average_selling_price(pyv, pyu)), "budget": f(bud), "projection": f(proj), "lrfp": f(lr), "lrfp_next": f(lr2),
                "py": f(pyv), "fin_actual_ytd": f(calc.dsum(r["fin_actual_ytd"] for r in rs)),
                "dp_vs_budget": f(calc.variance(outlook, bud)), "dp_vs_budget_pct": calc.variance_pct(outlook, bud),
                "dp_vs_projection": f(calc.variance(outlook, proj)), "dp_vs_projection_pct": calc.variance_pct(outlook, proj),
                "dp_vs_lrfp": f(calc.variance(outlook, lr)), "dp_vs_lrfp_pct": calc.variance_pct(outlook, lr), "yoy_pct": calc.yoy_growth(outlook, pyv)}
    col = DIMS.get(by, "franchise_code")
    breakdown = [{"code": m, "label": LABELS[col].get(m, m), **fy([r for r in an if r[col] == m])} for m in sorted({r[col] for r in an})]
    cut = an[0]["actual_cutoff"] if an else R.LATEST_ACTUAL_MONTH
    return {"adjusted": adjusted, "filters": flt, "by": by, "actual_cutoff": cut, "fin_published_period": P, "months": months,
            "quarters": quarters, "fy": fy(an), "breakdown": breakdown, **freshness(monthly)}


# ── §8.2 quarterly ─────────────────────────────────────────────────────────────────────────────────
def quarterly(qrows, annual, flt: dict, adjusted: bool = True) -> dict:
    rs, an = filt(qrows, flt), filt(annual, flt)
    dp_col = "demand_plan" if adjusted else "demand_plan_base"
    fy_bud = calc.dsum(r["budget_fy"] for r in an)
    out = []
    for q in ("Q1", "Q2", "Q3", "Q4"):
        x = [r for r in rs if r["quarter"] == q]
        pyv, bud, dp = calc.dsum(r["py_actual"] for r in x), calc.dsum(r["budget"] for r in x), calc.dsum(r[dp_col] for r in x)
        v = calc.variance(dp, bud)
        out.append({"quarter": q, "py_actual": f(pyv), "budget": f(bud), "demand_plan": f(dp), "fin_actual": f(calc.dsum(r["fin_actual"] for r in x)),
                    "dp_vs_budget": f(v), "dp_vs_budget_pct": calc.variance_pct(dp, bud), "budget_vs_py": f(calc.variance(bud, pyv)),
                    "budget_vs_py_pct": calc.variance_pct(bud, pyv), "budget_phasing_pct": calc.ratio(bud, fy_bud),
                    "dp_phasing_pct": None, "dp_growth_pct": calc.yoy_growth(dp, pyv),
                    "verdict": "exceeds commitment" if v is not None and v > 0 else "short of commitment"})
    tot_dp = calc.dsum(o["demand_plan"] for o in out)
    for o in out:
        o["dp_phasing_pct"] = calc.ratio(o["demand_plan"], tot_dp)
    pyv, bud = calc.dsum(o["py_actual"] for o in out), calc.dsum(o["budget"] for o in out)
    fy = {"quarter": "FY", "py_actual": f(pyv), "budget": f(bud), "demand_plan": f(tot_dp), "dp_vs_budget": f(calc.variance(tot_dp, bud)),
          "dp_vs_budget_pct": calc.variance_pct(tot_dp, bud), "budget_vs_py": f(calc.variance(bud, pyv)), "budget_vs_py_pct": calc.variance_pct(bud, pyv),
          "budget_phasing_pct": 1.0 if bud else None, "dp_phasing_pct": 1.0 if tot_dp else None, "dp_growth_pct": calc.yoy_growth(tot_dp, pyv),
          "lrfp_next_fy": f(calc.dsum(r["lrfp_next_fy"] for r in an)),
          "next_year_growth_expectation": calc.yoy_growth(calc.dsum(r["lrfp_next_fy"] for r in an), tot_dp)}
    return {"adjusted": adjusted, "filters": flt, "quarters": out, "fy": fy, **freshness(qrows)}


# ── §8.3 plan evolution ────────────────────────────────────────────────────────────────────────────
def plan_evolution(evo, seg, flt: dict, adjusted: bool = True) -> dict:
    rs = [r for r in evo if not flt.get("franchise") or r["franchise_code"] == flt["franchise"]]
    labels = sorted({r["submission_label"] for r in rs})
    subs = []
    series: dict[str, list] = {}
    fy_tot = {}
    for lab in labels:
        x = [r for r in rs if r["submission_label"] == lab]
        cut = x[0]["cutoff_month"]
        fc_months = sorted({r["month"] for r in x if not r["is_actual"]})
        subs.append({"label": lab, "submission_id": x[0]["submission_id"], "cycle_month": x[0]["cycle_month"], "cutoff_month": cut,
                     "actual_period": f"{R.MONTHS[0]} to {cut}", "forecast_period": f"{fc_months[0]} to {fc_months[-1]}" if fc_months else "-"})
        cum, cum_u, pts = Z, 0, []
        for m in R.MONTHS:
            mm = [r for r in x if r["month"] == m]
            rev = calc.dsum(r["revenue_with_adj" if adjusted else "revenue"] for r in mm)
            u = sum(r["units"] for r in mm)
            cum, cum_u = cum + rev, cum_u + u
            pts.append({"month": m, "revenue": f(rev), "units": u, "asp": f(calc.average_selling_price(calc.dsum(r["revenue"] for r in mm), u)),
                        "cum_revenue": f(cum), "cum_units": cum_u, "is_actual": m <= cut})
        series[lab] = pts
        fy_rev = calc.money(cum)
        fy_tot[lab] = {"revenue": fy_rev, "units": cum_u, "asp": calc.average_selling_price(calc.dsum(r["revenue"] for r in x), cum_u)}
    comps = []
    for a, b in (("L1", "L0"), ("L2", "L1"), ("L2", "L0")):
        if a in fy_tot and b in fy_tot:
            A, B = fy_tot[a], fy_tot[b]
            comps.append({"comparison": f"{a} vs {b}", "from": a, "to": b, "from_revenue": f(A["revenue"]), "to_revenue": f(B["revenue"]),
                          "revenue_change": f(calc.forecast_revision(B["revenue"], A["revenue"])), "revenue_change_pct": calc.variance_pct(B["revenue"], A["revenue"]),
                          "from_units": A["units"], "to_units": B["units"], "units_change": B["units"] - A["units"],
                          "from_asp": f(A["asp"]), "to_asp": f(B["asp"]), "asp_change": f(calc.variance(B["asp"], A["asp"]))})
    sg = [r for r in seg if (not flt.get("franchise") or r["franchise_code"] == flt["franchise"]) and (not flt.get("bu") or r["bu_code"] == flt["bu"])]
    by_bu = []
    for b in R.BUSINESS_UNITS:
        x = [r for r in sg if r["bu_code"] == b["bu_code"] and (adjusted or r["segment"] != "ADJ")]
        if not x:
            continue
        row = {"bu_code": b["bu_code"], "label": b["business_unit"]}
        for lab in labels:
            row[lab] = f(calc.dsum(r["fy_outlook"] for r in x if r["submission_label"] == lab))
        by_bu.append(row)
    return {"adjusted": adjusted, "filters": flt, "submissions": subs, "series": series, "comparisons": comps, "by_bu": by_bu, **freshness(evo)}


# ── §8.4 decomposition ─────────────────────────────────────────────────────────────────────────────
def decomposition(dec, comparison: str, flt: dict) -> dict:
    comparison = comparison if comparison in ("L1_L0", "L2_L1", "L2_L0") else "L1_L0"
    rs = [r for r in dec if r["comparison_id"] == comparison and (not flt.get("franchise") or r["franchise_code"] == flt["franchise"])
          and (not flt.get("bu") or r["bu_code"] == flt["bu"])]
    tot = defaultdict(lambda: Z)
    for r in rs:
        tot[r["component"]] += Decimal(str(r["value"]))
    steps, running = [], Z
    for comp in calc.COMPONENTS:
        v = calc.money(tot[comp])
        if comp == "START":
            steps.append({"component": comp, "label": calc.COMPONENT_LABEL[comp], "value": f(v), "base": 0.0, "end": f(v), "kind": "total"})
            running = v
        elif comp == "END":
            steps.append({"component": comp, "label": calc.COMPONENT_LABEL[comp], "value": f(v), "base": 0.0, "end": f(v), "kind": "total"})
        else:
            lo, hi = (running + v, running) if v < 0 else (running, running + v)
            steps.append({"component": comp, "label": calc.COMPONENT_LABEL[comp], "value": f(v), "base": f(lo), "end": f(hi),
                          "kind": "decrease" if v < 0 else "increase" if v > 0 else "zero"})
            running = calc.money(running + v)
    comps = {c: calc.money(tot[c]) for c in calc.COMPONENTS}
    residual = calc.money(comps["END"] - comps["START"] - sum(comps[c] for c in calc.COMPONENTS[1:5]))
    by_bu = []
    for b in R.BUSINESS_UNITS:
        x = {r["component"]: r["value"] for r in rs if r["bu_code"] == b["bu_code"]}
        if x:
            by_bu.append({"bu_code": b["bu_code"], "label": b["business_unit"], **{c: f(x.get(c)) for c in calc.COMPONENTS},
                          "net_movement": f(calc.variance(x.get("END"), x.get("START")))})
    labels = rs[0] if rs else {}
    drivers = sorted([s for s in steps if s["kind"] in ("increase", "decrease")], key=lambda s: -abs(s["value"]))
    return {"comparison": comparison, "comparison_label": labels.get("comparison_label", comparison.replace("_", " -> ")),
            "from_submission": labels.get("from_submission"), "to_submission": labels.get("to_submission"), "filters": flt,
            "steps": steps, "net_movement": f(calc.money(comps["END"] - comps["START"])), "residual": f(residual),
            "reconciles": calc.reconciles(comps) and residual == 0, "by_bu": by_bu,
            "main_driver": drivers[0]["label"] if drivers else None, **freshness(dec)}


# ── §8.5 base vs NPI ───────────────────────────────────────────────────────────────────────────────
def base_npi(seg, dec, flt: dict) -> dict:
    rs = [r for r in seg if (not flt.get("franchise") or r["franchise_code"] == flt["franchise"]) and (not flt.get("bu") or r["bu_code"] == flt["bu"])]
    labels = sorted({r["submission_label"] for r in rs})
    outlook = []
    for lab in labels:
        x = [r for r in rs if r["submission_label"] == lab]
        outlook.append({"label": lab, "cutoff_month": x[0]["cutoff_month"], **{s.lower(): f(calc.dsum(r["fy_outlook"] for r in x if r["segment"] == s))
                                                                                for s in ("BASE", "NPI", "ADJ")},
                        "npi_share": calc.ratio(calc.dsum(r["fy_outlook"] for r in x if r["segment"] == "NPI"), calc.dsum(r["fy_outlook"] for r in x))})
    comps = []
    for a, b, window, col in (("L1", "L0", "Oct-Dec", "fcst_oct_dec"), ("L2", "L1", "Sep-Dec", "fcst_sep_dec"), ("L2", "L0", "Oct-Dec", "fcst_oct_dec")):
        if a not in labels or b not in labels:
            continue
        row = {"comparison": f"{a} -> {b}", "window": window}
        for s in ("BASE", "NPI"):
            va = calc.dsum(r[col] for r in rs if r["submission_label"] == a and r["segment"] == s)
            vb = calc.dsum(r[col] for r in rs if r["submission_label"] == b and r["segment"] == s)
            row[s.lower()] = {"from": f(va), "to": f(vb), "revision": f(calc.forecast_revision(vb, va)), "revision_pct": calc.variance_pct(vb, va)}
        d = [r for r in dec if r["comparison_id"] == f"{a}_{b}" and (not flt.get("franchise") or r["franchise_code"] == flt["franchise"])
             and (not flt.get("bu") or r["bu_code"] == flt["bu"])]
        br = calc.dsum(r["value"] for r in d if r["component"] == "BASE_REVISION")
        nr = calc.dsum(r["value"] for r in d if r["component"] == "NPI_REVISION")
        row["decomposition"] = {"base_revision": f(br), "npi_revision": f(nr)}
        row["driver"] = "Base business" if abs(br) >= abs(nr) else "New product introductions"
        comps.append(row)
    by_bu = []
    for b in R.BUSINESS_UNITS:
        x = [r for r in rs if r["bu_code"] == b["bu_code"] and r["submission_label"] == "L0"]
        if x:
            by_bu.append({"bu_code": b["bu_code"], "label": b["business_unit"],
                          **{s.lower(): f(calc.dsum(r["fy_outlook"] for r in x if r["segment"] == s)) for s in ("BASE", "NPI", "ADJ")}})
    return {"filters": flt, "outlook": outlook, "comparisons": comps, "by_bu_l0": by_bu, **freshness(seg)}


# ── §8.6 adjustments ───────────────────────────────────────────────────────────────────────────────
def adjustments(adj_rows, records, label: str, quarter: str | None, flt: dict) -> dict:
    rs = [r for r in filt(adj_rows, flt) if r["submission_label"] == label and (not quarter or r["quarter"] == quarter)]
    wo, a, w = (calc.dsum(r[c] for r in rs) for c in ("plan_without_adj", "adjustments", "plan_with_adj"))
    by_ctx = []
    for (cc, bu) in sorted({(r["country_code"], r["bu_code"]) for r in rs}):
        x = [r for r in rs if (r["country_code"], r["bu_code"]) == (cc, bu)]
        by_ctx.append({"country_code": cc, "country": LABELS["country_code"][cc], "bu_code": bu, "business_unit": LABELS["bu_code"][bu],
                       "franchise": LABELS["franchise_code"][R.bu(bu)["franchise_code"]],
                       "plan_without_adj": f(calc.dsum(r["plan_without_adj"] for r in x)), "adjustments": f(calc.dsum(r["adjustments"] for r in x)),
                       "plan_with_adj": f(calc.dsum(r["plan_with_adj"] for r in x)), "records": sum(r["adjustment_records"] for r in x)})
    sub_id = rs[0]["submission_id"] if rs else None
    qmonths = {m for r in rs for m in (r["months"] or "").split(",") if m}
    recs = [{"adjustment_id": r["adjustment_id"], "month": r["month"], "market_code": r["market_code"], "country": LABELS["country_code"].get(r["country_code"]),
             "franchise": LABELS["franchise_code"].get(r["franchise_code"]), "business_unit": LABELS["bu_code"].get(r["bu_code"]),
             "sku": r["sku"], "amount": f(r["amount"]), "reason": r["reason"]}
            for r in filt(records, flt) if r["submission_id"] == sub_id and r["month"] in qmonths]
    quarters = sorted({r["quarter"] for r in adj_rows if r["submission_label"] == label})
    return {"submission_label": label, "submission_id": sub_id, "quarter": quarter, "quarters": quarters, "filters": flt,
            "plan_without_adj": f(wo), "adjustments": f(a), "plan_with_adj": f(w), "reconciles": calc.money(wo + a) == calc.money(w),
            "by_context": by_ctx, "records": sorted(recs, key=lambda r: (r["month"], r["adjustment_id"])),
            "records_without_sku": sum(1 for r in recs if not r["sku"]), **freshness(adj_rows)}


# ── §10 DQ ────────────────────────────────────────────────────────────────────────────────────────
def dq(dq_rows, runs) -> dict:
    runs = sorted(runs, key=lambda r: str(r["started_at"]), reverse=True)
    latest = runs[0] if runs else None
    last_good = next((r for r in runs if r["status"] == "SUCCEEDED"), None)
    checks = [c for c in dq_rows if latest and c["publish_run_id"] == latest["publish_run_id"]]
    history = []
    for r in runs[:10]:
        cs = [c for c in dq_rows if c["publish_run_id"] == r["publish_run_id"]]
        history.append({**{k: r[k] for k in ("publish_run_id", "submission_id", "reporting_period", "mode", "status", "message", "started_at", "finished_at",
                                              "checks_passed", "checks_warned", "checks_failed", "rows_written")},
                        "has_checks": bool(cs)})
    return {"latest_run": latest, "last_good_run": last_good, "checks": checks, "history": history,
            "summary": {"pass": sum(c["status"] == "PASS" for c in checks), "warn": sum(c["status"] == "WARN" for c in checks),
                        "fail": sum(c["status"] == "FAIL" for c in checks)}}
