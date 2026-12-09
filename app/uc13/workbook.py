"""Finance workbook processing: values-only cleansing (§5.2), file structure / format validation (§5.3), mapping
validation against the central repository (§5.4) and the issue list behind the exception report (§5.5).

The cleansing step automates the Office Script Finance used to run by hand: identify every worksheet, build a
replacement sheet holding the evaluated (cached) values only, drop the original, rename the replacement to the
original name. Formulas become their evaluated values; error values (#REF!, #VALUE!, #DIV/0! ...) and formulas
without a cached result are flagged, never silently converted; sheet names and order are preserved; approved blank
rules are applied; and a per-sheet numeric checksum proves financial values were not modified.

Pure Python (openpyxl), used by the app on upload and by the publish job (``extract_records``) on the same file.
"""
from __future__ import annotations

import hashlib
import io
import re
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from openpyxl import Workbook, load_workbook
from openpyxl.utils import get_column_letter

from . import reference as R
from .mapping import HEADERS, MappingIndex

ACCEPTED_EXTENSIONS = (".xlsx", ".xlsm")
EXCEL_ERRORS = ("#REF!", "#VALUE!", "#DIV/0!", "#N/A", "#NAME?", "#NUM!", "#NULL!", "#SPILL!", "#CALC!")
BLOCKING = ("CRITICAL", "HIGH")
SEVERITY_ORDER = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3, "INFO": 4}
CATEGORY = "Monthly finance pack (Actuals / Budget / Projection)"
SCOPE = "Americas + EMEA | Orthopaedics + MedSurg & Neurotechnology"

DIMENSIONS = {"region": "REGION", "country": "COUNTRY", "franchise": "FRANCHISE", "business_unit": "BUSINESS_UNIT"}
FIN_REQUIRED = ["reporting_month", "region", "country", "franchise", "business_unit", "net_sales_usd", "vmc_usd", "cts_usd"]
TEMPLATE = {
    "Actuals": {"scenario": "ACTUAL", "mandatory": True, "data": True, "required": FIN_REQUIRED,
                "optional": ["gross_sales_usd", "sales_deductions_usd", "gross_margin_usd"],
                "keys": ["reporting_month", "country", "business_unit"], "period_rule": "equals"},
    "Budget": {"scenario": "BUDGET", "mandatory": True, "data": True, "required": FIN_REQUIRED,
               "optional": ["fy_budget_usd", "phasing_pct"],
               "keys": ["reporting_month", "country", "business_unit"], "period_rule": "equals"},
    "Projection": {"scenario": "PROJECTION", "mandatory": True, "data": True, "required": FIN_REQUIRED, "optional": [],
                   "keys": ["reporting_month", "country", "business_unit"], "period_rule": "after"},
    "Finance Summary": {"scenario": "SUMMARY", "mandatory": True, "data": True,
                        "required": ["franchise", "summary_actual", "summary_budget"],
                        "optional": ["summary_variance", "summary_variance_pct", "summary_roy_projection"],
                        "keys": ["franchise"], "period_rule": None},
    "Cover": {"scenario": "COVER", "mandatory": False, "data": False},
}
MEASURE_COLUMNS = {k for k, (_d, m, t) in HEADERS.items() if t == "number" and m}
DERIVED_COLUMNS = {"phasing_pct", "gross_margin_usd", "summary_variance", "summary_variance_pct"}

CHECKS = [  # (code, §5.3 validation, business requirement)
    ("FILE_FORMAT", "File Format", "The submitted file is in an accepted format (.xlsx / .xlsm, readable workbook)."),
    ("WORKSHEET_AVAILABILITY", "Worksheet Availability", "All mandatory worksheets are present."),
    ("WORKSHEET_NAMING", "Worksheet Naming", "Missing, renamed or unexpected worksheets are identified."),
    ("COLUMN_HEADERS", "Column Headers", "Mandatory and expected column headers are valid."),
    ("DUPLICATE_COLUMNS", "Duplicate Columns", "No duplicate or ambiguous column names."),
    ("DATA_TYPES", "Data Types", "Financial values, dates and text fields are valid."),
    ("FORMULA_ERRORS", "Formula Errors", "No #REF!, #VALUE!, #DIV/0! or other formula errors."),
    ("MANDATORY_FIELDS", "Mandatory Fields", "Required fields have values."),
    ("REPORTING_PERIOD", "Reporting Period", "Data corresponds to the submitted period."),
    ("DUPLICATE_RECORDS", "Duplicate Records", "No unintended duplicate financial records."),
    ("EMPTY_WORKSHEETS", "Empty Worksheets", "Worksheets contain usable financial data."),
    ("DUPLICATE_SUBMISSIONS", "Duplicate Submissions", "The file was not submitted or processed before."),
    ("MAPPING_VALIDATION", "Business Mapping (§5.4)", "Headers, measures and hierarchy values map to approved mappings."),
    ("SUMMARY_TIE_OUT", "Finance Summary tie-out", "Finance Summary totals reconcile to the detail worksheets."),
]
CHECK_NAMES = {c: n for c, n, _ in CHECKS}


@dataclass
class Issue:
    check_code: str
    worksheet: str | None
    column_name: str | None
    issue_type: str
    description: str
    expected: str
    received: str
    severity: str
    recommended_action: str
    cell_refs: list[str] = field(default_factory=list)
    mapping_type: str | None = None

    def as_dict(self) -> dict:
        d = self.__dict__.copy()
        d["cell_refs"] = ", ".join(self.cell_refs[:12]) + (f" (+{len(self.cell_refs) - 12} more)" if len(self.cell_refs) > 12 else "")
        d["blocking"] = self.severity in BLOCKING
        return d


