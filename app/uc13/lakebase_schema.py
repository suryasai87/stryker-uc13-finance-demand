"""Lakebase (Postgres) schema owned by the app's service principal: the operational system of record for the
submission workflow, validation results and exceptions, the central mapping repository and its approvals, the
notification outbox, the dataset registry, roles and the audit log. Every table and column carries a COMMENT
(the ER explorer's descriptions)."""
from __future__ import annotations

T, TZ, I, B, BOOL, J, N = "text", "timestamptz", "integer", "bigint", "boolean", "jsonb", "numeric(6,2)"

LB_TABLES: list[dict] = [
    {"name": "app_user_role", "domain": "audit", "pk": ["user_email", "role"],
     "comment": "Role assignments (FINANCE_SUBMITTER, MAPPING_OWNER, DEMAND_PLANNER, REPORTING_ADMIN) granted in-app.",
     "columns": [("user_email", T, "User identity (X-Forwarded-Email)"), ("role", T, "Role code"),
                 ("granted_by", T, "Who granted it (or bootstrap)"), ("granted_at", TZ, "When")]},
    {"name": "role_audit", "domain": "audit", "pk": ["audit_id"], "serial": "audit_id",
     "comment": "Every role grant / revoke / bootstrap, append-only.",
     "columns": [("audit_id", B, "Id"), ("at", TZ, "When"), ("actor", T, "Who acted"), ("action", T, "GRANT, REVOKE or BOOTSTRAP"),
                 ("user_email", T, "Affected user"), ("role", T, "Role"), ("reason", T, "Reason")]},
    {"name": "submission", "domain": "ops", "pk": ["submission_id"],
     "comment": "Finance file submissions (§5.1): period, category, scope, file, submitter, timestamp, version, status and per-stage status.",
     "columns": [("submission_id", T, "FIN-<period>-V<version>"), ("reporting_period", T, "Reporting month YYYY-MM"),
                 ("category", T, "Financial data category"), ("scope", T, "Applicable business scope"), ("file_name", T, "Submitted file name"),
                 ("submitted_by", T, "Submitter identity"), ("submitted_at", TZ, "Submission date and time"), ("version", I, "File version for the period"),
                 ("status", T, "RECEIVED, VALIDATION_FAILED, VALIDATED, PUBLISHING, PUBLISHED, PUBLISH_FAILED, SUPERSEDED"),
                 ("checksum", T, "SHA-256 of the original file (duplicate detection)"), ("file_size", I, "Bytes"),
                 ("original_path", T, "Original workbook in the UC volume (retained for audit)"), ("cleansed_path", T, "Values-only copy in the UC volume"),
                 ("manifest_path", T, "Publish manifest in the UC volume"), ("supersedes", T, "Earlier version this one replaces"),
                 ("superseded_by", T, "Later version that replaced this one"), ("cleansing_status", T, "Values-only cleansing stage status"),
                 ("format_status", T, "File structure / format validation stage status"), ("mapping_status", T, "Mapping validation stage status"),
                 ("dq_status", T, "Data quality / reconciliation stage status (publish job)"), ("publish_status", T, "Downstream processing status"),
                 ("job_run_id", T, "Latest publish job run id"), ("blocking_issues", I, "Open blocking issues"), ("total_issues", I, "Issues found"),
                 ("cleansing_report", J, "Per-worksheet cleansing report (formulas converted, errors, blank rules, checksums)"),
                 ("notes", T, "Submitter notes"), ("updated_at", TZ, "Last change")]},
    {"name": "submission_event", "domain": "ops", "pk": ["event_id"], "serial": "event_id",
     "comment": "Processing record: every stage transition of every submission (traceability from upload to publication).",
     "columns": [("event_id", B, "Id"), ("submission_id", T, "Submission"), ("at", TZ, "When"), ("stage", T, "RECEIVED, CLEANSING, FORMAT, MAPPING, PUBLISH, DQ, NOTIFY"),
                 ("status", T, "Stage outcome"), ("actor", T, "User or system"), ("detail", T, "Detail")]},
    {"name": "validation_check", "domain": "ops", "pk": ["submission_id", "check_code"],
     "comment": "Result of every §5.3 validation (plus mapping and tie-out) for each submission's latest validation.",
     "columns": [("submission_id", T, "Submission"), ("check_code", T, "Check code"), ("check_name", T, "Validation"),
                 ("requirement", T, "Business requirement"), ("status", T, "PASS, WARN, FAIL or SKIPPED"), ("detail", T, "Detail"),
                 ("issue_count", I, "Issues raised"), ("checked_at", TZ, "When")]},
    {"name": "validation_issue", "domain": "ops", "pk": ["issue_id"], "serial": "issue_id",
     "comment": "Exception report rows (§5.5): worksheet, column / measure, expected vs received, severity, recommended action, status.",
     "columns": [("issue_id", B, "Id"), ("submission_id", T, "Submission"), ("check_code", T, "Check that raised it"), ("worksheet", T, "Affected worksheet"),
                 ("column_name", T, "Affected column or measure"), ("cell_refs", T, "Affected cells"), ("issue_type", T, "Issue identified"),
                 ("description", T, "Description"), ("expected", T, "Expected format or mapping"), ("received", T, "Actual value or structure received"),
                 ("severity", T, "CRITICAL, HIGH, MEDIUM, LOW, INFO"), ("blocking", BOOL, "Blocks publishing (CRITICAL / HIGH)"),
                 ("recommended_action", T, "Recommended corrective action"), ("mapping_type", T, "Mapping type when mapping-related"),
                 ("mapping_id", B, "Mapping proposal routed to the owner"), ("status", T, "OPEN, RESOLVED, WAIVED, SUPERSEDED"),
                 ("resolved_by", T, "Who resolved / waived"), ("resolved_at", TZ, "When"), ("resolution_note", T, "Reason / note"), ("created_at", TZ, "Raised at")]},
    {"name": "mapping_entry", "domain": "governance", "pk": ["mapping_id"], "serial": "mapping_id",
     "comment": "Central business mapping repository (§5.4): headers, measures, worksheets (A/B/P), region, country, market, franchise, BU, product, Base/NPI, with aliases and approval status.",
     "unique": [("uq_mapping_live", "(mapping_type, source_key) WHERE status IN ('APPROVED','PENDING')")],
     "columns": [("mapping_id", B, "Id"), ("mapping_type", T, "Mapping type"), ("source_value", T, "Source value / alias as received"),
                 ("source_key", T, "Normalised source value (case / whitespace insensitive)"), ("canonical_value", T, "Approved canonical value"),
                 ("canonical_code", T, "Canonical code"), ("parent_code", T, "Parent in the hierarchy"), ("attributes", J, "Extra attributes (measure, data type)"),
                 ("is_canonical", BOOL, "Row is the canonical value itself"), ("source_system", T, "Naming convention origin"),
                 ("status", T, "APPROVED, PENDING, REJECTED, RETIRED"), ("owner_role", T, "Approving role"), ("proposed_by", T, "Proposer (user or validation engine)"),
                 ("proposed_at", TZ, "Proposed at"), ("decided_by", T, "Approver"), ("decided_at", TZ, "Decided at"), ("decision_reason", T, "Reason"),
                 ("origin_submission_id", T, "Submission that surfaced the value"), ("confidence", N, "Suggestion confidence 0-1"),
                 ("version", I, "Optimistic-concurrency version"), ("updated_at", TZ, "Last change")]},
    {"name": "mapping_change", "domain": "governance", "pk": ["change_id"], "serial": "change_id",
     "comment": "Change history of every mapping proposal, approval, override, rejection, edit and retirement (before / after).",
     "columns": [("change_id", B, "Id"), ("mapping_id", B, "Mapping entry"), ("at", TZ, "When"), ("actor", T, "Who"),
                 ("action", T, "SEED, PROPOSE, APPROVE, OVERRIDE, REJECT, CREATE, RETIRE"), ("before", J, "Entry before"), ("after", J, "Entry after"), ("reason", T, "Reason")]},
    {"name": "notification_outbox", "domain": "audit", "pk": ["message_id"], "serial": "message_id",
     "unique": [("uq_outbox_dedupe", "(dedupe_key)")],
     "comment": "Notification outbox: exception feedback, approval requests, completion / failure and SLA reminders; email / Teams adapters or SIMULATED.",
     "columns": [("message_id", B, "Id"), ("dedupe_key", T, "Idempotency key (no duplicate notifications)"), ("created_at", TZ, "Queued at"),
                 ("channel", T, "EMAIL or TEAMS"), ("audience", T, "Role or person addressed"), ("recipients", T, "Resolved recipients"),
                 ("subject", T, "Subject"), ("body", T, "Plain-text body"), ("payload", J, "Structured content (exception table, links)"),
                 ("severity", T, "INFO, WARNING, ACTION, CRITICAL"), ("related_type", T, "submission, mapping, publish_run"), ("related_id", T, "Related id"),
                 ("status", T, "PENDING, SENT, SIMULATED, FAILED"), ("attempts", I, "Delivery attempts"), ("sent_at", TZ, "Delivered / simulated at"),
                 ("last_error", T, "Last delivery error"), ("rule", T, "Rule that produced it")]},
    {"name": "audit_log", "domain": "audit", "pk": ["audit_id"], "serial": "audit_id",
     "comment": "Audit trail of every write made through the app (actor, effective role, action, entity, detail).",
     "columns": [("audit_id", B, "Id"), ("at", TZ, "When"), ("actor", T, "Identity"), ("effective_role", T, "Role in effect (view-as aware)"),
                 ("action", T, "Action"), ("entity_type", T, "Entity type"), ("entity_id", T, "Entity id"), ("detail", J, "Detail")]},
    {"name": "dataset_registry", "domain": "audit", "pk": ["dataset_id"],
     "comment": "Source dataset registry (§4): owner role, source system, frequency, grain, UC table, freshness SLA and owner certification.",
     "columns": [("dataset_id", T, "Dataset id"), ("name", T, "Dataset"), ("description", T, "Business description"), ("owner_role", T, "Owning role"),
                 ("source_system", T, "Source system"), ("frequency", T, "Submission frequency"), ("grain", T, "Grain"), ("uc_table", T, "Bronze table"),
                 ("freshness_sla_days", I, "Allowed lag in months after period close"), ("certified_period", T, "Period certified by the owner"),
                 ("certified_by", T, "Certifier"), ("certified_at", TZ, "Certified at")]},
    {"name": "publish_run", "domain": "ops", "pk": ["run_id"],
     "comment": "Publish job runs triggered by the app (status reconciled from the Jobs API and ops_publish_runs).",
     "columns": [("run_id", T, "Job run id"), ("submission_id", T, "Submission"), ("period", T, "Finance period"), ("mode", T, "publish or rollback"),
                 ("status", T, "RUNNING, SUCCEEDED, FAILED"), ("triggered_by", T, "Who / what triggered it"), ("triggered_at", TZ, "When"),
                 ("finished_at", TZ, "Finished"), ("message", T, "Outcome"), ("checks_passed", I, "DQ passed"), ("checks_failed", I, "DQ failed"),
                 ("checks_warned", I, "DQ warnings"), ("retry_of", T, "Earlier run this retries"), ("run_page_url", T, "Job run page")]},
]
LB_BY_NAME = {t["name"]: t for t in LB_TABLES}
JSON_COLUMNS = {t["name"]: {c for c, ty, _ in t["columns"] if ty == J} for t in LB_TABLES}


