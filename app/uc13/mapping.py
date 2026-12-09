"""Central business-mapping repository (§5.4): the approved seed, the resolution index every dataset is conformed
through, and the suggestion engine that turns an unrecognised value into a mapping proposal for the owner.

A mapping entry maps a ``source_value`` (a header, a sheet name, a country code, a historical BU name ...) of a
``mapping_type`` onto a canonical value + code. Canonical rows map to themselves. Only APPROVED entries resolve;
PENDING proposals wait for the mapping owner; an alias can resolve to exactly one canonical (a second, different
approval is a conflict).
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from typing import Iterable

from . import reference as R

MAPPING_TYPES = {
    "HEADER": "Financial column header",
    "MEASURE": "Financial measure / KPI",
    "SCENARIO": "Worksheet / Actual-Budget-Projection classification",
    "REGION": "Region",
    "COUNTRY": "Country",
    "MARKET": "Market",
    "FRANCHISE": "Franchise",
    "BUSINESS_UNIT": "Business unit",
    "PRODUCT": "Product hierarchy (SKU -> BU)",
    "SEGMENT": "Base business / NPI classification",
}
OWNER_ROLE = "MAPPING_OWNER"

#: canonical finance-workbook headers: key -> (display header, measure code or None, data type)
HEADERS = {
    "reporting_month": ("Reporting Month", None, "month"),
    "region": ("Region", None, "text"),
    "country": ("Country", None, "text"),
    "franchise": ("Franchise", None, "text"),
    "business_unit": ("Business Unit", None, "text"),
    "gross_sales_usd": ("Gross Sales USD", "GROSS_SALES", "number"),
    "sales_deductions_usd": ("Sales Deductions USD", "DEDUCTIONS", "number"),
    "net_sales_usd": ("Net Sales USD", "SALES", "number"),
    "vmc_usd": ("VMC USD", "VMC", "number"),
    "cts_usd": ("CTS USD", "CTS", "number"),
    "gross_margin_usd": ("Gross Margin USD", "GROSS_MARGIN", "number"),
    "fy_budget_usd": ("FY Budget Net Sales USD", "SALES", "number"),
    "phasing_pct": ("Phasing %", None, "number"),
    "summary_actual": ("Actual Net Sales USD", "SALES", "number"),
    "summary_budget": ("Budget Net Sales USD", "SALES", "number"),
    "summary_variance": ("Variance vs Budget USD", None, "number"),
    "summary_variance_pct": ("Variance vs Budget %", None, "number"),
    "summary_roy_projection": ("ROY Projection USD", "SALES", "number"),
}
HEADER_ALIASES = {
    "Reporting Period": "reporting_month", "Month": "reporting_month", "BU": "business_unit",
    "Net Sales (USD)": "net_sales_usd", "Variable Manufacturing Cost USD": "vmc_usd",
    "Cost to Serve USD": "cts_usd", "Deductions USD": "sales_deductions_usd",
}
MEASURES = {"SALES": "Sales", "VMC": "Variable Manufacturing Cost (VMC)", "CTS": "Cost to Serve (CTS)",
            "GROSS_SALES": "Gross Sales", "DEDUCTIONS": "Sales Deductions", "GROSS_MARGIN": "Gross Margin"}
SCENARIOS = {  # worksheet name -> (classification code, canonical sheet)
    "Actuals": ("ACTUAL", "Actuals"), "Actual": ("ACTUAL", "Actuals"),
    "Budget": ("BUDGET", "Budget"), "AOP": ("BUDGET", "Budget"),
    "Projection": ("PROJECTION", "Projection"), "LE": ("PROJECTION", "Projection"),
    "Latest Estimate": ("PROJECTION", "Projection"),
    "Finance Summary": ("SUMMARY", "Finance Summary"), "Cover": ("COVER", "Cover"),
}


def _norm(v) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip().casefold()


def seed_entries() -> list[dict]:
    """The approved repository at go-live (plus one aged pending proposal that exercises the SLA rules)."""
    rows: list[dict] = []

    def add(t, src, canon, code, parent=None, attrs=None, system="Reference", canonical=False, status="APPROVED"):
        rows.append({"mapping_type": t, "source_value": src, "canonical_value": canon, "canonical_code": code,
                     "parent_code": parent, "attributes": attrs or {}, "source_system": system,
                     "is_canonical": canonical, "status": status})

    for key, (disp, measure, dtype) in HEADERS.items():
        add("HEADER", disp, disp, key, None, {"measure": measure, "data_type": dtype}, "Finance pack template v3", True)
    for src, key in HEADER_ALIASES.items():
        disp, measure, dtype = HEADERS[key]
        add("HEADER", src, disp, key, None, {"measure": measure, "data_type": dtype}, "Finance pack (historical)")
    for code, name in MEASURES.items():
        add("MEASURE", code, name, code, None, {}, "KPI catalogue", True)
    for src, (code, canon) in SCENARIOS.items():
        add("SCENARIO", src, canon, code, None, {}, "Finance pack template v3", src == canon)
    for r in R.REGIONS:
        add("REGION", r["region"], r["region"], r["region_code"], None, {}, "Reference", True)
    add("REGION", "AMER", "Americas", "AMER", None, {}, "Finance pack (historical)")
    for g in R.GEOGRAPHY:
        add("COUNTRY", g["country"], g["country"], g["country_code"], g["region_code"], {}, "Reference", True)
        add("COUNTRY", g["country_code"], g["country"], g["country_code"], g["region_code"], {}, "SAP ECC")
    for src, cc in (("USA", "US"), ("UK", "GB"), ("Deutschland", "DE")):
        g = R.geo(cc)
        add("COUNTRY", src, g["country"], cc, g["region_code"], {}, "Anaplan" if src != "Deutschland" else "Legacy BPC")
    for g in R.GEOGRAPHY:
        add("MARKET", g["market"], g["market"], g["market_code"], g["country_code"], {}, "Reference", True)
    add("MARKET", "UK&I", "UK & Ireland", "UKI", "GB", {}, "SAP IBP")
    for f in R.FRANCHISES:
        add("FRANCHISE", f["franchise"], f["franchise"], f["franchise_code"], None, {}, "Reference", True)
    for src, code in (("Ortho", "ORTHO"), ("Orthopedics", "ORTHO"), ("MedSurg", "MSNT")):
        add("FRANCHISE", src, R.franchise(code)["franchise"], code, None, {}, "SAP IBP / MDG")
    for b in R.BUSINESS_UNITS:
        add("BUSINESS_UNIT", b["business_unit"], b["business_unit"], b["bu_code"], b["franchise_code"], {}, "Reference", True)
    for src, code, system in (("JR", "JR", "SAP MDG"), ("T&E", "TE", "SAP MDG"), ("INSTR", "INST", "SAP MDG"),
                              ("Joint Repl.", "JR", "Anaplan"), ("Surgical Instruments", "INST", "Anaplan (pre-2025 name)"),
                              ("Trauma and Extremities", "TE", "Finance pack (historical)")):
        b = R.bu(code)
        add("BUSINESS_UNIT", src, b["business_unit"], code, b["franchise_code"], {}, system)
    for p in R.PRODUCTS:
        add("PRODUCT", p["sku"], p["description"], p["sku"], p["bu_code"], {"product_line": p["product_line"]}, "SAP MDG", True)
    add("SEGMENT", "Base Business", "Base Business", "BASE", None, {}, "Reference", True)
    add("SEGMENT", "New Product Introduction", "New Product Introduction", "NPI", None, {}, "Reference", True)
    add("SEGMENT", "Base", "Base Business", "BASE", None, {}, "SAP IBP")
    add("SEGMENT", "NPI", "New Product Introduction", "NPI", None, {}, "NPI governance tracker")
    # aged pending proposal (from the August v1 pack): exercises the approval SLA reminder / escalation rules
    add("HEADER", "Cost-to-Serve USD", "CTS USD", "cts_usd", None, {"measure": "CTS", "data_type": "number"},
        "Finance pack FY26 P08 v1", False, "PENDING")
    return rows


@dataclass
class Resolution:
    entry: dict | None
    status: str          # EXACT (canonical) | ALIAS | UNMAPPED | PENDING | CONFLICT
    candidates: list[dict] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.status in ("EXACT", "ALIAS")


class MappingIndex:
    """Case- and whitespace-insensitive resolver over a mapping snapshot."""

    def __init__(self, entries: Iterable[dict]):
        self.entries = list(entries)
        self._approved: dict[tuple[str, str], list[dict]] = {}
        self._pending: dict[tuple[str, str], dict] = {}
        for e in self.entries:
            k = (e["mapping_type"], _norm(e["source_value"]))
            if e.get("status") == "APPROVED":
                self._approved.setdefault(k, []).append(e)
            elif e.get("status") == "PENDING":
                self._pending[k] = e

    def resolve(self, mapping_type: str, value) -> Resolution:
        k = (mapping_type, _norm(value))
        hits = self._approved.get(k, [])
        codes = {h["canonical_code"] for h in hits}
        if len(codes) > 1:
            return Resolution(None, "CONFLICT", hits)
        if hits:
            h = hits[0]
            return Resolution(h, "EXACT" if h.get("is_canonical") else "ALIAS", hits)
        if k in self._pending:
            return Resolution(self._pending[k], "PENDING", [self._pending[k]])
        return Resolution(None, "UNMAPPED")

    def code(self, mapping_type: str, value) -> str | None:
        r = self.resolve(mapping_type, value)
        return r.entry["canonical_code"] if r.ok else None

    def canonicals(self, mapping_type: str) -> list[dict]:
        return [e for e in self.entries if e["mapping_type"] == mapping_type and e.get("is_canonical")
                and e.get("status") == "APPROVED"]

    def suggest(self, mapping_type: str, value) -> tuple[dict | None, float]:
        """Best canonical for an unrecognised value (string similarity + shared tokens), with a confidence."""
        v = _norm(value)
        tokens = set(re.findall(r"[a-z0-9]+", v))
        best, score = None, 0.0
        for e in self.entries:
            if e["mapping_type"] != mapping_type or e.get("status") != "APPROVED":
                continue
            s = _norm(e["source_value"])
            st = set(re.findall(r"[a-z0-9]+", s))
            sim = difflib.SequenceMatcher(None, v, s).ratio()
            overlap = len(tokens & st) / max(1, len(tokens | st))
            prefix = 0.2 if (tokens and st and min(len(t) for t in tokens) >= 4
                             and any(t.startswith(x[:5]) or x.startswith(t[:5]) for t in tokens for x in st)) else 0.0
            sc = 0.55 * sim + 0.35 * overlap + prefix
            if sc > score:
                canon = next((c for c in self.canonicals(mapping_type) if c["canonical_code"] == e["canonical_code"]), e)
                best, score = canon, sc
        return (best, round(min(score, 0.99), 2)) if score >= 0.35 else (None, round(score, 2))


def header_spec(key: str) -> tuple[str, str | None, str]:
    return HEADERS[key]