@dataclass
class Sheet:
    name: str
    headers: list[str]                 # header text as received (cleansed)
    rows: list[list]                   # data rows (values only), blank rows removed
    row_numbers: list[int]             # original Excel row numbers of the data rows
    header_row: int


@dataclass
class Result:
    filename: str
    period: str
    checksum: str
    cleansed: bytes | None
    cleansing: dict
    checks: list[dict]
    issues: list[dict]
    proposals: list[dict]
    records: dict
    sheets: list[str]

    @property
    def blocking(self) -> int:
        return sum(1 for i in self.issues if i["severity"] in BLOCKING)

    @property
    def passed(self) -> bool:
        return self.blocking == 0 and self.cleansed is not None


def sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _blank(v) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


def _is_error(v) -> bool:
    return isinstance(v, str) and v.strip().upper() in EXCEL_ERRORS


def parse_month(v) -> str | None:
    if isinstance(v, (datetime, date)):
        return f"{v.year}-{v.month:02d}"
    if v is None:
        return None
    s = str(v).strip()
    m = re.fullmatch(r"(\d{4})[-/.](\d{1,2})(?:[-/.]\d{1,2})?", s)
    if m and 1 <= int(m.group(2)) <= 12:
        return f"{m.group(1)}-{int(m.group(2)):02d}"
    m = re.fullmatch(r"(\d{1,2})[-/.](\d{4})", s)
    if m and 1 <= int(m.group(1)) <= 12:
        return f"{m.group(2)}-{int(m.group(1)):02d}"
    m = re.fullmatch(r"([A-Za-z]{3})[A-Za-z]*[- ']?(\d{2}|\d{4})", s)
    if m:
        try:
            mon = datetime.strptime(m.group(1).title(), "%b").month
        except ValueError:
            return None
        y = int(m.group(2))
        return f"{y + 2000 if y < 100 else y}-{mon:02d}"
    m = re.fullmatch(r"FY(\d{2})\s*P(\d{2})", s.upper())
    if m:
        return f"20{m.group(1)}-{int(m.group(2)):02d}"
    return None


