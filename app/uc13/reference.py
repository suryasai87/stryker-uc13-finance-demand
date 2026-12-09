"""Canonical business hierarchy and demo calendar (the approved reference every dataset is conformed to).

Compact by design (100-rows-per-table cap): 2 regions, 4 countries/markets, 2 franchises, 3 business units,
5 SKUs (2 NPI) and 8 planning items (market x SKU). Fiscal year = calendar year. The demo calendar is anchored on
the September 2026 close, exactly like the requirement's L0/L1/L2 example (§8.3): ERP actuals run to 2026-09, the
latest demand-plan cycle (L0) is the October cycle, and Finance has published through 2026-08 until the P09 pack
passes validation.
"""
from __future__ import annotations

FY = 2026
PY = 2025
MONTHS = [f"{FY}-{m:02d}" for m in range(1, 13)]
PY_MONTHS = [f"{PY}-{m:02d}" for m in range(1, 13)]
LATEST_ACTUAL_MONTH = "2026-09"      # ERP sales are closed through September
BASELINE_PUBLISHED_PERIOD = "2026-08"  # last finance period published before the demo
DEMO_PERIOD = "2026-09"              # the P09 finance pack the §13 scenario submits

REGIONS = [
    {"region_code": "AMER", "region": "Americas"},
    {"region_code": "EMEA", "region": "EMEA"},
]

GEOGRAPHY = [
    {"country_code": "US", "country": "United States", "region_code": "AMER", "region": "Americas",
     "market_code": "US", "market": "US"},
    {"country_code": "CA", "country": "Canada", "region_code": "AMER", "region": "Americas",
     "market_code": "CA", "market": "Canada"},
    {"country_code": "DE", "country": "Germany", "region_code": "EMEA", "region": "EMEA",
     "market_code": "DACH", "market": "DACH"},
    {"country_code": "GB", "country": "United Kingdom", "region_code": "EMEA", "region": "EMEA",
     "market_code": "UKI", "market": "UK & Ireland"},
]

FRANCHISES = [
    {"franchise_code": "ORTHO", "franchise": "Orthopaedics"},
    {"franchise_code": "MSNT", "franchise": "MedSurg & Neurotechnology"},
]

BUSINESS_UNITS = [
    {"bu_code": "JR", "business_unit": "Joint Replacement", "franchise_code": "ORTHO"},
    {"bu_code": "TE", "business_unit": "Trauma & Extremities", "franchise_code": "ORTHO"},
    {"bu_code": "INST", "business_unit": "Instruments", "franchise_code": "MSNT"},
]

PRODUCTS = [
    {"sku": "TRI-TKA-5510", "description": "Triathlon Total Knee System - primary", "product_line": "Knees",
     "bu_code": "JR", "launch_date": "2005-03-01", "segment": "BASE", "plant": "US-MAH",
     "plant_name": "Mahwah, NJ", "asp": 5200.0},
    {"sku": "INS-HIP-6020", "description": "Insignia Hip Stem - cementless", "product_line": "Hips",
     "bu_code": "JR", "launch_date": "2025-10-01", "segment": "NPI", "plant": "IE-CRK",
     "plant_name": "Cork, Ireland", "asp": 4650.0},
    {"sku": "T2A-FEM-3300", "description": "T2 Alpha Femoral Nailing System", "product_line": "Trauma nails",
     "bu_code": "TE", "launch_date": "2019-05-01", "segment": "BASE", "plant": "DE-SKN",
     "plant_name": "Schoenkirchen, Germany", "asp": 2150.0},
    {"sku": "GAM4-HFN-3400", "description": "Gamma4 Hip Fracture Nailing System", "product_line": "Trauma nails",
     "bu_code": "TE", "launch_date": "2025-06-01", "segment": "NPI", "plant": "DE-SKN",
     "plant_name": "Schoenkirchen, Germany", "asp": 2600.0},
    {"sku": "SYS9-SAG-0910", "description": "System 9 Sagittal Saw handpiece", "product_line": "Power tools",
     "bu_code": "INST", "launch_date": "2017-09-01", "segment": "BASE", "plant": "US-POR",
     "plant_name": "Portage, MI", "asp": 8900.0},
]

#: planning items (market x SKU) with the FY2026 revenue trajectory before calibration (USD)
ITEMS = [
    {"item_id": "US-TRI", "country_code": "US", "sku": "TRI-TKA-5510", "annual": 556_000_000},
    {"item_id": "US-INS", "country_code": "US", "sku": "INS-HIP-6020", "annual": 0},
    {"item_id": "US-T2A", "country_code": "US", "sku": "T2A-FEM-3300", "annual": 307_000_000},
    {"item_id": "US-GAM4", "country_code": "US", "sku": "GAM4-HFN-3400", "annual": 0},
    {"item_id": "US-SYS9", "country_code": "US", "sku": "SYS9-SAG-0910", "annual": 287_000_000},
    {"item_id": "CA-TRI", "country_code": "CA", "sku": "TRI-TKA-5510", "annual": 84_000_000},
    {"item_id": "DE-TRI", "country_code": "DE", "sku": "TRI-TKA-5510", "annual": 158_000_000},
    {"item_id": "GB-SYS9", "country_code": "GB", "sku": "SYS9-SAG-0910", "annual": 133_000_000},
]