def ddl_statements(schema: str) -> list[str]:
    out = [f'CREATE SCHEMA IF NOT EXISTS "{schema}"']
    for t in LB_TABLES:
        cols = []
        for c, ty, _ in t["columns"]:
            if c == t.get("serial"):
                cols.append(f'"{c}" bigint GENERATED BY DEFAULT AS IDENTITY')
            else:
                cols.append(f'"{c}" {ty}')
        pk = ", ".join(f'"{c}"' for c in t["pk"])
        out.append(f'CREATE TABLE IF NOT EXISTS "{schema}"."{t["name"]}" ({", ".join(cols)}, PRIMARY KEY ({pk}))')
        for name, expr in t.get("unique", []):
            out.append(f'CREATE UNIQUE INDEX IF NOT EXISTS {name} ON "{schema}"."{t["name"]}" {expr}')
        out.append(f'COMMENT ON TABLE "{schema}"."{t["name"]}" IS ' + _q(t["comment"]))
        for c, _ty, cm in t["columns"]:
            out.append(f'COMMENT ON COLUMN "{schema}"."{t["name"]}"."{c}" IS ' + _q(cm))
    out.append(f'CREATE INDEX IF NOT EXISTS ix_issue_sub ON "{schema}"."validation_issue" (submission_id, status)')
    out.append(f'CREATE INDEX IF NOT EXISTS ix_event_sub ON "{schema}"."submission_event" (submission_id)')
    return out


def _q(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"
