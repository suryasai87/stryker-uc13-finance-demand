"""Bronze -> silver -> gold with the §10 checks: reconciliation to the cent, last-good protection, row caps."""
import copy
import pathlib
from decimal import Decimal

import pytest

from uc13 import gold, mapping, pipeline, schema_spec, seed, synthetic, workbook
from uc13 import reference as R

S = pathlib.Path(__file__).resolve().parents[1] / "app" / "samples"


def build(period="2026-08", sample="FY26_P08_Finance_Pack_v2.xlsx", entries=None, bronze_edit=None, silver_edit=None):
    entries = entries or mapping.seed_entries()
    ix = mapping.MappingIndex(entries)
    bronze = copy.deepcopy(seed.bronze_tables())
    if bronze_edit:
        bronze_edit(bronze)
    silver, findings, resolved = pipeline.standardize(bronze, ix)
    fin = seed.finance_history()
    hist_pack = None
    for per, f in (("2026-08", "FY26_P08_Finance_Pack_v2.xlsx"), ("2026-09", sample)):
        if per > period:
            break
        res = workbook.process((S / f).read_bytes(), f, per, ix, [])
        hist_pack = workbook.extract_records(res.cleansed, ix, per)
        fin = pipeline.apply_finance_pack(fin, hist_pack, per, f"FIN-{per}")
    s = {**silver, **fin}
    if silver_edit:
        silver_edit(s)
    return gold.build(s, {"period": period, "publish_run_id": "t", "published_at": "2026-12-09T10:00:00", "pack": hist_pack,
                          "mapping_findings": findings, "mapping_resolved": resolved, "submission_id": f"FIN-{period}"})


@pytest.fixture(scope="module")
def baseline():
    return build()


def test_all_checks_pass_on_baseline(baseline):
    g, checks = baseline
    assert len(checks) == 15
    assert all(c["status"] == "PASS" for c in checks), [c for c in checks if c["status"] != "PASS"]


def test_decomposition_matches_the_requirement_example_to_the_cent(baseline):
    g, _ = baseline
    tot = {}
    for r in g["gold_forecast_decomposition"]:
        if r["comparison_id"] == "L1_L0":
            tot[r["component"]] = tot.get(r["component"], Decimal(0)) + r["value"]
    assert tot["START"] == Decimal(R.TARGETS["start_outlook_l1"])
    assert tot["ACTUALIZATION"] == Decimal(R.TARGETS["actualization_l1_l0"])
    assert tot["BASE_REVISION"] == Decimal(R.TARGETS["base_revision_l1_l0"])
    assert tot["NPI_REVISION"] == Decimal(R.TARGETS["npi_revision_l1_l0"])
    assert tot["OTHER_ADJUSTMENTS"] == Decimal("0.00")
    assert tot["START"] + tot["ACTUALIZATION"] + tot["BASE_REVISION"] + tot["NPI_REVISION"] + tot["OTHER_ADJUSTMENTS"] == tot["END"]
    rounded = [round(float(tot[k]) / 1e6, 1) for k in ("START", "ACTUALIZATION", "BASE_REVISION", "NPI_REVISION", "OTHER_ADJUSTMENTS", "END")]
    assert rounded == [1647.6, -4.7, -9.0, 0.2, 0.0, 1634.1]


def test_adjustment_example_q4_medsurg(baseline):
    g, _ = baseline
    rows = [r for r in g["gold_adjustment_analysis"] if r["submission_label"] == "L0" and r["quarter"] == "Q4" and r["franchise_code"] == "MSNT"]
    wo, a, w = (sum(r[k] for r in rows) for k in ("plan_without_adj", "adjustments", "plan_with_adj"))
    assert (round(float(wo) / 1e6, 2), round(float(a) / 1e6, 2), round(float(w) / 1e6, 2)) == (109.74, 6.89, 116.63)
    assert wo + a == w


