"""Runtime configuration from the environment (bundle-injected on Databricks Apps; profile-based locally)."""
from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Config:
    app_name: str = os.getenv("APP_NAME", "stryker-uc13-finance-demand")
    catalog: str = os.getenv("UC_CATALOG", "serverless_stable_bico5u_catalog")
    schema: str = os.getenv("UC_SCHEMA", "stryker_uc13_finance_demand")
    volume: str = os.getenv("UC_VOLUME", "stryker_uc13_finance_demand_files")
    warehouse_id: str = os.getenv("WAREHOUSE_ID", "")
    publish_job_id: str = os.getenv("PUBLISH_JOB_ID", "")
    lakebase_project: str = os.getenv("LAKEBASE_PROJECT", "projects/stryker-demo")
    lakebase_branch: str = os.getenv("LAKEBASE_BRANCH", "projects/stryker-demo/branches/production")
    lakebase_endpoint: str = os.getenv("LAKEBASE_ENDPOINT", "projects/stryker-demo/branches/production/endpoints/primary")
    pg_database: str = os.getenv("PG_DATABASE", "databricks_postgres")
    pg_schema: str = os.getenv("PG_SCHEMA", "stryker_uc13_finance_demand")
    profile: str | None = os.getenv("DATABRICKS_PROFILE") or None     # local only; unset on Apps
    host: str = os.getenv("DATABRICKS_HOST", "")
    bootstrap_admins: str = os.getenv("BOOTSTRAP_ADMINS", "")
    local_user: str = os.getenv("LOCAL_DEV_USER", "")
    smtp_host: str = os.getenv("SMTP_HOST", "")
    smtp_port: int = int(os.getenv("SMTP_PORT", "587") or 587)
    smtp_user: str = os.getenv("SMTP_USER", "")
    smtp_password: str = os.getenv("SMTP_PASSWORD", "")
    smtp_from: str = os.getenv("SMTP_FROM", "uc13-finance-platform@noreply.local")
    teams_webhook_url: str = os.getenv("TEAMS_WEBHOOK_URL", "")
    background: bool = os.getenv("UC13_BACKGROUND", "1") == "1"

    @property
    def fq_schema(self) -> str:
        return f"`{self.catalog}`.`{self.schema}`"

    def fq(self, table: str) -> str:
        return f"`{self.catalog}`.`{self.schema}`.`{table}`"

    @property
    def volume_root(self) -> str:
        return f"/Volumes/{self.catalog}/{self.schema}/{self.volume}"

    def submission_dir(self, period: str, submission_id: str) -> str:
        return f"{self.volume_root}/submissions/{period}/{submission_id}"

    def original_path(self, period: str, submission_id: str, filename: str) -> str:
        return f"{self.submission_dir(period, submission_id)}/original/{filename}"

    def cleansed_path(self, period: str, submission_id: str, filename: str) -> str:
        stem = filename.rsplit(".", 1)[0]
        return f"{self.submission_dir(period, submission_id)}/cleansed/{stem}__values_only.xlsx"

    def manifest_path(self, period: str, submission_id: str, tag: str = "publish") -> str:
        return f"{self.submission_dir(period, submission_id)}/manifest_{tag}.json"

    @property
    def baseline_manifest(self) -> str:
        return f"{self.volume_root}/manifests/baseline.json"


def submission_id(period: str, version: int) -> str:
    return f"FIN-{period}-V{version}"


#: seeded history (the files ship in app/samples and are uploaded to the volume by scripts/setup_uc.py)
HISTORY = [
    {"submission_id": "FIN-2026-07-V1", "period": "2026-07", "version": 1, "file": "FY26_P07_Finance_Pack_v1.xlsx",
     "status": "PUBLISHED", "days_ago": 38},
    {"submission_id": "FIN-2026-08-V1", "period": "2026-08", "version": 1, "file": "FY26_P08_Finance_Pack_v1.xlsx",
     "status": "SUPERSEDED", "days_ago": 6},
    {"submission_id": "FIN-2026-08-V2", "period": "2026-08", "version": 2, "file": "FY26_P08_Finance_Pack_v2.xlsx",
     "status": "PUBLISHED", "days_ago": 5},
]
