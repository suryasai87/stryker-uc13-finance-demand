"""``GET /api/data-model``: the payload behind the ER explorer (Architecture -> Domains -> Entities -> Columns).

Tables, columns and comments come from the specs the DDL is generated from (UC COMMENTs and Postgres COMMENTs are
the same text); row counts are live (UC count query, Lakebase counts). Domains are declared (every table in exactly
one), relationships are declared logical FKs validated against the specs, primary keys are declared, and the
architecture places the systems of record OUTSIDE the Databricks boundary ("referenced, never copied" for the
operational systems the pipeline reads extracts from)."""
from __future__ import annotations

from .lakebase_schema import LB_TABLES
from .schema_spec import DOMAINS, RELATIONSHIPS, TABLES

LB_RELATIONSHIPS = [
    ("validation_issue.submission_id", "submission.submission_id", "submission"),
    ("validation_check.submission_id", "submission.submission_id", "submission"),
    ("submission_event.submission_id", "submission.submission_id", "submission"),
    ("publish_run.submission_id", "submission.submission_id", "submission"),
    ("validation_issue.mapping_id", "mapping_entry.mapping_id", "routed proposal"),
    ("mapping_change.mapping_id", "mapping_entry.mapping_id", "history"),
    ("role_audit.user_email", "app_user_role.user_email", "user"),
]
CROSS_RELATIONSHIPS = [  # Lakebase -> UC (logical, reconciled by the app)
    ("publish_run.run_id", "gold.ops_publish_runs.publish_run_id", "reconciled from"),
    ("submission.submission_id", "bronze.bronze_finance_workbook_rows.submission_id", "landed as"),
]


def uc_table_id(name: str) -> str:
    t = next(x for x in TABLES if x["name"] == name)
    return f"{t['layer']}.{name}"


def validate_relationships(pg_schema: str) -> list[str]:
    """Return problems (empty = every declared endpoint table and column exists)."""
    cols = {f"{t['layer']}.{t['name']}": {c[0] for c in t["columns"]} for t in TABLES}
    cols.update({f"{pg_schema}.{t['name']}": {c[0] for c in t["columns"]} for t in LB_TABLES})
    problems = []
    for a, b, _l in _all_relationships(pg_schema):
        for end in (a, b):
            tbl, col = end.rsplit(".", 1)
            if tbl not in cols:
                problems.append(f"unknown table {tbl}")
            elif col not in cols[tbl]:
                problems.append(f"unknown column {end}")
    return problems


def _all_relationships(pg_schema: str):
    out = []
    for a, b, l in RELATIONSHIPS:
        out.append((f"{uc_table_id(a.split('.')[0])}.{a.split('.')[1]}", f"{uc_table_id(b.split('.')[0])}.{b.split('.')[1]}", l))
    for a, b, l in LB_RELATIONSHIPS:
        out.append((f"{pg_schema}.{a}", f"{pg_schema}.{b}", l))
    for a, b, l in CROSS_RELATIONSHIPS:
        out.append((f"{pg_schema}.{a}", b, l))
    return out


def build(cfg, uc_counts: dict[str, int] | None, lb_counts: dict[str, int] | None) -> dict:
    uc_counts, lb_counts = uc_counts or {}, lb_counts or {}
    schemas = []
    for layer, comment in (("bronze", "Bronze: source extracts and validated finance packs as landed, in source naming"),
                           ("silver", "Silver: conformed through the approved central mapping repository"),
                           ("gold", "Gold: decision-ready analytics rebuilt by each successful publish; DQ results and publish runs")):
        tables = []
        for t in TABLES:
            if t["layer"] != layer:
                continue
            tables.append({"table": f"{layer}.{t['name']}", "name": t["name"], "full_name": cfg.fq(t["name"]).replace("`", ""), "layer": layer,
                           "comment": t["comment"], "row_count": uc_counts.get(t["name"]), "domain": t["domain"],
                           "primary_key": t["pk"], "primary_key_source": "declared",
                           "columns": [{"name": n, "type": ty, "comment": c} for n, ty, c in t["columns"]]})
        schemas.append({"name": layer, "layer": layer, "full_name": f"{cfg.catalog}.{cfg.schema}", "comment": comment, "tables": tables})
    lb = {"schema": cfg.pg_schema, "tier": "Lakebase Autoscaling (projects/stryker-demo, branch production)", "tables": [
        {"name": t["name"], "primary_key": t["pk"], "domain": t["domain"], "comment": t["comment"], "row_count": lb_counts.get(t["name"]),
         "columns": [{"name": n, "type": ty, "nullable": n not in t["pk"], "comment": c} for n, ty, c in t["columns"]]} for t in LB_TABLES]}
    domains = []
    for d in DOMAINS:
        ids = [f"{t['layer']}.{t['name']}" for t in TABLES if t["domain"] == d["id"]] + \
              [f"{cfg.pg_schema}.{t['name']}" for t in LB_TABLES if t["domain"] == d["id"]]
        if ids:
            domains.append({"id": d["id"], "name": d["name"], "summary": d["summary"], "tables": ids})
    rels = [{"id": f"rel-{k + 1}", "from": a, "to": b, "label": l, "kind": "logical"} for k, (a, b, l) in enumerate(_all_relationships(cfg.pg_schema))]
    return {"catalog": cfg.catalog, "schema": cfg.schema, "schemas": schemas, "lakebase": lb, "domains": domains, "relationships": rels,
            "primary_keys": {t["name"]: t["pk"] for t in TABLES}, "architecture": architecture(cfg, uc_counts, lb_counts),
            "relationship_problems": validate_relationships(cfg.pg_schema)}