def test_every_table_respects_the_100_row_cap(baseline):
    g, checks = baseline
    state = synthetic.uc_state()
    for t in schema_spec.TABLES:
        n = len(state.get(t["name"], []))
        assert n <= 100, (t["name"], n)
    assert len(checks) * 6 <= 100                       # gold_dq_results keeps six runs
    assert len(pipeline.bronze_finance_rows(*_pack_args())) * 2 <= 100   # two periods of landed pack rows


def _pack_args():
    ix = mapping.MappingIndex(mapping.seed_entries())
    res = workbook.process((S / "FY26_P08_Finance_Pack_v2.xlsx").read_bytes(), "x.xlsx", "2026-08", ix, [])
    return (workbook.extract_records(res.cleansed, ix, "2026-08"), "S", 2, "2026-08", "2026-12-09T10:00:00")


def test_published_september_changes_finance_outputs():
    g8, _ = build("2026-08")
    alias = {"mapping_type": "HEADER", "source_value": "Net Revenue USD", "canonical_value": "Net Sales USD", "canonical_code": "net_sales_usd",
             "parent_code": None, "attributes": {}, "is_canonical": False, "status": "APPROVED"}
    g9, c9 = build("2026-09", "FY26_P09_Finance_Pack_v2_corrected.xlsx", mapping.seed_entries() + [alias])
    assert all(c["status"] == "PASS" for c in c9)
    sep8 = [r for r in g8["gold_business_performance_monthly"] if r["month"] == "2026-09"]
    sep9 = [r for r in g9["gold_business_performance_monthly"] if r["month"] == "2026-09"]
    assert all(r["fin_net_sales_actual"] is None for r in sep8) and all(r["fin_net_sales_actual"] is not None for r in sep9)
    assert sum(r["projection_fy"] for r in g8["gold_annual_outlook"]) != sum(r["projection_fy"] for r in g9["gold_annual_outlook"])


def test_unmapped_source_value_fails_mapping_completeness():
    def edit(b):
        b["bronze_backorders"][0]["ship_to_country"] = "IE"
    _g, checks = build(bronze_edit=edit)
    failed = {c["check_code"] for c in gold.critical_failures(checks)}
    assert "MAPPING_COMPLETENESS" in failed


def test_missing_forecast_submission_blocks_publication():
    def edit(s):
        s["silver_demand_plan"] = [r for r in s["silver_demand_plan"] if r["submission_id"] != "DP-2026-08"]
        s["silver_forecast_adjustments"] = [r for r in s["silver_forecast_adjustments"] if r["submission_id"] != "DP-2026-08"]
    _g, checks = build(silver_edit=edit)
    assert "FORECAST_SUBMISSION_COMPLETENESS" in {c["check_code"] for c in gold.critical_failures(checks)}


def test_duplicate_records_are_caught():
    def edit(s):
        s["silver_fin_actuals_fy2026"].append(dict(s["silver_fin_actuals_fy2026"][0]))
    _g, checks = build(silver_edit=edit)
    assert "DUPLICATE_VALIDATION" in {c["check_code"] for c in gold.critical_failures(checks)}


def test_merge_is_idempotent():
    fin = seed.finance_history()
    _, pack, *_ = (None, *_pack_args())
    once = pipeline.apply_finance_pack(fin, pack, "2026-08", "S")
    twice = pipeline.apply_finance_pack(once, pack, "2026-08", "S")
    assert once == twice


def test_outputs_match_the_uc_spec_columns(baseline):
    g, _ = baseline
    for name, rows in g.items():
        spec = [c[0] for c in schema_spec.BY_NAME[name]["columns"]]
        assert set(rows[0]) == set(spec), name


def test_job_pack_roundtrip_from_bronze():
    import importlib.util
    spec = importlib.util.spec_from_file_location("pj", pathlib.Path(__file__).resolve().parents[1] / "jobs" / "publish_job.py")
    pj = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pj)
    pack = _pack_args()[0]
    rows = pipeline.bronze_finance_rows(pack, "S", 2, "2026-08", "2026-12-09T10:00:00")
    back = pj._pack_from_bronze(rows)
    assert sum(r["net_sales"] for r in back["actuals"]) == sum(r["net_sales"] for r in pack["actuals"])
    assert len(back["projection"]) == len(pack["projection"])
