"""'Where it runs' deep links, built at request time from ``DATABRICKS_HOST`` + the bundle-injected env (never
hard-coded). A failed lookup drops that item; no host -> names without links."""
from __future__ import annotations

import logging

log = logging.getLogger("uc13.links")


def resources(cfg, wc=None) -> dict:
    host = (cfg.host or "").rstrip("/")
    if host and not host.startswith("http"):
        host = "https://" + host

    def url(path):
        return f"{host}{path}" if host else None

    project_id = cfg.lakebase_project.split("/")[-1]
    project_uid = None
    if wc is not None:
        try:
            p = wc().postgres.get_project(name=cfg.lakebase_project)
            project_uid = getattr(p, "uid", None)
        except Exception as e:  # lookup failure: keep the name-based link
            log.info("project lookup skipped: %s", e)
    branch_id = cfg.lakebase_branch.split("/")[-1]
    groups = [
        {"title": "Databricks App", "items": [{"label": "App", "value": cfg.app_name, "url": url(f"/apps/{cfg.app_name}")}]},
        {"title": "Unity Catalog", "items": [
            {"label": "Schema", "value": f"{cfg.catalog}.{cfg.schema}", "url": url(f"/explore/data/{cfg.catalog}/{cfg.schema}")},
            {"label": "Submissions volume", "value": cfg.volume, "url": url(f"/explore/data/volumes/{cfg.catalog}/{cfg.schema}/{cfg.volume}")},
            {"label": "Gold: forecast decomposition", "value": "gold_forecast_decomposition",
             "url": url(f"/explore/data/{cfg.catalog}/{cfg.schema}/gold_forecast_decomposition")},
        ]},
        {"title": "Lakebase", "items": [
            {"label": "Project", "value": project_id, "url": url(f"/lakebase/projects/{project_uid or project_id}")},
            {"label": "Branch / endpoint", "value": f"{branch_id} / {cfg.lakebase_endpoint.split('/')[-1]}",
             "url": url(f"/lakebase/projects/{project_uid or project_id}/branches/{branch_id}") if project_uid else None},
            {"label": "Database / schema", "value": f"{cfg.pg_database} / {cfg.pg_schema}", "url": None},
        ]},
        {"title": "Jobs & compute", "items": [
            {"label": "Publish job", "value": f"{cfg.app_name}-publish", "url": url(f"/jobs/{cfg.publish_job_id}") if cfg.publish_job_id else None},
            {"label": "SQL warehouse", "value": cfg.warehouse_id or "-", "url": url(f"/sql/warehouses/{cfg.warehouse_id}") if cfg.warehouse_id else None},
        ]},
        {"title": "Genie", "items": [{"label": "Genie space", "value": "not used: analytics are governed app pages over gold", "url": None}]},
    ]
    for g in groups:
        g["items"] = [i for i in g["items"] if i.get("value")]
    return {"host": host or None, "groups": [g for g in groups if g["items"]],
            "note": "Links open in a new tab and use your own workspace permissions."}
