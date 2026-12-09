"""§9 common calculations against golden vectors (one implementation shared by the job, the API and the fallback)."""
import json
import pathlib
from decimal import Decimal

from uc13 import calc

G = json.loads((pathlib.Path(__file__).parent / "golden" / "calc_vectors.json").read_text())
D = lambda x: None if x is None else Decimal(x)  # noqa: E731


def test_variance_and_pct():
    for a, b, exp in G["variance"]:
        assert calc.variance(a, b) == D(exp)
    for a, b, exp in G["variance_pct"]:
        assert calc.variance_pct(a, b) == exp


def test_asp_yoy_accuracy_bias_inventory():
    for r, v, exp in G["asp"]:
        assert calc.average_selling_price(Decimal(r), v) == D(exp)
    for c, p, exp in G["yoy"]:
        assert calc.yoy_growth(Decimal(c), Decimal(p)) == exp
    for e, a, exp in G["forecast_accuracy"]:
        assert calc.forecast_accuracy(e, a) == exp
    for f, a, exp in G["forecast_bias"]:
        assert calc.forecast_bias(f, a) == exp
    for g, p, exp in G["net_inventory"]:
        assert calc.net_inventory(Decimal(g), D(p)) == Decimal(exp)
    for b, s, exp in G["backorder_pct"]:
        assert calc.backorder_pct_of_sales(Decimal(b), Decimal(s)) == exp
    for inv, cost, days, exp in G["dii"]:
        assert calc.days_in_inventory(D(inv), D(cost), days) == exp


def test_periods_and_outlook():
    for m, view, exp in G["period_window"]:
        assert calc.period_window(m, view) == exp
    assert len(calc.period_window("2026-09", "FY")) == 12
    acts = {"2026-01": "10.00", "2026-02": "20.00", "2026-03": None}
    fc = {"2026-02": "99.00", "2026-03": "30.00", "2026-04": "40.00"}
    assert calc.ytd(acts, "2026-02") == Decimal("30.00")
    assert calc.roy(fc, "2026-02") == Decimal("70.00")
    assert calc.full_year_outlook(acts, fc, "2026-02") == Decimal("100.00")
    assert calc.adjusted_plan(Decimal("109.74"), Decimal("6.89")) == Decimal("116.63")
    assert calc.dsum([None, Decimal("1.005"), 0]) == Decimal("1.01")


def test_decomposition_golden_vector_reconciles():
    v = G["decomposition"]
    acts = {(i, m): Decimal(x) for i, m, x in v["actuals"]}
    fcs = {(s, i, m): Decimal(x) for s, i, m, x in v["forecasts"]}
    adj = {(s, c, m): Decimal(x) for s, c, m, x in v["adjustments"]}
    comps = calc.decompose(v["prev"], v["new"], acts, fcs, adj, v["segments"])
    for k, exp in v["expected"].items():
        assert comps[k] == Decimal(exp), k
    assert calc.reconciles(comps)


def test_reconciles_detects_a_break():
    assert not calc.reconciles({"START": Decimal("10"), "ACTUALIZATION": Decimal("1"), "BASE_REVISION": Decimal("0"),
                                "NPI_REVISION": Decimal("0"), "OTHER_ADJUSTMENTS": Decimal("0"), "END": Decimal("11.01")})


def test_kpi_definitions_cover_section7_and_section9():
    codes = {k["kpi_code"] for k in calc.kpi_definition_rows()}
    for c in ("SALES", "GROSS_INVENTORY", "NET_INVENTORY", "GROSS_DII", "NET_DII", "EO_INVENTORY", "BACKORDER", "BACKORDER_PCT", "VMC", "CTS",
              "FORECAST_ACCURACY", "FORECAST_BIAS", "NRP_ACCURACY", "DEMAND_PLAN_REVENUE", "ASP", "BUDGET_VARIANCE_PCT", "FY_OUTLOOK",
              "ADJUSTED_DEMAND_PLAN", "FORECAST_REVISION", "FORECAST_CHANGE_RECON"):
        assert c in codes