#: NPI monthly revenue ramps for FY2026 (USD, before noise)
NPI_RAMP = {
    "US-INS": [2.4, 2.7, 3.0, 3.2, 3.5, 3.7, 3.8, 4.0, 4.3, 4.6, 4.9, 5.4],
    "US-GAM4": [4.0, 4.1, 4.4, 4.5, 4.7, 4.9, 5.0, 5.2, 5.4, 5.7, 5.9, 6.5],
}
#: FY2025 NPI ramps (launch months onwards; zeros before launch)
NPI_RAMP_PY = {
    "US-INS": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0.6, 1.2, 1.9],
    "US-GAM4": [0, 0, 0, 0, 0, 1.1, 1.8, 2.3, 2.7, 3.0, 3.3, 3.8],
}

#: monthly seasonality (sums to 12.00)
SEASON = [0.95, 0.92, 1.05, 0.98, 1.00, 1.02, 0.93, 0.95, 1.00, 1.03, 1.02, 1.15]

#: cost rates by business unit (share of net sales)
VMC_RATE = {"JR": 0.29, "TE": 0.33, "INST": 0.36}
CTS_RATE = {"JR": 0.105, "TE": 0.115, "INST": 0.095}

#: demand-plan submissions (cycle month, last actual month, first/last forecast month)
DEMAND_SUBMISSIONS = [
    {"submission_id": "DP-2026-10", "cycle_month": "2026-10", "cutoff_month": "2026-09",
     "forecast_from": "2026-10", "forecast_to": "2026-12", "submitted_on": "2026-10-06"},
    {"submission_id": "DP-2026-09", "cycle_month": "2026-09", "cutoff_month": "2026-08",
     "forecast_from": "2026-09", "forecast_to": "2026-12", "submitted_on": "2026-09-07"},
    {"submission_id": "DP-2026-08", "cycle_month": "2026-08", "cutoff_month": "2026-07",
     "forecast_from": "2026-08", "forecast_to": "2026-12", "submitted_on": "2026-08-06"},
]

#: business-driven forecast adjustments (market x franchise x BU, no SKU) per submission, USD per month
ADJUSTMENT_CONTEXTS = [
    {"ctx": "US-JR", "country_code": "US", "bu_code": "JR",
     "reason": "ASC site-of-care conversion programme (not yet split to SKU)"},
    {"ctx": "US-INST", "country_code": "US", "bu_code": "INST",
     "reason": "Capital equipment promotion - Q4 hospital budgets"},
    {"ctx": "GB-INST", "country_code": "GB", "bu_code": "INST",
     "reason": "NHS capital funding release (trust-level, no SKU detail)"},
]

#: illustrative targets the synthetic data is calibrated to (mirrors §8.4 and §8.6 of the requirement)
TARGETS = {
    "start_outlook_l1": "1647583212.45",       # starting demand plan (L1 full-year outlook)
    "actualization_l1_l0": "-4712330.18",      # Sep actual vs L1 Sep plan (incl. adjustments)
    "base_revision_l1_l0": "-8983402.61",
    "npi_revision_l1_l0": "214577.91",
    "q4_medsurg_l0_without_adj": "109738415.27",
    "q4_medsurg_l0_adjustments": "6891204.66",
}

KPI_TARGETS = {"forecast_accuracy": 0.85, "forecast_bias_abs": 0.05, "nrp_accuracy": 0.90}


def month_index(month: str) -> int:
    return int(month[5:7])


def quarter_of(month: str) -> str:
    return f"Q{(month_index(month) - 1) // 3 + 1}"


def months_between(first: str, last: str) -> list[str]:
    """Inclusive list of YYYY-MM months between first and last (same or later year)."""
    y, m = int(first[:4]), int(first[5:7])
    out = []
    while f"{y}-{m:02d}" <= last:
        out.append(f"{y}-{m:02d}")
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


def prev_month(month: str) -> str:
    y, m = int(month[:4]), int(month[5:7])
    return f"{y - 1}-12" if m == 1 else f"{y}-{m - 1:02d}"


def geo(country_code: str) -> dict:
    return next(g for g in GEOGRAPHY if g["country_code"] == country_code)


def bu(bu_code: str) -> dict:
    return next(b for b in BUSINESS_UNITS if b["bu_code"] == bu_code)


def franchise(franchise_code: str) -> dict:
    return next(f for f in FRANCHISES if f["franchise_code"] == franchise_code)


def product(sku: str) -> dict:
    return next(p for p in PRODUCTS if p["sku"] == sku)


def item(item_id: str) -> dict:
    return next(i for i in ITEMS if i["item_id"] == item_id)


def item_bu(item_id: str) -> str:
    return product(item(item_id)["sku"])["bu_code"]


def item_segment(item_id: str) -> str:
    return product(item(item_id)["sku"])["segment"]


#: finance reporting grain (country x BU) present in the business
FIN_COMBOS = sorted({(i["country_code"], item_bu(i["item_id"])) for i in ITEMS},
                    key=lambda c: ([g["country_code"] for g in GEOGRAPHY].index(c[0]),
                                   [b["bu_code"] for b in BUSINESS_UNITS].index(c[1])))