def to_money(v) -> Decimal | None:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return Decimal(repr(v)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if isinstance(v, str):
        s = v.strip().replace(",", "").replace("$", "")
        try:
            return Decimal(s).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        except InvalidOperation:
            return None
    return None


def _num_total(values) -> Decimal:
    t = Decimal(0)
    for v in values:
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            t += Decimal(repr(v))
    return t


# ── §5.2 values-only cleansing ──────────────────────────────────────────────────────────────────────
def cleanse(content: bytes, layout_sheets: set[str] | None = None) -> tuple[bytes, dict, list[Issue]]:
    """Values-only copy with the original sheet names; returns (cleansed bytes, report, cleansing issues).

    Blank-handling rules (approved): on data worksheets, fully blank rows inside or above the data block and fully
    blank columns are removed and logged, trailing blank rows / columns are trimmed, and nothing holding a value is
    ever dropped. Informational worksheets (``layout_sheets``, e.g. Cover) keep their layout: only trailing blank
    rows / columns are trimmed.
    """
    layout_sheets = layout_sheets or set()
    wb_f = load_workbook(io.BytesIO(content), data_only=False)
    wb_v = load_workbook(io.BytesIO(content), data_only=True)
    out = Workbook()
    out.remove(out.active)
    steps = [f"Identified {len(wb_f.sheetnames)} worksheets: {', '.join(wb_f.sheetnames)}"]
    report_sheets, issues = [], []
    temp_names = []
    for idx, name in enumerate(wb_f.sheetnames):
        ws_f, ws_v = wb_f[name], wb_v[name]
        tmp = out.create_sheet(f"__values_{idx}")
        temp_names.append((tmp, name))
        grid = [[c for c in row] for row in ws_v.iter_rows(values_only=True)]
        fgrid = [[c for c in row] for row in ws_f.iter_rows(values_only=True)]
        formulas = errors = missing = 0
        err_cells: dict[tuple[int, str], list[str]] = {}
        miss_cells: list[str] = []
        for r, row in enumerate(fgrid, start=1):
            for c, fv in enumerate(row, start=1):
                if isinstance(fv, str) and fv.startswith("="):
                    formulas += 1
                    vv = grid[r - 1][c - 1] if r - 1 < len(grid) and c - 1 < len(grid[r - 1]) else None
                    ref = f"{get_column_letter(c)}{r}"
                    if vv is None:
                        missing += 1
                        miss_cells.append(ref)
                    elif _is_error(vv):
                        errors += 1
                        err_cells.setdefault((c, str(vv).strip().upper()), []).append(ref)
        # blank-handling rules: trailing blank rows / columns trimmed; interior fully-blank rows removed
        nonblank_rows = [i for i, row in enumerate(grid) if any(not _blank(v) for v in row)]
        last_row = max(nonblank_rows) + 1 if nonblank_rows else 0
        width = 0
        for row in grid[:last_row]:
            for c in range(len(row), 0, -1):
                if not _blank(row[c - 1]):
                    width = max(width, c)
                    break
        keep_layout = name in layout_sheets
        interior_blank = [] if keep_layout else [i + 1 for i in range(last_row) if i not in nonblank_rows and i > (nonblank_rows[0] if nonblank_rows else 0)]
        leading_blank = [] if keep_layout or not nonblank_rows else [i + 1 for i in range(nonblank_rows[0])]
        trimmed_rows = max(0, len(grid) - last_row)
        blank_cols = []
        for c in range(0 if keep_layout else width):
            if all(_blank(grid[i][c]) if c < len(grid[i]) else True for i in range(last_row)):
                blank_cols.append(get_column_letter(c + 1))
        keep_cols = [c for c in range(width) if get_column_letter(c + 1) not in blank_cols]
        orig_total = _num_total(v for row in grid for v in row)
        written = 0
        for i in range(last_row):
            if i not in nonblank_rows and not keep_layout:
                continue
            row = grid[i]
            tmp.append([row[c] if c < len(row) else None for c in keep_cols])
            written += 1
        clean_total = _num_total(v for row in tmp.iter_rows(values_only=True) for v in row)
        report_sheets.append({
            "worksheet": name, "original_rows": len(grid), "original_columns": max((len(r) for r in grid), default=0),
            "rows_kept": written, "columns_kept": len(keep_cols), "formulas_converted": formulas - errors - missing,
            "formula_cells": formulas, "formula_errors": errors, "missing_cached_values": missing,
            "blank_rows_removed": len(interior_blank) + len(leading_blank), "trailing_rows_trimmed": trimmed_rows,
            "blank_columns_removed": blank_cols, "numeric_total_original": str(orig_total),
            "numeric_total_cleansed": str(clean_total), "values_preserved": orig_total == clean_total,
        })
        steps.append(f"'{name}': replacement worksheet created; {written} rows x {len(keep_cols)} columns of evaluated "
                     f"values copied ({formulas} formula cells, {errors} error values, {missing} without cached value)")
        for (c, err), refs in err_cells.items():
            issues.append(("ERR", name, c, err, refs))
        if miss_cells:
            issues.append(("MISS", name, None, None, miss_cells))
        if interior_blank or leading_blank or blank_cols:
            issues.append(("BLANK", name, None, None, [f"row {r}" for r in interior_blank + leading_blank] + [f"column {c}" for c in blank_cols]))
        if orig_total != clean_total:
            issues.append(("ALTERED", name, None, None, [str(orig_total), str(clean_total)]))
    for tmp, name in temp_names:
        steps.append(f"Removed original '{name}' from the working copy; renamed replacement '{tmp.title}' -> '{name}'")
        tmp.title = name
    buf = io.BytesIO()
    out.save(buf)
    return buf.getvalue(), {"steps": steps, "sheets": report_sheets,
                            "office_script_steps": ["identify worksheets", "create replacement worksheet",
                                                    "copy evaluated values", "remove original worksheet",
                                                    "rename replacement to original name"]}, issues


def _sheet_names(content: bytes) -> list[str]:
    return load_workbook(io.BytesIO(content), read_only=True).sheetnames


def read_sheets(cleansed: bytes) -> dict[str, Sheet]:
    wb = load_workbook(io.BytesIO(cleansed), data_only=True)
    sheets = {}
    for name in wb.sheetnames:
        rows = [list(r) for r in wb[name].iter_rows(values_only=True)]
        if not rows:
            sheets[name] = Sheet(name, [], [], [], 0)
            continue
        headers = ["" if _blank(h) else str(h).strip() for h in rows[0]]
        sheets[name] = Sheet(name, headers, rows[1:], list(range(2, len(rows) + 1)), 1)
    return sheets


# ── §5.3 / §5.4 validation ──────────────────────────────────────────────────────────────────────────
ACTIONS = {
    "Unrecognized column header": "If '{received}' is the same measure as '{expected}', the mapping owner approves the new alias (queued); otherwise rename the column to '{expected}' and resubmit.",
    "Missing mandatory column": "Add the '{expected}' column to the '{sheet}' worksheet (template FIN-PACK v3) and resubmit.",
    "Invalid financial value": "Fix the broken formula / reference in {cells} so the cell evaluates to a number, save the workbook in Excel and resubmit.",
    "Formula error (propagated)": "Resolves once the source error is fixed; check {cells} after recalculation.",
    "Calculated value unavailable": "Open the workbook in Excel, recalculate (Ctrl+Alt+F9), save, and resubmit so every formula has a cached value.",
    "Unmapped value": "Use the approved {mtype} name ({expected}); if '{received}' is a genuine new {mtype}, the mapping owner reviews the queued proposal before resubmission.",
    "Mapping awaiting approval": "Wait for the mapping owner to approve or reject the pending mapping for '{received}', or use the approved name {expected}.",
    "Conflicting mapping": "The mapping owner must resolve the conflicting approved mappings for '{received}'.",
    "Hierarchy conflict": "Correct the {mtype} so it belongs to the approved parent ({expected}), or ask the mapping owner to review the hierarchy.",
    "Missing worksheet": "Add the mandatory '{expected}' worksheet (template FIN-PACK v3) and resubmit.",
    "Unexpected worksheet": "Remove the worksheet or ask the mapping owner to register it; it is ignored for publishing.",
    "Renamed worksheet": "No action: recognised through the approved worksheet alias.",
    "Recognised alias": "No action: recognised through an approved mapping.",
    "Empty worksheet": "Populate the worksheet or remove it; an empty mandatory worksheet blocks publishing.",
    "Duplicate column": "Keep exactly one column per measure; rename or remove the duplicate.",
    "Unexpected column": "Remove the column or ask the mapping owner to approve it as a new header.",
    "Missing column header": "Give the column a header from the template or delete it.",
    "Invalid data type": "Enter a valid {expected} in {cells} and resubmit.",
    "Missing mandatory value": "Fill the required '{column}' values in {cells} and resubmit.",
    "Reporting period mismatch": "The workbook must contain {expected} data for this submission; correct the months or submit it under the right period.",
    "Duplicate record": "Remove the duplicated rows ({cells}) so each key appears once.",
    "Duplicate submission": "This exact file was already received ({received}); submit a corrected file as a new version instead.",
    "Unsupported file format": "Save the workbook as .xlsx (Excel Workbook) and resubmit.",
    "Blank rows / columns removed": "No action: removed under the approved blank-handling rules.",
    "Values altered during cleansing": "Report to the reporting team: the values-only copy did not preserve the numeric totals.",
    "Summary does not tie out": "Make the Finance Summary formulas reference the full Actuals / Budget ranges and resubmit.",
}


class _V:
    def __init__(self, period: str, index: MappingIndex):
        self.period, self.index = period, index
        self.issues: list[Issue] = []
        self.proposals: dict[tuple[str, str], dict] = {}
        self.ran: set[str] = set()
        self.skipped: dict[str, str] = {}

    def add(self, check, sheet, column, itype, desc, expected, received, sev, cells=None, mtype=None, **fmt):
        action = ACTIONS.get(itype, "Review and resubmit.").format(
            expected=expected, received=received, sheet=sheet, cells=", ".join((cells or [])[:6]) or "the affected cells",
            column=column, mtype=(mtype or "value").replace("_", " ").lower(), **fmt)
        self.issues.append(Issue(check, sheet, column, itype, desc, expected, received, sev, action, list(cells or []), mtype))

    def propose(self, mtype, value, sheet, column, issue_type):
        key = (mtype, str(value).strip().casefold())
        if key in self.proposals:
            return self.proposals[key]
        best, conf = self.index.suggest(mtype, value)
        p = {"mapping_type": mtype, "source_value": str(value).strip(), "suggested_value": best["canonical_value"] if best else None,
             "suggested_code": best["canonical_code"] if best else None, "parent_code": best.get("parent_code") if best else None,
             "attributes": best.get("attributes", {}) if best else {}, "confidence": conf, "worksheet": sheet,
             "column_name": column, "reason": issue_type}
        self.proposals[key] = p
        return p


def _canonical_sheet(index: MappingIndex, name: str):
    r = index.resolve("SCENARIO", name)
    return r


def validate(cleansed: bytes, report: dict, clean_issues: list, filename: str, period: str, index: MappingIndex,
             history: list[dict] | None = None, checksum: str = "") -> tuple[list[dict], list[dict], list[dict], dict]:
    v = _V(period, index)
    sheets = read_sheets(cleansed)
    v.ran.add("FILE_FORMAT")

    # duplicate submission
    v.ran.add("DUPLICATE_SUBMISSIONS")
    for h in history or []:
        if checksum and h.get("checksum") == checksum:
            v.add("DUPLICATE_SUBMISSIONS", None, None, "Duplicate submission",
                  f"Identical file content (SHA-256 {checksum[:12]}...) was already received.",
                  "A new or corrected file", f"submission {h['submission_id']} v{h['version']} ({h['status']})", "CRITICAL")
            break

    # cleansing findings
    for kind, sheet, col, err, refs in clean_issues:
        if kind == "MISS":
            v.add("FORMULA_ERRORS", sheet, None, "Calculated value unavailable",
                  f"{len(refs)} formula cell(s) have no cached result, so the evaluated value is unknown.",
                  "Evaluated value", "Formula without cached result", "HIGH", refs)
        elif kind == "BLANK":
            v.add("DATA_TYPES", sheet, None, "Blank rows / columns removed",
                  f"Removed {len(refs)} fully blank row(s)/column(s) under the approved blank-handling rules.",
                  "Contiguous data block", "; ".join(refs[:6]), "INFO", refs)
        elif kind == "ALTERED":
            v.add("DATA_TYPES", sheet, None, "Values altered during cleansing",
                  "Numeric total differs between the original and the values-only copy.", refs[0], refs[1], "CRITICAL")

    # worksheets
    v.ran |= {"WORKSHEET_AVAILABILITY", "WORKSHEET_NAMING", "EMPTY_WORKSHEETS"}
    found: dict[str, Sheet] = {}
    for name, sh in sheets.items():
        r = _canonical_sheet(index, name)
        canon = r.entry["canonical_value"] if r.ok else None
        if canon in TEMPLATE and canon not in found:
            found[canon] = sh
            if r.status == "ALIAS":
                v.add("WORKSHEET_NAMING", name, None, "Renamed worksheet",
                      f"Worksheet '{name}' recognised as '{canon}' through an approved alias.", canon, name, "INFO")
        else:
            empty = not sh.headers and not sh.rows
            v.add("WORKSHEET_NAMING", name, None, "Unexpected worksheet",
                  f"Worksheet '{name}' is not part of template FIN-PACK v3 and will be ignored.",
                  ", ".join(k for k in TEMPLATE), name, "LOW")
            if empty:
                v.add("EMPTY_WORKSHEETS", name, None, "Empty worksheet", f"Worksheet '{name}' contains no data.",
                      "Usable financial data", "Empty worksheet", "LOW")
    for canon, spec in TEMPLATE.items():
        if spec["mandatory"] and canon not in found:
            v.add("WORKSHEET_AVAILABILITY", None, None, "Missing worksheet",
                  f"Mandatory worksheet '{canon}' was not found.", canon, "Worksheet not found", "CRITICAL")

    records: dict[str, list[dict]] = {"actuals": [], "budget": [], "projection": [], "summary": []}
    resolved_cols: dict[str, dict[int, str]] = {}
    for canon, sh in found.items():
        spec = TEMPLATE[canon]
        if not spec["data"]:
            continue
        if not sh.rows or all(all(_blank(x) for x in row) for row in sh.rows):
            v.add("EMPTY_WORKSHEETS", sh.name, None, "Empty worksheet",
                  f"Mandatory worksheet '{sh.name}' contains no data rows.", "At least one data row", "0 data rows", "CRITICAL")
            continue
        cols = _validate_headers(v, sh, canon, spec)
        resolved_cols[canon] = cols
        recs = _validate_rows(v, sh, canon, spec, cols)
        records[{"Actuals": "actuals", "Budget": "budget", "Projection": "projection", "Finance Summary": "summary"}[canon]] = recs

    _tie_out(v, records)
    checks = _check_results(v, report)
    issues = sorted((i.as_dict() for i in v.issues), key=lambda i: (SEVERITY_ORDER[i["severity"]], i["worksheet"] or "", i["check_code"]))
    return checks, issues, list(v.proposals.values()), records


def _validate_headers(v: _V, sh: Sheet, canon: str, spec: dict) -> dict[int, str]:
    v.ran |= {"COLUMN_HEADERS", "DUPLICATE_COLUMNS", "MAPPING_VALIDATION"}
    cols: dict[int, str] = {}
    unknown: list[tuple[int, str]] = []
    pending_targets: dict[str, str] = {}
    seen_text: dict[str, int] = {}
    allowed = set(spec["required"]) | set(spec["optional"])
    for ci, h in enumerate(sh.headers):
        letter = get_column_letter(ci + 1)
        if not h:
            if any(not _blank(r[ci] if ci < len(r) else None) for r in sh.rows):
                v.add("COLUMN_HEADERS", sh.name, f"column {letter}", "Missing column header",
                      f"Column {letter} holds values but has no header.", "A template header", "(blank)", "MEDIUM", [f"{letter}1"])
            continue
        key_t = h.casefold()
        if key_t in seen_text:
            v.add("DUPLICATE_COLUMNS", sh.name, h, "Duplicate column", f"Header '{h}' appears more than once.",
                  "Unique column headers", f"'{h}' in columns {get_column_letter(seen_text[key_t] + 1)} and {letter}", "HIGH",
                  [f"{get_column_letter(seen_text[key_t] + 1)}1", f"{letter}1"])
            continue
        seen_text[key_t] = ci
        r = v.index.resolve("HEADER", h)
        if r.ok:
            key = r.entry["canonical_code"]
            if key in cols.values():
                first = next(c for c, k in cols.items() if k == key)
                v.add("DUPLICATE_COLUMNS", sh.name, h, "Duplicate column",
                      f"Headers '{sh.headers[first]}' and '{h}' both map to '{HEADERS[key][0]}' (ambiguous).",
                      "One column per measure", f"{sh.headers[first]} / {h}", "HIGH", [f"{get_column_letter(first + 1)}1", f"{letter}1"])
                continue
            cols[ci] = key
            if r.status == "ALIAS":
                v.add("MAPPING_VALIDATION", sh.name, h, "Recognised alias",
                      f"Header '{h}' recognised as '{r.entry['canonical_value']}' through an approved alias.",
                      r.entry["canonical_value"], h, "INFO", [f"{letter}1"], "HEADER")
            if key not in allowed:
                v.add("COLUMN_HEADERS", sh.name, h, "Unexpected column",
                      f"'{h}' is a known header but not expected on '{canon}'; it is ignored.", "Template columns", h, "LOW", [f"{letter}1"])
                del cols[ci]
        elif r.status == "PENDING":
            unknown.append((ci, h))
            pending_targets[r.entry["canonical_code"]] = h
            mandatory = r.entry["canonical_code"] in spec["required"]
            v.add("MAPPING_VALIDATION", sh.name, h, "Mapping awaiting approval",
                  f"Header '{h}' has a pending mapping proposal ('{h}' -> '{r.entry['canonical_value']}') that the mapping "
                  f"owner has not approved yet" + ("; mandatory column '" + r.entry["canonical_value"] + "' is therefore missing." if mandatory else "."),
                  r.entry["canonical_value"], h, "CRITICAL" if mandatory else "HIGH", [f"{letter}1"], "HEADER")
        elif r.status == "CONFLICT":
            unknown.append((ci, h))
            v.add("MAPPING_VALIDATION", sh.name, h, "Conflicting mapping",
                  f"Header '{h}' maps to several canonical headers.", " / ".join(c["canonical_value"] for c in r.candidates),
                  h, "HIGH", [f"{letter}1"], "HEADER")
        else:
            unknown.append((ci, h))
    missing = [k for k in spec["required"] if k not in cols.values() and k not in pending_targets]
    for ci, h in unknown:
        letter = get_column_letter(ci + 1)
        if v.index.resolve("HEADER", h).status in ("PENDING", "CONFLICT"):
            continue
        p = v.propose("HEADER", h, sh.name, h, "Unrecognized column header")
        target = p["suggested_code"]
        if target in missing:
            missing.remove(target)
            v.add("COLUMN_HEADERS", sh.name, h, "Unrecognized column header",
                  f"Header '{h}' is not in the approved mapping; mandatory column '{HEADERS[target][0]}' is therefore missing. "
                  f"A mapping proposal '{h}' -> '{HEADERS[target][0]}' was routed to the mapping owner.",
                  HEADERS[target][0], h, "CRITICAL", [f"{letter}1"], "HEADER")
        else:
            v.add("COLUMN_HEADERS", sh.name, h, "Unexpected column",
                  f"Header '{h}' is not recognised" + (f" (closest approved header: '{p['suggested_value']}')" if p["suggested_value"] else "")
                  + "; the column is ignored.", "Template columns", h, "MEDIUM" if p["suggested_value"] else "LOW",
                  [f"{letter}1"], "HEADER")
    for k in missing:
        v.add("COLUMN_HEADERS", sh.name, HEADERS[k][0], "Missing mandatory column",
              f"Mandatory column '{HEADERS[k][0]}' was not found on '{sh.name}'.", HEADERS[k][0], "Column not found", "CRITICAL")
    return cols


def _validate_rows(v: _V, sh: Sheet, canon: str, spec: dict, cols: dict[int, str]) -> list[dict]:
    v.ran |= {"DATA_TYPES", "FORMULA_ERRORS", "MANDATORY_FIELDS", "REPORTING_PERIOD", "DUPLICATE_RECORDS"}
    by_key = {k: ci for ci, k in cols.items()}
    errs: dict[tuple[str, str], list[str]] = {}
    bad_type: dict[str, list[str]] = {}
    missing_val: dict[str, list[str]] = {}
    period_bad: list[str] = []
    seen_keys: dict[tuple, int] = {}
    dups: list[str] = []
    out = []
    unmapped: dict[tuple[str, str], list[str]] = {}
    hier_bad: dict[tuple[str, str], list[str]] = {}
    is_summary = canon == "Finance Summary"
    for ri, row in zip(sh.row_numbers, sh.rows):
        rec, ok = {"_row": ri}, True
        label = row[by_key["franchise"]] if is_summary and "franchise" in by_key and by_key["franchise"] < len(row) else None
        if is_summary and isinstance(label, str) and label.strip().casefold() in ("total", "grand total"):
            rec["_total"] = True
        for ci, key in cols.items():
            val = row[ci] if ci < len(row) else None
            ref = f"{get_column_letter(ci + 1)}{ri}"
            dtype = HEADERS[key][2]
            if _is_error(val):
                errs.setdefault((key, str(val).strip().upper()), []).append(ref)
                ok = False
                rec[key] = None
                continue
            if _blank(val):
                if key in spec["required"] and not rec.get("_total"):
                    missing_val.setdefault(key, []).append(ref)
                    ok = False
                rec[key] = None
                continue
            if dtype == "number":
                m = to_money(val)
                if m is None:
                    bad_type.setdefault(key, []).append(ref)
                    ok = False
                rec[key] = val if key == "phasing_pct" else m
            elif dtype == "month":
                pm = parse_month(val)
                if pm is None:
                    bad_type.setdefault(key, []).append(ref)
                    ok = False
                rec[key] = pm
            else:
                if isinstance(val, (int, float)) and not isinstance(val, bool):
                    bad_type.setdefault(key, []).append(ref)
                rec[key] = str(val).strip()
        # reporting period
        pm = rec.get("reporting_month")
        if pm and spec["period_rule"] == "equals" and pm != v.period:
            period_bad.append(f"{get_column_letter(by_key['reporting_month'] + 1)}{ri}={pm}")
        if pm and spec["period_rule"] == "after" and not (pm > v.period and pm[:4] == v.period[:4]):
            period_bad.append(f"{get_column_letter(by_key['reporting_month'] + 1)}{ri}={pm}")
        # business mapping of hierarchy values
        for dim, mtype in DIMENSIONS.items():
            val = rec.get(dim)
            if not val or rec.get("_total"):
                continue
            r = v.index.resolve(mtype, val)
            if r.ok:
                rec[f"{dim}_code"] = r.entry["canonical_code"]
                rec[f"{dim}_parent"] = r.entry.get("parent_code")
                if r.status == "ALIAS":
                    unmapped.setdefault(("ALIAS", mtype, val, r.entry["canonical_value"]), []).append(
                        f"{get_column_letter(by_key[dim] + 1)}{ri}")
            else:
                ok = False
                unmapped.setdefault((r.status, mtype, val, (r.entry or {}).get("canonical_value")), []).append(
                    f"{get_column_letter(by_key[dim] + 1)}{ri}")
        if rec.get("country_code") and rec.get("region_code") and rec.get("country_parent") != rec["region_code"]:
            hier_bad.setdefault(("COUNTRY", rec["country"], rec.get("country_parent") or "?"), []).append(f"row {ri}")
        if rec.get("business_unit_code") and rec.get("franchise_code") and rec.get("business_unit_parent") != rec["franchise_code"]:
            hier_bad.setdefault(("BUSINESS_UNIT", rec["business_unit"], rec.get("business_unit_parent") or "?"), []).append(f"row {ri}")
        key = tuple(rec.get(k) for k in spec["keys"])
        if all(x is not None for x in key):
            if key in seen_keys:
                dups.append(f"rows {seen_keys[key]} & {ri}")
            else:
                seen_keys[key] = ri
        rec["_valid"] = ok
        out.append(rec)

    for (key, err), refs in errs.items():
        disp = HEADERS[key][0]
        root = key not in DERIVED_COLUMNS and not (canon == "Finance Summary")
        if key in MEASURE_COLUMNS and key in spec["required"] and root:
            v.add("FORMULA_ERRORS", sh.name, disp, "Invalid financial value",
                  f"{len(refs)} '{disp}' value(s) evaluate to {err}.", "Numeric value", err, "CRITICAL", refs)
        else:
            v.add("FORMULA_ERRORS", sh.name, disp, "Formula error (propagated)",
                  f"{len(refs)} '{disp}' cell(s) evaluate to {err}, propagated from an upstream error.",
                  "Numeric value", err, "MEDIUM", refs)
    for key, refs in bad_type.items():
        disp, _m, dtype = HEADERS[key]
        exp = {"number": "numeric value", "month": "reporting month (e.g. 2026-09 or Sep-26)", "text": "text value"}[dtype]
        v.add("DATA_TYPES", sh.name, disp, "Invalid data type", f"{len(refs)} '{disp}' value(s) are not a valid {exp}.",
              exp, f"{len(refs)} invalid cell(s)", "HIGH" if dtype != "text" else "MEDIUM", refs)
    for key, refs in missing_val.items():
        disp = HEADERS[key][0]
        v.add("MANDATORY_FIELDS", sh.name, disp, "Missing mandatory value", f"{len(refs)} required '{disp}' value(s) are empty.",
              "A value in every row", f"{len(refs)} empty cell(s)", "HIGH", refs)
    if period_bad:
        exp = v.period if spec["period_rule"] == "equals" else f"months after {v.period} in FY{v.period[:4]}"
        v.add("REPORTING_PERIOD", sh.name, "Reporting Month", "Reporting period mismatch",
              f"{len(period_bad)} row(s) do not belong to the submitted period.", exp, "; ".join(period_bad[:4]), "CRITICAL", period_bad)
    if dups:
        v.add("DUPLICATE_RECORDS", sh.name, None, "Duplicate record",
              f"{len(dups)} duplicated key(s) ({' x '.join(HEADERS[k][0] for k in spec['keys'])}).", "One row per key",
              "; ".join(dups[:4]), "HIGH", dups)
    for (status, mtype, val, canon_v), refs in unmapped.items():
        label = mtype.replace("_", " ").lower()
        approved = " | ".join(c["canonical_value"] for c in v.index.canonicals(mtype))
        if status == "ALIAS":
            v.add("MAPPING_VALIDATION", sh.name, mtype.replace("_", " ").title(), "Recognised alias",
                  f"'{val}' recognised as {label} '{canon_v}' through an approved alias.", canon_v, val, "INFO", refs, mtype)
        elif status == "PENDING":
            v.add("MAPPING_VALIDATION", sh.name, mtype.replace("_", " ").title(), "Mapping awaiting approval",
                  f"{label.capitalize()} '{val}' has a pending mapping proposal.", approved, val, "HIGH", refs, mtype)
        elif status == "CONFLICT":
            v.add("MAPPING_VALIDATION", sh.name, mtype.replace("_", " ").title(), "Conflicting mapping",
                  f"{label.capitalize()} '{val}' maps to several canonical values.", approved, val, "HIGH", refs, mtype)
        else:
            p = v.propose(mtype, val, sh.name, mtype.replace("_", " ").title(), f"Unmapped {label}")
            hint = f" Closest approved {label}: '{p['suggested_value']}'." if p["suggested_value"] else ""
            v.add("MAPPING_VALIDATION", sh.name, mtype.replace("_", " ").title(), "Unmapped value",
                  f"Unmapped {label}: '{val}' is not an approved {label} name or alias.{hint} Proposal routed to the mapping owner.",
                  f"Approved {label} name ({approved})", val, "HIGH", refs, mtype)
    for (mtype, val, parent), refs in hier_bad.items():
        v.add("MAPPING_VALIDATION", sh.name, mtype.replace("_", " ").title(), "Hierarchy conflict",
              f"'{val}' belongs to '{parent}' in the approved hierarchy, which conflicts with the row's parent value.",
              f"parent {parent}", val, "HIGH", refs, mtype)
    return out


def _tie_out(v: _V, records: dict):
    summ = [r for r in records.get("summary", []) if not r.get("_total") and r.get("_valid")]
    acts = records.get("actuals", [])
    if (not summ or not acts or not all(r.get("_valid") for r in acts)
            or not all("net_sales_usd" in r and r.get("franchise_code") for r in acts)):
        v.skipped["SUMMARY_TIE_OUT"] = "Detail or summary rows have open errors"
        return
    v.ran.add("SUMMARY_TIE_OUT")
    by_f: dict[str, Decimal] = {}
    for r in acts:
        by_f[r.get("franchise_code")] = by_f.get(r.get("franchise_code"), Decimal(0)) + (r.get("net_sales_usd") or 0)
    for s in summ:
        exp = by_f.get(s.get("franchise_code"), Decimal("0.00"))
        if s.get("summary_actual") is not None and s["summary_actual"] != exp:
            v.add("SUMMARY_TIE_OUT", "Finance Summary", "Actual Net Sales USD", "Summary does not tie out",
                  f"Summary actual for '{s.get('franchise')}' differs from the Actuals detail.", f"{exp:,.2f}",
                  f"{s['summary_actual']:,.2f}", "HIGH", [f"row {s['_row']}"])


def _check_results(v: _V, report: dict) -> list[dict]:
    by_check: dict[str, list[Issue]] = {}
    for i in v.issues:
        by_check.setdefault(i.check_code, []).append(i)
    out = []
    for code, name, req in CHECKS:
        found = [i for i in by_check.get(code, []) if i.severity != "INFO"]
        if code not in v.ran and not found:
            status, detail = "SKIPPED", v.skipped.get(code, "Not reached (earlier critical failure)")
        elif any(i.severity in BLOCKING for i in found):
            status = "FAIL"
            detail = f"{sum(1 for i in found if i.severity in BLOCKING)} blocking issue(s)"
        elif found:
            status, detail = "WARN", f"{len(found)} non-blocking issue(s)"
        else:
            status, detail = "PASS", "No issues"
        out.append({"check_code": code, "check_name": name, "requirement": req, "status": status, "detail": detail,
                    "issue_count": len(by_check.get(code, []))})
    return out


def process(content: bytes, filename: str, period: str, index: MappingIndex, history: list[dict] | None = None) -> Result:
    """Run cleansing + validation on an uploaded file. Never raises on bad input: it reports."""
    checksum = sha256(content)
    ext = ("." + filename.rsplit(".", 1)[-1].lower()) if "." in filename else ""
    fmt_issue = None
    if ext not in ACCEPTED_EXTENSIONS:
        fmt_issue = f"Extension '{ext or '(none)'}' is not accepted"
    elif not zipfile.is_zipfile(io.BytesIO(content)):
        fmt_issue = "The file is not a valid Excel workbook (not an Office Open XML package)"
    cleansed, report, clean_issues = None, {"steps": [], "sheets": []}, []
    if fmt_issue is None:
        try:
            layout = {n for n in _sheet_names(content) if index.code("SCENARIO", n) == "COVER"}
            cleansed, report, clean_issues = cleanse(content, layout)
        except Exception as e:  # unreadable / corrupt workbook: reported, not raised
            fmt_issue = f"The workbook could not be read ({type(e).__name__})"
    if fmt_issue:
        v = _V(period, index)
        v.ran.add("FILE_FORMAT")
        v.add("FILE_FORMAT", None, None, "Unsupported file format", fmt_issue + ".", "Excel workbook (.xlsx / .xlsm)",
              filename, "CRITICAL")
        v.ran.add("DUPLICATE_SUBMISSIONS")
        for h in history or []:
            if h.get("checksum") == checksum:
                v.add("DUPLICATE_SUBMISSIONS", None, None, "Duplicate submission", "Identical file content was already received.",
                      "A new or corrected file", f"submission {h['submission_id']} v{h['version']}", "CRITICAL")
                break
        return Result(filename, period, checksum, None, report, _check_results(v, report),
                      [i.as_dict() for i in v.issues], [], {}, [])
    checks, issues, proposals, records = validate(cleansed, report, clean_issues, filename, period, index, history, checksum)
    return Result(filename, period, checksum, cleansed, report, checks, issues, proposals, records,
                  list(read_sheets(cleansed).keys()))


def extract_records(cleansed: bytes, index: MappingIndex, period: str) -> dict[str, list[dict]]:
    """Standardised finance rows (codes resolved through approved mappings) from a cleansed workbook.

    Used by the publish job; raises ``ValueError`` if the workbook no longer validates (defence in depth).
    """
    _checks, issues, _p, records = validate(cleansed, {"sheets": []}, [], "cleansed.xlsx", period, index, [], "")
    blocking = [i for i in issues if i["severity"] in BLOCKING]
    if blocking:
        raise ValueError(f"{len(blocking)} blocking issue(s) remain: " + "; ".join(i["issue_type"] for i in blocking[:5]))

    def fin(r, with_month=True):
        d = {"country_code": r["country_code"], "bu_code": r["business_unit_code"],
             "net_sales": r["net_sales_usd"], "vmc": r["vmc_usd"], "cts": r["cts_usd"]}
        if with_month:
            d["month"] = r["reporting_month"]
        for k in ("gross_sales_usd", "sales_deductions_usd"):
            if k in r:
                d[k.replace("_usd", "").replace("sales_deductions", "deductions")] = r[k]
        return d

    return {
        "actuals": [fin(r) for r in records["actuals"]],
        "budget": [fin(r) for r in records["budget"]],
        "projection": [fin(r) for r in records["projection"]],
        "summary": [{"franchise_code": r.get("franchise_code"), "actual": r.get("summary_actual"),
                     "budget": r.get("summary_budget"), "total": bool(r.get("_total"))} for r in records["summary"]],
    }


def template_requirements() -> list[dict]:
    out = []
    for name, spec in TEMPLATE.items():
        out.append({"worksheet": name, "classification": spec["scenario"], "mandatory": spec["mandatory"],
                    "required_columns": [HEADERS[k][0] for k in spec.get("required", [])],
                    "optional_columns": [HEADERS[k][0] for k in spec.get("optional", [])],
                    "period_rule": {"equals": "Reporting Month = submitted period",
                                    "after": "Months after the submitted period, same fiscal year"}.get(spec.get("period_rule"), "-")})
    return out
