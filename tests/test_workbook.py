"""§5.2 cleansing, §5.3 validations, §5.4 mapping recognition and the §5.5 issue list."""
import io
import pathlib

from openpyxl import Workbook, load_workbook

from uc13 import mapping as M
from uc13 import workbook as W

S = pathlib.Path(__file__).resolve().parents[1] / "app" / "samples"
IX = M.MappingIndex(M.seed_entries())


def run(name, period="2026-09", ix=IX, history=None):
    return W.process((S / name).read_bytes(), name, period, ix, history or [])


def with_alias(src, key):
    disp, measure, dtype = M.HEADERS[key]
    return M.MappingIndex(M.seed_entries() + [{"mapping_type": "HEADER", "source_value": src, "canonical_value": disp, "canonical_code": key,
                                               "parent_code": None, "attributes": {}, "is_canonical": False, "status": "APPROVED"}])


def test_bad_pack_reports_the_section_5_5_illustrative_issues():
    r = run("FY26_P09_Finance_Pack_v1.xlsx")
    assert not r.passed
    rows = {(i["worksheet"], i["issue_type"], i["expected"], i["received"]) for i in r.issues}
    assert ("Actuals", "Unrecognized column header", "Net Sales USD", "Net Revenue USD") in rows
    assert ("Budget", "Invalid financial value", "Numeric value", "#REF!") in rows
    assert ("Projection", "Missing mandatory column", "Reporting Month", "Column not found") in rows
    fr = next(i for i in r.issues if i["worksheet"] == "Finance Summary" and i["issue_type"] == "Unmapped value")
    assert fr["received"] == "Ortho & Spine" and fr["expected"].startswith("Approved franchise name") and fr["blocking"]
    for i in r.issues:  # every finding carries the §5.5 feedback fields
        assert i["recommended_action"] and i["severity"] in W.SEVERITY_ORDER and i["description"]
    props = {(p["mapping_type"], p["source_value"], p["suggested_value"]) for p in r.proposals}
    assert ("HEADER", "Net Revenue USD", "Net Sales USD") in props
    assert ("FRANCHISE", "Ortho & Spine", "Orthopaedics") in props
    statuses = {c["check_code"]: c["status"] for c in r.checks}
    assert statuses["FORMULA_ERRORS"] == "FAIL" and statuses["COLUMN_HEADERS"] == "FAIL" and statuses["MAPPING_VALIDATION"] == "FAIL"
    assert statuses["WORKSHEET_NAMING"] == "WARN" and statuses["FILE_FORMAT"] == "PASS"
    assert len(r.checks) == len(W.CHECKS) == 14


def test_cleansing_is_values_only_and_preserves_names_and_totals():
    r = run("FY26_P09_Finance_Pack_v1.xlsx")
    wb = load_workbook(io.BytesIO(r.cleansed))
    assert wb.sheetnames == ["Cover", "Actuals", "Budget", "Projection", "Finance Summary", "Sheet1"]
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                assert not (isinstance(c.value, str) and c.value.startswith("=")), (ws.title, c.coordinate)
    assert all(s["values_preserved"] for s in r.cleansing["sheets"])
    act = next(s for s in r.cleansing["sheets"] if s["worksheet"] == "Actuals")
    assert act["formula_cells"] == 12 and act["blank_rows_removed"] == 1
    assert "remove original worksheet" in r.cleansing["office_script_steps"]


def test_corrected_pack_passes_once_the_alias_is_approved():
    assert not run("FY26_P09_Finance_Pack_v2_corrected.xlsx").passed
    r = run("FY26_P09_Finance_Pack_v2_corrected.xlsx", ix=with_alias("Net Revenue USD", "net_sales_usd"))
    assert r.passed, [i for i in r.issues if i["blocking"]]
    assert any(i["issue_type"] == "Recognised alias" and i["severity"] == "INFO" for i in r.issues)
    recs = W.extract_records(r.cleansed, with_alias("Net Revenue USD", "net_sales_usd"), "2026-09")
    assert len(recs["actuals"]) == 6 and len(recs["projection"]) == 18 and all(x["month"] == "2026-09" for x in recs["actuals"])


def test_baseline_pack_passes_and_pending_alias_blocks_history_v1():
    assert run("FY26_P08_Finance_Pack_v2.xlsx", "2026-08").passed
    r = run("FY26_P08_Finance_Pack_v1.xlsx", "2026-08")
    assert [i["issue_type"] for i in r.issues if i["blocking"]] == ["Mapping awaiting approval"]


def test_reporting_period_mismatch_and_duplicate_submission():
    r = run("FY26_P08_Finance_Pack_v2.xlsx", "2026-09")
    assert any(i["check_code"] == "REPORTING_PERIOD" and i["blocking"] for i in r.issues)
    content = (S / "FY26_P08_Finance_Pack_v2.xlsx").read_bytes()
    hist = [{"checksum": W.sha256(content), "submission_id": "FIN-2026-08-V2", "version": 2, "status": "PUBLISHED"}]
    d = W.process(content, "again.xlsx", "2026-08", IX, hist)
    assert any(i["issue_type"] == "Duplicate submission" and i["severity"] == "CRITICAL" for i in d.issues)


def test_unsupported_format_is_reported_not_raised():
    r = W.process(b"a,b\n1,2\n", "pack.csv", "2026-09", IX, [])
    assert not r.passed and r.issues[0]["issue_type"] == "Unsupported file format"
    r2 = W.process(b"not a zip", "pack.xlsx", "2026-09", IX, [])
    assert r2.issues[0]["issue_type"] == "Unsupported file format"


def _wb(build) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    build(wb)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_missing_cached_value_renamed_sheet_duplicates_and_empty_sheet():
    heads = ["Reporting Month", "Region", "Country", "Franchise", "Business Unit", "Net Sales USD", "VMC USD", "CTS USD"]

    def build(wb):
        a = wb.create_sheet("Actuals")
        a.append(heads)
        a.append(["2026-09", "Americas", "USA", "Orthopaedics", "Joint Repl.", "=1+1", 1.0, 1.0])     # formula, no cached value
        a.append(["2026-09", "Americas", "USA", "Orthopaedics", "Joint Repl.", 5.0, 1.0, 1.0])        # duplicate key
        b = wb.create_sheet("AOP")                                                                   # renamed Budget (approved alias)
        b.append(heads)
        b.append(["2026-09", "Americas", "United States", "Orthopaedics", "Joint Replacement", 9.0, 1.0, "abc"])
        p = wb.create_sheet("Projection")
        p.append(heads)
        p.append(["2026-10", "Americas", "United States", "Orthopaedics", "Joint Replacement", 9.0, 1.0, 1.0])
        wb.create_sheet("Finance Summary")                                                           # empty mandatory sheet
    r = W.process(_wb(build), "x.xlsx", "2026-09", IX, [])
    types = {(i["worksheet"], i["issue_type"]) for i in r.issues}
    assert ("Actuals", "Calculated value unavailable") in types
    assert ("Actuals", "Duplicate record") in types
    assert ("AOP", "Renamed worksheet") in types
    assert ("AOP", "Invalid data type") in types
    assert ("Finance Summary", "Empty worksheet") in types
    assert ("Actuals", "Recognised alias") in types           # USA / Joint Repl. via historical aliases


def test_template_requirements_listing():
    t = W.template_requirements()
    assert {x["worksheet"] for x in t} == {"Actuals", "Budget", "Projection", "Finance Summary", "Cover"}
