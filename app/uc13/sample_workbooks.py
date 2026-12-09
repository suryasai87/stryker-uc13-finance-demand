"""Generates the realistic finance-pack sample workbooks (xlsxwriter, formulas WITH cached results so they behave
like workbooks saved by Excel). Run ``python scripts/make_samples.py`` to (re)write ``app/samples/*.xlsx``.

Variants:
* ``clean``      - a pack that passes every check (P07, P08 v2 baseline);
* ``p08_v1``     - August v1: uses the header 'Cost-to-Serve USD' (pending alias - historical record);
* ``issues``     - September v1 with the §5.5 issues: renamed header 'Net Revenue USD', a #REF! budget value,
                   Projection without 'Reporting Month', unmapped franchise 'Ortho & Spine', a stray empty sheet
                   and an interior blank row;
* ``corrected``  - September v2: fixes the #REF!, the missing column and the franchise name, and keeps the
                   genuinely renamed header 'Net Revenue USD' (approved by the mapping owner as an alias).
"""
from __future__ import annotations

import io
from datetime import datetime
from decimal import Decimal

from . import reference as R
from . import seed

FILES = {
    "FY26_P07_Finance_Pack_v1.xlsx": ("2026-07", "clean"),
    "FY26_P08_Finance_Pack_v1.xlsx": ("2026-08", "p08_v1"),
    "FY26_P08_Finance_Pack_v2.xlsx": ("2026-08", "clean"),
    "FY26_P09_Finance_Pack_v1.xlsx": ("2026-09", "issues"),
    "FY26_P09_Finance_Pack_v2_corrected.xlsx": ("2026-09", "corrected"),
}
DESCRIPTIONS = {
    "FY26_P09_Finance_Pack_v1.xlsx": "September pack as first submitted: renamed header, #REF! value, missing column, new franchise name (fails).",
    "FY26_P09_Finance_Pack_v2_corrected.xlsx": "September pack resubmitted after Finance corrected the issues (passes once the header alias is approved).",
    "FY26_P08_Finance_Pack_v2.xlsx": "August pack (clean) - the baseline that is already published.",
    "FY26_P08_Finance_Pack_v1.xlsx": "August pack v1 (historical) - used a header that is still awaiting approval.",
    "FY26_P07_Finance_Pack_v1.xlsx": "July pack (clean, historical).",
}


def _f(x: Decimal) -> float:
    return float(x)


