"""Common business calculations (§9): ONE implementation used by the publish job (gold build), the app's API
aggregations (period views, hierarchy drill) and the synthetic fallback. Unit-tested with golden vectors
(``tests/golden/calc_vectors.json``).

Conventions (the "approved business definitions"):
* money is ``Decimal`` with 2 decimals (cents); sums ignore ``None`` (missing) but keep zero;
* ratios / percentages are ``float`` rounded to 6 decimals, and are ``None`` (shown "n/a") when the denominator is
  missing or zero, never ``inf`` or 0;
* additive measures (sales, budget, cost, units, backorder value) sum across months and hierarchy members; stock
  measures (inventory, E&O, provision) take the period-end value; ratio KPIs are recomputed from their summed
  components over the window, never averaged.
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Iterable, Mapping

from . import reference as R

CENT = Decimal("0.01")
ZERO = Decimal("0.00")


def money(x) -> Decimal | None:
    if x is None:
        return None
    return Decimal(str(x)).quantize(CENT, rounding=ROUND_HALF_UP)


def dsum(values: Iterable) -> Decimal:
    """Sum of money values; ``None`` (missing) is skipped, zero is kept."""
    total = ZERO
    for v in values:
        if v is not None:
            total += Decimal(str(v))
    return total.quantize(CENT, rounding=ROUND_HALF_UP)


def ratio(num, den) -> float | None:
    if num is None or den is None:
        return None
    den = Decimal(str(den))
    if den == 0:
        return None
    return round(float(Decimal(str(num)) / den), 6)


# ── §9 definitions ────────────────────────────────────────────────────────────────────────────────
def demand_plan_revenue(rows: Iterable[Mapping]) -> Decimal:
    """Sum of applicable forecast revenue."""
    return dsum(r.get("revenue") for r in rows)


def demand_plan_volume(rows: Iterable[Mapping]) -> int:
    """Sum of applicable forecast units."""
    return int(sum(int(r.get("units") or 0) for r in rows))


def average_selling_price(revenue, volume) -> Decimal | None:
    """Revenue divided by volume (``None`` when volume is zero or missing)."""
    if revenue is None or not volume:
        return None
    return (Decimal(str(revenue)) / Decimal(str(volume))).quantize(CENT, rounding=ROUND_HALF_UP)


def variance(value, reference) -> Decimal | None:
    """Actual or demand plan minus budget / projection."""
    if value is None or reference is None:
        return None
    return money(Decimal(str(value)) - Decimal(str(reference)))


def variance_pct(value, reference) -> float | None:
    """Variance divided by the reference (budget / projection)."""
    v = variance(value, reference)
    return ratio(v, reference)


def yoy_growth(current, prior) -> float | None:
    """(current - prior) / prior; ``None`` for a new product with no prior-year value."""
    return variance_pct(current, prior)


def ytd(values_by_month: Mapping[str, object], cutoff: str) -> Decimal:
    """Actual values from the beginning of the year to the latest available actual period (inclusive)."""
    return dsum(v for m, v in values_by_month.items() if m[:4] == cutoff[:4] and m <= cutoff)


def roy(values_by_month: Mapping[str, object], cutoff: str) -> Decimal:
    """Forecast values for the remaining periods of the year (after the cutoff)."""
    return dsum(v for m, v in values_by_month.items() if m[:4] == cutoff[:4] and m > cutoff)


def full_year_outlook(actuals_by_month: Mapping[str, object], forecast_by_month: Mapping[str, object], cutoff: str) -> Decimal:
    """YTD actuals plus ROY forecast."""
    return money(ytd(actuals_by_month, cutoff) + roy(forecast_by_month, cutoff))


def adjusted_plan(base, adjustments) -> Decimal:
    """Base demand plan plus applicable forecast adjustments."""
    return money(Decimal(str(base or 0)) + Decimal(str(adjustments or 0)))


def forecast_revision(latest, previous) -> Decimal | None:
    """Latest forecast minus previous forecast for comparable periods."""
    return variance(latest, previous)


def net_inventory(gross, provision) -> Decimal | None:
    """Gross inventory less applicable inventory provisions."""
    if gross is None:
        return None
    return money(Decimal(str(gross)) - Decimal(str(provision or 0)))


def backorder_pct_of_sales(backorder, sales) -> float | None:
    """Backorder value divided by the applicable sales value."""
    return ratio(backorder, sales)


def days_in_inventory(inventory, cost_in_window, days_in_window: int) -> float | None:
    """Inventory / (variable manufacturing cost per day over the trailing window)."""
    if inventory is None or cost_in_window is None or not days_in_window:
        return None
    per_day = Decimal(str(cost_in_window)) / Decimal(days_in_window)
    if per_day == 0:
        return None
    return round(float(Decimal(str(inventory)) / per_day), 1)


def forecast_accuracy(abs_error_units, actual_units) -> float | None:
    """1 - sum|forecast - actual| / sum actual (weighted MAPE complement, floored at 0)."""
    r = ratio(abs_error_units, actual_units)
    return None if r is None else round(max(0.0, 1 - r), 6)


def forecast_bias(forecast_units, actual_units) -> float | None:
    """(sum forecast - sum actual) / sum actual; positive = over-forecasting."""
    if forecast_units is None or actual_units is None:
        return None
    return ratio(Decimal(str(forecast_units)) - Decimal(str(actual_units)), actual_units)


# ── periods ──────────────────────────────────────────────────────────────────────────────────────
VIEWS = ("MTD", "QTD", "YTD", "FY")


def period_window(month: str, view: str) -> list[str]:
    """Months in the MTD / QTD / YTD / FY window ending at (or containing) ``month``."""
    y, m = month[:4], R.month_index(month)
    if view == "MTD":
        return [month]
    if view == "QTD":
        q0 = (m - 1) // 3 * 3 + 1
        return [f"{y}-{k:02d}" for k in range(q0, m + 1)]
    if view == "YTD":
        return [f"{y}-{k:02d}" for k in range(1, m + 1)]
    if view == "FY":
        return [f"{y}-{k:02d}" for k in range(1, 13)]
    raise ValueError(f"unknown view {view!r}")


def py_month(month: str) -> str:
    return f"{int(month[:4]) - 1}{month[4:]}"


def days_in(months: Iterable[str]) -> int:
    import calendar
    return sum(calendar.monthrange(int(m[:4]), int(m[5:7]))[1] for m in months)


def trailing_months(month: str, n: int) -> list[str]:
    out = [month]
    while len(out) < n:
        out.insert(0, R.prev_month(out[0]))
    return out


# ── forecast change decomposition (§8.4) ─────────────────────────────────────────────────────────
COMPONENTS = ("START", "ACTUALIZATION", "BASE_REVISION", "NPI_REVISION", "OTHER_ADJUSTMENTS", "END")
COMPONENT_LABEL = {"START": "Starting demand plan", "ACTUALIZATION": "Actualization impact",
                   "BASE_REVISION": "Base business revision", "NPI_REVISION": "NPI revision",
                   "OTHER_ADJUSTMENTS": "Other planning adjustments", "END": "Ending demand plan"}


def outlook_of(sub: Mapping, actuals: Mapping[tuple, Decimal], forecasts: Mapping[tuple, Decimal],
               adjustments: Mapping[tuple, Decimal]) -> Decimal:
    """Full-year outlook of a submission: actuals through its cutoff + its forecast and adjustments after it.

    ``actuals``: (item, month) -> value; ``forecasts``: (submission, item, month) -> value;
    ``adjustments``: (submission, context, month) -> value.
    """
    cutoff, sid = sub["cutoff_month"], sub["submission_id"]
    a = dsum(v for (_i, m), v in actuals.items() if m[:4] == cutoff[:4] and m <= cutoff)
    f = dsum(v for (s, _i, m), v in forecasts.items() if s == sid and m > cutoff and m[:4] == cutoff[:4])
    j = dsum(v for (s, _c, m), v in adjustments.items() if s == sid and m > cutoff and m[:4] == cutoff[:4])
    return money(a + f + j)


def decompose(prev: Mapping, new: Mapping, actuals: Mapping[tuple, Decimal], forecasts: Mapping[tuple, Decimal],
              adjustments: Mapping[tuple, Decimal], segment_of: Mapping[str, str]) -> dict:
    """Forecast movement from submission ``prev`` to ``new`` split into the four §8.4 drivers.

    * actualization = actual - previous plan (incl. adjustments) for months newly completed between the cutoffs;
    * base / NPI revision = new - previous forecast for months still forecast in ``new``, by item segment;
    * other planning adjustments = change in business-driven adjustments (no product) for those months.
    START and END are the two full-year outlooks computed independently; ``residual`` = END - START - movements
    and must be exactly 0.00 (the Forecast Movement Reconciliation check).
    """
    pc, nc = prev["cutoff_month"], new["cutoff_month"]
    ps, ns = prev["submission_id"], new["submission_id"]
    year = nc[:4]
    newly = {m for (_i, m) in actuals if pc < m <= nc}
    act = dsum(v for (_i, m), v in actuals.items() if m in newly) \
        - dsum(v for (s, _i, m), v in forecasts.items() if s == ps and m in newly) \
        - dsum(v for (s, _c, m), v in adjustments.items() if s == ps and m in newly)
    items = {i for (s, i, _m) in forecasts if s in (ps, ns)}
    still_forecast = {m for (s, _i, m) in forecasts if s in (ps, ns) and m > nc and m[:4] == year}
    rev = {"BASE": ZERO, "NPI": ZERO}
    for i in items:
        seg = segment_of.get(i, "BASE")
        for m in still_forecast:
            rev[seg] += Decimal(str(forecasts.get((ns, i, m), 0))) - Decimal(str(forecasts.get((ps, i, m), 0)))
    other = dsum(v for (s, _c, m), v in adjustments.items() if s == ns and m > nc) \
        - dsum(v for (s, _c, m), v in adjustments.items() if s == ps and m > nc)
    start = outlook_of(prev, actuals, forecasts, adjustments)
    end = outlook_of(new, actuals, forecasts, adjustments)
    comps = {"START": start, "ACTUALIZATION": money(act), "BASE_REVISION": money(rev["BASE"]),
             "NPI_REVISION": money(rev["NPI"]), "OTHER_ADJUSTMENTS": money(other), "END": end}
    movement = comps["ACTUALIZATION"] + comps["BASE_REVISION"] + comps["NPI_REVISION"] + comps["OTHER_ADJUSTMENTS"]
    comps["NET_MOVEMENT"] = money(end - start)
    comps["RESIDUAL"] = money(end - start - movement)
    return comps


def reconciles(comps: Mapping[str, Decimal]) -> bool:
    """Forecast change reconciliation: start + identified movements == end (to the cent)."""
    moves = sum(Decimal(str(comps[k])) for k in ("ACTUALIZATION", "BASE_REVISION", "NPI_REVISION", "OTHER_ADJUSTMENTS"))
    return money(Decimal(str(comps["START"])) + moves) == money(comps["END"])


# ── governed KPI and measure definitions (published to silver_ref_kpi_definition) ────────────────
KPI_DEFINITIONS = [
    ("SALES", "Sales", "Financial", "Validated net sales from the finance pack", "SUM(net_sales_usd)", "additive",
     "country x BU x month", "Actual, Budget, Projection, PY", None),
    ("GROSS_INVENTORY", "Gross Inventory", "Inventory", "Total inventory value (FG + WIP + raw) at period end",
     "SUM(fg + wip + raw) at period end", "stock (period-end)", "SKU / plant -> BU x month", "Year start", None),
    ("NET_INVENTORY", "Net Inventory", "Inventory", "Gross inventory less applicable E&O provisions",
     "gross_inventory - provision", "stock (period-end)", "SKU -> BU x month", "Year start", None),
    ("GROSS_DII", "Gross Days in Inventory", "Inventory", "Gross inventory / trailing-3-month VMC per day",
     "gross_inventory / (VMC_T3M / days_T3M)", "ratio of components", "BU x month", "Year start", None),
    ("NET_DII", "Net Days in Inventory", "Inventory", "Net inventory / trailing-3-month VMC per day",
     "net_inventory / (VMC_T3M / days_T3M)", "ratio of components", "BU x month", "Year start", None),
    ("EO_INVENTORY", "Excess & Obsolete Inventory", "Inventory", "Excess + obsolete exposure at period end, with provision",
     "excess + obsolete", "stock (period-end)", "SKU -> BU x month", "Year start", None),
    ("BACKORDER", "Backorder", "Service", "Open customer backorder value at period end", "SUM(open_value_usd)",
     "stock (period-end)", "country x SKU x month", "Prior month", None),
    ("BACKORDER_PCT", "Backorder % of Sales", "Service", "Backorder value / sales of the period",
     "backorder / sales", "ratio of components", "country x BU x month", "Prior month", None),
    ("VMC", "Variable Manufacturing Cost (VMC)", "Financial", "Variable manufacturing cost from the finance pack",
     "SUM(vmc_usd)", "additive", "country x BU x month", "Actual, Budget, PY", None),
    ("CTS", "Cost to Serve (CTS)", "Financial", "Cost to serve from the finance pack", "SUM(cts_usd)", "additive",
     "country x BU x month", "Actual, Budget, PY", None),
    ("FORECAST_ACCURACY", "Demand Forecast Accuracy", "Planning", "1 - sum|F - A| / sum A, lag-1, units",
     "1 - abs_error_units / actual_units", "ratio of components", "BU x month", "Target",
     R.KPI_TARGETS["forecast_accuracy"]),
    ("FORECAST_BIAS", "Forecast Bias", "Planning", "(sum F - sum A) / sum A, lag-1; + = over-forecast",
     "(forecast_units - actual_units) / actual_units", "ratio of components", "BU x month", "Target band",
     R.KPI_TARGETS["forecast_bias_abs"]),
    ("NRP_ACCURACY", "NRP Accuracy", "Planning", "Net requirements plan accuracy reported by the planning tool",
     "actual-unit weighted average of nrp_accuracy_pct", "weighted average", "BU x month", "Target",
     R.KPI_TARGETS["nrp_accuracy"]),
    ("DEMAND_PLAN_REVENUE", "Demand Plan Revenue", "Planning", "Sum of applicable forecast revenue", "SUM(revenue)",
     "additive", "item x month x submission", "Budget, Projection, PY", None),
    ("DEMAND_PLAN_VOLUME", "Demand Plan Volume", "Planning", "Sum of applicable forecast units", "SUM(units)",
     "additive", "item x month x submission", "PY", None),
    ("ASP", "Average Selling Price", "Planning", "Revenue divided by volume", "revenue / units",
     "ratio of components", "any", "PY", None),
    ("BUDGET_VARIANCE", "Budget Variance", "Variance", "Actual or demand plan minus budget", "value - budget",
     "additive", "any", "-", None),
    ("BUDGET_VARIANCE_PCT", "Budget Variance %", "Variance", "Budget variance divided by budget",
     "(value - budget) / budget", "ratio of components", "any", "-", None),
    ("PROJECTION_VARIANCE", "Projection Variance", "Variance", "Actual or demand plan minus projection",
     "value - projection", "additive", "any", "-", None),
    ("YOY_GROWTH", "Year-over-Year Growth", "Variance", "(current - prior year) / prior year",
     "(cy - py) / py", "ratio of components", "any", "-", None),
    ("YTD_ACTUALS", "YTD Actuals", "Outlook", "Actuals from January to the latest actual period",
     "SUM(actual) month <= cutoff", "additive", "any", "-", None),
    ("ROY_FORECAST", "ROY Forecast", "Outlook", "Forecast for the remaining periods of the year",
     "SUM(forecast) month > cutoff", "additive", "any", "-", None),
    ("FY_OUTLOOK", "Full-Year Outlook", "Outlook", "YTD actuals plus ROY forecast", "YTD + ROY", "additive",
     "any", "Budget, Projection, LRFP", None),
    ("ADJUSTED_DEMAND_PLAN", "Adjusted Demand Plan", "Outlook", "Base demand plan plus applicable adjustments",
     "base + adjustments", "additive", "market x franchise x BU", "-", None),
    ("FORECAST_REVISION", "Forecast Revision", "Outlook", "Latest minus previous forecast for comparable periods",
     "F(L0) - F(L1) for the same months", "additive", "any", "-", None),
    ("FORECAST_CHANGE_RECON", "Forecast Change Reconciliation", "Outlook",
     "Starting plan + identified movements = ending plan", "start + sum(movements) = end", "identity", "any", "-", None),
]
KPI_COLUMNS = ("kpi_code", "kpi_name", "category", "definition", "formula", "aggregation_rule", "grain",
               "comparisons", "target")


def kpi_definition_rows() -> list[dict]:
    return [dict(zip(KPI_COLUMNS, k)) for k in KPI_DEFINITIONS]