def architecture(cfg, uc_counts, lb_counts) -> dict:
    def n_layer(layer):
        names = [t["name"] for t in TABLES if t["layer"] == layer]
        rows = [uc_counts.get(x) for x in names]
        return len(names), (sum(rows) if all(r is not None for r in rows) else None)
    bt, br = n_layer("bronze")
    st, sr = n_layer("silver")
    gt, gr = n_layer("gold")
    lrows = list(lb_counts.values())
    ext = [
        ("finance", "Finance packs", "Excel workbooks", "Monthly Actuals / Budget / Projection workbooks uploaded by Finance (originals retained in the UC volume)",
         ["bronze.bronze_finance_workbook_rows"]),
        ("sap_ecc", "SAP ECC", "ERP", "Actual sales, inventory and backorders (extracts landed in bronze; ERP referenced, never copied back)",
         ["bronze.bronze_sales_fy2026", "bronze.bronze_sales_fy2025", "bronze.bronze_inventory", "bronze.bronze_backorders"]),
        ("sap_ibp", "SAP IBP", "Demand planning", "L0/L1/L2 consensus plans, adjustments and planning performance",
         ["bronze.bronze_demand_plan", "bronze.bronze_forecast_adjustments", "bronze.bronze_planning_performance"]),
        ("anaplan", "Anaplan", "Financial planning", "Approved budget with monthly phasing and the LRFP", ["bronze.bronze_budget", "bronze.bronze_lrfp"]),
        ("mdg", "SAP MDG + NPI tracker", "Master data", "Product hierarchy, NPI register", ["bronze.bronze_product_master", "bronze.bronze_npi_register"]),
        ("controllership", "Controllership", "E&O reserve review", "Excess & obsolete exposure and provisions", ["bronze.bronze_eo_inventory"]),
    ]
    nodes = [{"id": i, "label": l, "vendor": v, "kind": "external", "zone": "outside", "col": 0, "row": k, "summary": s, "targets": tg,
              "facts": [{"label": "Lands in", "value": f"{len(tg)} bronze table(s)"}]} for k, (i, l, v, s, tg) in enumerate(ext)]
    nodes += [
        {"id": "volume", "label": "UC Volume", "sub": "originals + values-only", "kind": "store", "zone": "inside", "col": 1, "row": 0, "products": ["unity-catalog"],
         "summary": "Every submitted workbook is retained as received; the cleansed values-only copy and the publish manifest sit next to it.",
         "facts": [{"label": "Volume", "value": cfg.volume}]},
        {"id": "uc_bronze", "label": "Bronze", "sub": "as landed", "kind": "layer", "zone": "inside", "col": 1, "row": 1, "lane": "bronze",
         "products": ["unity-catalog", "delta-lake"], "summary": "Source extracts in source naming, plus validated finance pack rows.", "tables": bt, "rows": br},
        {"id": "uc_silver", "label": "Silver", "sub": "conformed", "kind": "layer", "zone": "inside", "col": 2, "row": 1, "lane": "silver",
         "products": ["unity-catalog", "delta-lake"], "summary": "Conformed through the approved mapping repository; finance actuals MERGEd per published period.",
         "tables": st, "rows": sr},
        {"id": "uc_gold", "label": "Gold", "sub": "analytics + DQ", "kind": "layer", "zone": "inside", "col": 3, "row": 1, "lane": "gold",
         "products": ["unity-catalog", "delta-lake"], "summary": "Rebuilt only when every critical DQ / reconciliation check passes.", "tables": gt, "rows": gr},
        {"id": "job", "label": "Publish job", "sub": "serverless", "kind": "service", "zone": "inside", "col": 2, "row": 0, "products": ["databricks"],
         "summary": "land -> conform / build / check -> record; idempotent, last good data retained on failure."},
        {"id": "lakebase", "label": "Lakebase", "sub": cfg.pg_schema, "kind": "store", "zone": "inside", "col": 2, "row": 2, "lane": "lakebase",
         "products": ["lakebase"], "summary": "Submissions, validation results, exceptions, mapping repository + approvals, outbox, roles, audit.",
         "tables": len(LB_TABLES), "rows": sum(lrows) if lrows and all(r is not None for r in lrows) else None},
        {"id": "app", "label": "UC-13 app", "sub": "Databricks App", "kind": "consumer", "zone": "inside", "col": 3, "row": 2, "products": ["databricks-apps"],
         "summary": "Finance submission, validation & exceptions, mapping approvals, analytics, DQ, monitoring and audit."},
    ]
    edges = [
        {"from": "finance", "to": "volume", "label": "upload (original retained)"},
        {"from": "volume", "to": "uc_bronze", "label": "validated pack landed"},
        {"from": "sap_ecc", "to": "uc_bronze", "label": "extract (referenced, never copied back)"},
        {"from": "sap_ibp", "to": "uc_bronze", "label": "extract"}, {"from": "anaplan", "to": "uc_bronze", "label": "extract"},
        {"from": "mdg", "to": "uc_bronze", "label": "extract"}, {"from": "controllership", "to": "uc_bronze", "label": "extract"},
        {"from": "uc_bronze", "to": "uc_silver", "label": "approved mappings"}, {"from": "uc_silver", "to": "uc_gold", "label": "§9 calculations + §10 checks"},
        {"from": "job", "to": "uc_gold", "label": "publishes"}, {"from": "lakebase", "to": "job", "label": "manifest + mapping snapshot"},
        {"from": "uc_gold", "to": "app", "label": "governed reads"}, {"from": "app", "to": "lakebase", "label": "workflow state"},
    ]
    return {"title": "UC-13 data model: architecture to columns", "boundary": "Databricks (fevm-serverless-stable)", "nodes": nodes,
            "edges": [{"id": f"arch-{k + 1}", **e, "kind": "flow"} for k, e in enumerate(edges)]}