def build(period: str, variant: str) -> bytes:
    import xlsxwriter

    pack = seed.finance_pack(period)
    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True})
    hdr = wb.add_format({"bold": True, "bg_color": "#1F2A44", "font_color": "#FFFFFF", "border": 1})
    money = wb.add_format({"num_format": "#,##0.00"})
    pct = wb.add_format({"num_format": "0.00%"})
    mon = wb.add_format({"num_format": "mmm-yy"})
    title = wb.add_format({"bold": True, "font_size": 14})
    issues, corrected = variant == "issues", variant == "corrected"
    renamed = issues or corrected
    pmonth = datetime(int(period[:4]), int(period[5:7]), 1)

    cover = wb.add_worksheet("Cover")
    cover.write("A1", f"Stryker | FY{period[2:4]} P{period[5:7]} Finance Pack", title)
    for r, (k, val) in enumerate([("Reporting month", pmonth.strftime("%b-%Y")), ("Scope", "Americas + EMEA"),
                                  ("Prepared by", "Finance Operations - Americas & EMEA"), ("Template", "FIN-PACK v3"),
                                  ("Currency", "USD")], start=2):
        cover.write(r, 0, k)
        cover.write(r, 1, val)
    cover.write(8, 0, "Do not rename worksheets or headers without Finance Data Governance approval.")
    cover.set_column(0, 1, 34)

    def dims(row):
        g, b = R.geo(row["country_code"]), R.bu(row["bu_code"])
        f = R.franchise(b["franchise_code"])["franchise"]
        return g["region"], g["country"], f, b["business_unit"]

    # ── Actuals ────────────────────────────────────────────────────────────────────────────────
    ws = wb.add_worksheet("Actuals")
    cts_header = "Cost-to-Serve USD" if variant == "p08_v1" else "CTS USD"
    net_header = "Net Revenue USD" if renamed else "Net Sales USD"
    heads = ["Reporting Month", "Region", "Country", "Franchise", "Business Unit", "Gross Sales USD",
             "Sales Deductions USD", net_header, "VMC USD", cts_header, "Gross Margin USD"]
    ws.write_row(0, 0, heads, hdr)
    act_rows = sorted(pack["actuals"], key=lambda r: (R.bu(r["bu_code"])["franchise_code"] != "ORTHO", R.FIN_COMBOS.index((r["country_code"], r["bu_code"]))))
    excel_row, act_cells = 1, {}
    for i, r in enumerate(act_rows):
        if issues and i == 3:
            excel_row += 1                                  # an interior blank row (removed by the blank rules)
        reg, ctry, fr, bun = dims(r)
        ws.write_datetime(excel_row, 0, pmonth, mon)
        ws.write_row(excel_row, 1, [reg, ctry, fr, bun])
        n = excel_row + 1
        ws.write_number(excel_row, 5, _f(r["gross_sales"]), money)
        ws.write_number(excel_row, 6, _f(r["deductions"]), money)
        ws.write_formula(excel_row, 7, f"=F{n}-G{n}", money, _f(r["net_sales"]))
        ws.write_number(excel_row, 8, _f(r["vmc"]), money)
        ws.write_number(excel_row, 9, _f(r["cts"]), money)
        ws.write_formula(excel_row, 10, f"=H{n}-I{n}", money, _f(r["net_sales"] - r["vmc"]))
        act_cells.setdefault(R.bu(r["bu_code"])["franchise_code"], []).append((n, r))
        excel_row += 1
    ws.set_column(0, 10, 18)

    # ── Budget ─────────────────────────────────────────────────────────────────────────────────
    ws = wb.add_worksheet("Budget")
    ws.write_row(0, 0, ["Reporting Month", "Region", "Country", "Franchise", "Business Unit", "FY Budget Net Sales USD",
                        "Net Sales USD", "Phasing %", "VMC USD", "CTS USD"], hdr)
    fyb = {(x["country_code"], x["bu_code"]): x["net_sales"] for x in pack["fy_budget"]}
    bud_rows = sorted(pack["budget"], key=lambda r: (R.bu(r["bu_code"])["franchise_code"] != "ORTHO", R.FIN_COMBOS.index((r["country_code"], r["bu_code"]))))
    bud_cells: dict[str, list] = {}
    ref_row = None
    for i, r in enumerate(bud_rows):
        e, n = i + 1, i + 2
        reg, ctry, fr, bun = dims(r)
        ws.write_datetime(e, 0, pmonth, mon)
        ws.write_row(e, 1, [reg, ctry, fr, bun])
        fy = fyb[(r["country_code"], r["bu_code"])]
        ws.write_number(e, 5, _f(fy), money)
        if issues and i == 3:
            ws.write_formula(e, 6, f"=ROUND(#REF!*F{n},2)", money, "#REF!")
            ws.write_formula(e, 7, f"=G{n}/F{n}", pct, "#REF!")
            ref_row = n
        else:
            ws.write_number(e, 6, _f(r["net_sales"]), money)
            ws.write_formula(e, 7, f"=G{n}/F{n}", pct, float(r["net_sales"] / fy))
        ws.write_number(e, 8, _f(r["vmc"]), money)
        ws.write_number(e, 9, _f(r["cts"]), money)
        bud_cells.setdefault(R.bu(r["bu_code"])["franchise_code"], []).append((n, r))
    ws.set_column(0, 9, 18)

    # ── Projection ─────────────────────────────────────────────────────────────────────────────
    ws = wb.add_worksheet("Projection")
    p_heads = ["Reporting Month", "Region", "Country", "Franchise", "Business Unit", "Net Sales USD", "VMC USD", "CTS USD"]
    if issues:
        p_heads = p_heads[1:]
    ws.write_row(0, 0, p_heads, hdr)
    proj_rows = sorted(pack["projection"], key=lambda r: (r["month"], R.FIN_COMBOS.index((r["country_code"], r["bu_code"]))))
    proj_cells: dict[str, list] = {}
    for i, r in enumerate(proj_rows):
        e, c0 = i + 1, 0
        reg, ctry, fr, bun = dims(r)
        if not issues:
            ws.write_datetime(e, 0, datetime(int(r["month"][:4]), int(r["month"][5:7]), 1), mon)
            c0 = 1
        ws.write_row(e, c0, [reg, ctry, fr, bun])
        ws.write_number(e, c0 + 4, _f(r["net_sales"]), money)
        ws.write_number(e, c0 + 5, _f(r["vmc"]), money)
        ws.write_number(e, c0 + 6, _f(r["cts"]), money)
        proj_cells.setdefault(R.bu(r["bu_code"])["franchise_code"], []).append((i + 2, r))
    proj_col = "E" if issues else "F"
    ws.set_column(0, 7, 18)

    # ── Finance Summary (formulas over the detail sheets) ──────────────────────────────────────
    ws = wb.add_worksheet("Finance Summary")
    ws.write_row(0, 0, ["Franchise", "Actual Net Sales USD", "Budget Net Sales USD", "Variance vs Budget USD",
                        "Variance vs Budget %", "ROY Projection USD"], hdr)
    for i, fcode in enumerate(["ORTHO", "MSNT"]):
        e, n = i + 1, i + 2
        label = R.franchise(fcode)["franchise"]
        if issues and fcode == "ORTHO":
            label = "Ortho & Spine"
        ws.write(e, 0, label)
        a = sum((r["net_sales"] for _n, r in act_cells[fcode]), Decimal(0))
        b = sum((r["net_sales"] for _n, r in bud_cells[fcode]), Decimal(0))
        p = sum((r["net_sales"] for _n, r in proj_cells[fcode]), Decimal(0))
        broken = issues and any(nn == ref_row for nn, _r in bud_cells[fcode])
        ws.write_formula(e, 1, "=" + "+".join(f"Actuals!H{nn}" for nn, _r in act_cells[fcode]), money, _f(a))
        ws.write_formula(e, 2, "=" + "+".join(f"Budget!G{nn}" for nn, _r in bud_cells[fcode]), money, "#REF!" if broken else _f(b))
        ws.write_formula(e, 3, f"=B{n}-C{n}", money, "#REF!" if broken else _f(a - b))
        ws.write_formula(e, 4, f"=D{n}/C{n}", pct, "#REF!" if broken else float((a - b) / b))
        ws.write_formula(e, 5, "=" + "+".join(f"Projection!{proj_col}{nn}" for nn, _r in proj_cells[fcode]), money, _f(p))
    ws.write(3, 0, "Total")
    tot_a = sum((r["net_sales"] for rows in act_cells.values() for _n, r in rows), Decimal(0))
    tot_b = sum((r["net_sales"] for rows in bud_cells.values() for _n, r in rows), Decimal(0))
    tot_p = sum((r["net_sales"] for rows in proj_cells.values() for _n, r in rows), Decimal(0))
    ws.write_formula(3, 1, "=SUM(B2:B3)", money, _f(tot_a))
    ws.write_formula(3, 2, "=SUM(C2:C3)", money, "#REF!" if issues else _f(tot_b))
    ws.write_formula(3, 3, "=B4-C4", money, "#REF!" if issues else _f(tot_a - tot_b))
    ws.write_formula(3, 4, "=D4/C4", pct, "#REF!" if issues else float((tot_a - tot_b) / tot_b))
    ws.write_formula(3, 5, "=SUM(F2:F3)", money, _f(tot_p))
    ws.set_column(0, 5, 24)

    if issues:
        wb.add_worksheet("Sheet1")                         # stray empty sheet
    wb.close()
    return buf.getvalue()


def build_all() -> dict[str, bytes]:
    return {name: build(period, variant) for name, (period, variant) in FILES.items()}
