"""Workflow services (writes go to Lakebase and fail loudly; the HTTP layer maps exceptions to 400/403/409/503).

Submission lifecycle (§5, §11, §13):
  RECEIVED -> (cleanse + validate) -> VALIDATION_FAILED (exception report + feedback) | VALIDATED -> PUBLISHING
  -> PUBLISHED | PUBLISH_FAILED;  an earlier unpublished version becomes SUPERSEDED when a new version arrives,
  and its open issues are RESOLVED (if the new version passes) or SUPERSEDED.
Mapping governance (§5.4): the validator proposes, the mapping owner approves / overrides / rejects with a reason,
every change is in mapping_change.
"""
from __future__ import annotations

import csv
import io
import json
import logging
import re
from datetime import timedelta

from . import mapping as M
from . import reference as R
from . import workbook as W
from .config import HISTORY, Config, submission_id
from .lakebase_seed import mapping_rows, seed
from .notify import Notifier, issue_table_text
from .platform import PlatformUnavailable
from .roles import ADMIN, ROLES, Forbidden, Identity, require
from .store import Conflict, StoreUnavailable, jsonable, now

log = logging.getLogger("uc13.services")
MAX_BYTES = 15 * 1024 * 1024
CHECK_RETENTION = 6   # submissions whose per-check validation rows are kept (100-row demo cap)
SEED_IDS = {h["submission_id"] for h in HISTORY}


class BadRequest(ValueError):
    pass


class NotFound(LookupError):
    pass


class Services:
    def __init__(self, cfg: Config, store, files, jobs, warehouse, app_url: str = ""):
        self.cfg, self.store, self.files, self.jobs, self.uc = cfg, store, files, jobs, warehouse
        self.app_url = app_url
        self.notifier = Notifier(store, cfg, app_url)

    # ── helpers ───────────────────────────────────────────────────────────────────────────────
    def audit(self, ident: Identity | None, action: str, etype: str, eid: str, detail: dict | None = None, st=None):
        (st or self.store).insert("audit_log", {"at": now(), "actor": ident.email if ident else "system",
                                                "effective_role": ident.effective_role if ident else "SYSTEM", "action": action,
                                                "entity_type": etype, "entity_id": str(eid), "detail": jsonable(detail or {})})

    def event(self, sid: str, stage: str, status: str, actor: str, detail: str, st=None):
        (st or self.store).insert("submission_event", {"submission_id": sid, "at": now(), "stage": stage, "status": status,
                                                       "actor": actor, "detail": detail[:1000]})

    def get_submission(self, sid: str) -> dict:
        rows = self.store.select("submission", {"submission_id": sid})
        if not rows:
            raise NotFound(f"submission {sid} not found")
        return rows[0]

    def live_mappings(self) -> list[dict]:
        return self.store.select("mapping_entry", {"status": ("in", ["APPROVED", "PENDING"])})

    # ── roles ─────────────────────────────────────────────────────────────────────────────────
    def bootstrap_admins(self) -> set[str]:
        return {x.strip().lower() for x in (self.cfg.bootstrap_admins or "").split(",") if x.strip() and x.strip().lower() != "none"}

    def identity(self, email: str, view_as: str | None = None, creator: str | None = None) -> Identity:
        email = (email or "").strip().lower()
        roles = set()
        try:
            roles = {r["role"] for r in self.store.select("app_user_role", {"user_email": email})}
        except StoreUnavailable:
            pass
        boot = bool(email) and (email in self.bootstrap_admins() or bool(creator and email == creator.lower()))
        if boot and ADMIN not in roles:
            try:
                ins = self.store.insert("app_user_role", {"user_email": email, "role": ADMIN, "granted_by": "bootstrap", "granted_at": now()},
                                        ignore_conflict_on=("user_email", "role"))
                if ins:
                    self.store.insert("role_audit", {"at": now(), "actor": "system", "action": "BOOTSTRAP", "user_email": email,
                                                     "role": ADMIN, "reason": "Deployer / app creator becomes the bootstrap admin"})
                roles.add(ADMIN)
            except (StoreUnavailable, Conflict):
                pass
        va = view_as if view_as in ROLES else None
        return Identity(email=email or "anonymous", roles=roles, bootstrap=boot, view_as=va)

    def list_roles(self) -> list[dict]:
        rows = self.store.select("app_user_role", order_by=["user_email", "role"])
        return rows

    def grant_role(self, ident: Identity, email: str, role: str, reason: str = "") -> dict:
        require(ident, "manage_roles")
        email = (email or "").strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            raise BadRequest("a valid user e-mail is required")
        if role not in ROLES:
            raise BadRequest(f"unknown role {role}")
        with self.store.tx() as tx:
            ins = tx.insert("app_user_role", {"user_email": email, "role": role, "granted_by": ident.email, "granted_at": now()},
                            ignore_conflict_on=("user_email", "role"))
            if not ins:
                raise Conflict(f"{email} already has {role}")
            tx.insert("role_audit", {"at": now(), "actor": ident.email, "action": "GRANT", "user_email": email, "role": role, "reason": reason})
            self.audit(ident, "ROLE_GRANT", "user", email, {"role": role, "reason": reason}, tx)
        return ins

    def revoke_role(self, ident: Identity, email: str, role: str, reason: str = ""):
        require(ident, "manage_roles")
        email = email.strip().lower()
        with self.store.tx() as tx:
            if role == ADMIN:
                admins = {r["user_email"] for r in tx.select("app_user_role", {"role": ADMIN})} | self.bootstrap_admins()
                if admins - {email} == set():
                    raise Conflict("last-admin guard: at least one Reporting / Admin must remain")
                if email in self.bootstrap_admins():
                    raise Conflict("bootstrap admins are set at deploy time (BOOTSTRAP_ADMINS) and cannot be revoked in-app")
            n = tx.delete("app_user_role", {"user_email": email, "role": role})
            if not n:
                raise NotFound(f"{email} does not have {role}")
            tx.insert("role_audit", {"at": now(), "actor": ident.email, "action": "REVOKE", "user_email": email, "role": role, "reason": reason})
            self.audit(ident, "ROLE_REVOKE", "user", email, {"role": role, "reason": reason}, tx)

    # ── submission (§5.1-§5.5) ────────────────────────────────────────────────────────────────
    def submit(self, ident: Identity, content: bytes, filename: str, period: str, notes: str | None = None) -> dict:
        require(ident, "submit")
        if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", period or ""):
            raise BadRequest("reporting period must be YYYY-MM")
        if int(period[:4]) != R.FY:
            raise BadRequest(f"this platform is configured for FY{R.FY} reporting periods")
        if not content:
            raise BadRequest("the uploaded file is empty")
        if len(content) > MAX_BYTES:
            raise BadRequest("the file exceeds 15 MB")
        filename = re.sub(r"[^A-Za-z0-9._ -]", "_", filename or "upload.xlsx").strip() or "upload.xlsx"
        existing = self.store.select("submission")
        version = 1 + max((s["version"] for s in existing if s["reporting_period"] == period), default=0)
        sid = submission_id(period, version)
        history = [{"checksum": s["checksum"], "submission_id": s["submission_id"], "version": s["version"], "status": s["status"]}
                   for s in existing]
        t = now()
        prev = sorted([s for s in existing if s["reporting_period"] == period], key=lambda s: s["version"])
        row = {"submission_id": sid, "reporting_period": period, "category": W.CATEGORY, "scope": W.SCOPE, "file_name": filename,
               "submitted_by": ident.email, "submitted_at": t, "version": version, "status": "RECEIVED", "checksum": W.sha256(content),
               "file_size": len(content), "original_path": self.cfg.original_path(period, sid, filename), "cleansed_path": None,
               "manifest_path": None, "supersedes": prev[-1]["submission_id"] if prev else None, "superseded_by": None,
               "cleansing_status": "PENDING", "format_status": "PENDING", "mapping_status": "PENDING", "dq_status": "NOT_RUN",
               "publish_status": "NOT_STARTED", "job_run_id": None, "blocking_issues": 0, "total_issues": 0, "cleansing_report": None,
               "notes": (notes or "")[:500] or None, "updated_at": t}
        self.store.insert("submission", row)
        self.event(sid, "RECEIVED", "DONE", ident.email, f"{filename} ({len(content):,} bytes) received for {period} as version {version}")
        self.audit(ident, "SUBMIT", "submission", sid, {"file": filename, "period": period, "version": version})
        try:
            self.files.put(row["original_path"], content)
        except PlatformUnavailable as e:
            self.store.update("submission", {"submission_id": sid}, {"status": "STORAGE_FAILED", "updated_at": now()})
            self.event(sid, "RECEIVED", "FAILED", "system", str(e))
            raise
        self.event(sid, "RECEIVED", "RETAINED", "system", f"Original retained at {row['original_path']}")
        return self._process(ident, sid, content, filename, period, history, prev)

    def _process(self, ident, sid, content, filename, period, history, prev):
        index = M.MappingIndex(self.live_mappings())
        res = W.process(content, filename, period, index, [h for h in history if h["submission_id"] != sid])
        cleansed_path = None
        if res.cleansed is not None:
            cleansed_path = self.cfg.cleansed_path(period, sid, filename)
            self.files.put(cleansed_path, res.cleansed)
        stage = self._stage_status(res)
        blocking = res.blocking
        status = "VALIDATED" if res.passed else "VALIDATION_FAILED"
        actor = ident.email if ident else "system"
        with self.store.tx() as tx:
            mids = self._persist_validation(tx, sid, res, actor)
            tx.update("submission", {"submission_id": sid}, {
                "status": status, "cleansed_path": cleansed_path, "cleansing_status": stage["cleansing"], "format_status": stage["format"],
                "mapping_status": stage["mapping"], "publish_status": "QUEUED" if res.passed else "BLOCKED",
                "blocking_issues": blocking, "total_issues": len(res.issues), "cleansing_report": jsonable(res.cleansing), "updated_at": now()})
            nconv = sum(s.get("formula_cells", 0) for s in res.cleansing.get("sheets", []))
            self.event(sid, "CLEANSING", stage["cleansing"], "system",
                       f"Values-only copy of {len(res.sheets)} worksheet(s); {nconv} formula cells converted; values preserved="
                       f"{all(s.get('values_preserved') for s in res.cleansing.get('sheets', []))}" if res.cleansed else "Workbook could not be cleansed", tx)
            self.event(sid, "FORMAT", stage["format"], "system", f"{sum(c['status'] == 'FAIL' for c in res.checks)} check(s) failed of {len(res.checks)}", tx)
            self.event(sid, "MAPPING", stage["mapping"], "system", f"{len(res.proposals)} mapping proposal(s) routed to the mapping owner", tx)
            for p in prev:
                if p["status"] in ("VALIDATION_FAILED", "VALIDATED", "PUBLISH_FAILED", "RECEIVED", "STORAGE_FAILED"):
                    tx.update("submission", {"submission_id": p["submission_id"]}, {"status": "SUPERSEDED", "superseded_by": sid, "updated_at": now()})
                    tx.update("validation_issue", {"submission_id": p["submission_id"], "status": "OPEN"},
                              {"status": "RESOLVED" if res.passed else "SUPERSEDED", "resolved_by": f"resubmission {sid}", "resolved_at": now(),
                               "resolution_note": f"{'Resolved' if res.passed else 'Superseded'} by resubmission {sid}"})
                    self.event(p["submission_id"], "SUPERSEDED", "DONE", actor, f"Replaced by {sid}", tx)
        self._feedback(sid, res, mids)
        if res.passed:
            try:
                self.publish(None, sid, auto=True)
            except (PlatformUnavailable, Conflict) as e:
                self.store.update("submission", {"submission_id": sid}, {"publish_status": "TRIGGER_FAILED", "updated_at": now()})
                self.event(sid, "PUBLISH", "TRIGGER_FAILED", "system", str(e))
        return self.submission_detail(sid)

    @staticmethod
    def _stage_status(res) -> dict:
        def roll(codes):
            cs = [c for c in res.checks if c["check_code"] in codes]
            return "FAIL" if any(c["status"] == "FAIL" for c in cs) else "WARN" if any(c["status"] == "WARN" for c in cs) else "PASS"
        fmt_codes = {c for c, _n, _r in W.CHECKS} - {"MAPPING_VALIDATION"}
        map_block = any(i["blocking"] and i.get("mapping_type") for i in res.issues)
        map_warn = any(i.get("mapping_type") and i["severity"] in ("MEDIUM", "LOW") for i in res.issues)
        if res.cleansed is None:
            cleansing = "FAILED"
        elif any(s.get("formula_errors") or s.get("missing_cached_values") for s in res.cleansing.get("sheets", [])):
            cleansing = "WARN"
        else:
            cleansing = "PASSED"
        return {"cleansing": cleansing, "format": roll(fmt_codes), "mapping": "FAIL" if map_block else "WARN" if map_warn else "PASS"}

    def _persist_validation(self, tx, sid, res, actor) -> dict:
        tx.delete("validation_check", {"submission_id": sid})
        recent = [x["submission_id"] for x in tx.select("submission", order_by="submitted_at", desc=True)][:CHECK_RETENTION]
        old = sorted({x["submission_id"] for x in tx.select("validation_check")} - set(recent) - {sid})
        if old:   # retention: per-check rows for the latest submissions; older ones keep stage statuses, issues and events
            tx.delete("validation_check", {"submission_id": ("in", old)})
        for c in res.checks:
            tx.insert("validation_check", {"submission_id": sid, **{k: c[k] for k in ("check_code", "check_name", "requirement", "status", "detail", "issue_count")},
                                           "checked_at": now()})
        mids: dict[tuple, int] = {}
        for p in res.proposals:
            key = M._norm(p["source_value"])
            live = tx.select("mapping_entry", {"mapping_type": p["mapping_type"], "source_key": key, "status": ("in", ["APPROVED", "PENDING"])})
            if live:
                mids[(p["mapping_type"], key)] = live[0]["mapping_id"]
                continue
            entry = {"mapping_type": p["mapping_type"], "source_value": p["source_value"], "source_key": key,
                     "canonical_value": p["suggested_value"], "canonical_code": p["suggested_code"], "parent_code": p["parent_code"],
                     "attributes": p.get("attributes") or {}, "is_canonical": False, "source_system": f"Finance pack {sid}",
                     "status": "PENDING", "owner_role": M.OWNER_ROLE, "proposed_by": f"validation engine ({sid})", "proposed_at": now(),
                     "decided_by": None, "decided_at": None, "decision_reason": None, "origin_submission_id": sid,
                     "confidence": p["confidence"], "version": 1, "updated_at": now()}
            ins = tx.insert("mapping_entry", entry)
            mids[(p["mapping_type"], key)] = ins["mapping_id"]
            tx.insert("mapping_change", {"mapping_id": ins["mapping_id"], "at": now(), "actor": f"validation engine ({sid})", "action": "PROPOSE",
                                         "before": None, "after": jsonable({k: entry[k] for k in ("mapping_type", "source_value", "canonical_value", "confidence")}),
                                         "reason": f"{p['reason']} on '{p['worksheet']}' ({p['column_name']})"})
        for i in res.issues:
            mid = None
            if i.get("mapping_type"):
                mid = mids.get((i["mapping_type"], M._norm(i["received"])))
                if mid is None:
                    hit = tx.select("mapping_entry", {"mapping_type": i["mapping_type"], "source_key": M._norm(i["received"]),
                                                      "status": ("in", ["APPROVED", "PENDING"])})
                    mid = hit[0]["mapping_id"] if hit else None
            tx.insert("validation_issue", {"submission_id": sid, "check_code": i["check_code"], "worksheet": i["worksheet"],
                                           "column_name": i["column_name"], "cell_refs": i["cell_refs"], "issue_type": i["issue_type"],
                                           "description": i["description"], "expected": i["expected"], "received": i["received"],
                                           "severity": i["severity"], "blocking": i["blocking"], "recommended_action": i["recommended_action"],
                                           "mapping_type": i.get("mapping_type"), "mapping_id": mid,
                                           "status": "OPEN" if i["severity"] != "INFO" else "RESOLVED",
                                           "resolved_by": None if i["severity"] != "INFO" else "system (informational)",
                                           "resolved_at": None if i["severity"] != "INFO" else now(), "resolution_note": None, "created_at": now()})
        return mids

    def _feedback(self, sid: str, res, mids: dict):
        sub = self.get_submission(sid)
        issues = [i for i in res.issues if i["severity"] != "INFO"]
        link = f"{self.app_url}/exceptions?submission={sid}"
        if res.passed:
            subject = f"[Validated] {sub['reporting_period']} finance pack {sub['file_name']} passed validation - publishing started"
            body = (f"Submission {sid} (v{sub['version']}) passed all mandatory validations"
                    + (f" with {len(issues)} non-blocking note(s)" if issues else "") + f".\nDownstream processing has started. Track it: {link}")
            sev = "INFO"
        else:
            subject = f"[Action required] {sub['reporting_period']} finance pack {sub['file_name']}: {res.blocking} blocking issue(s)"
            body = (f"File: {sub['file_name']}\nReporting period: {sub['reporting_period']}\nSubmission: {sid} (version {sub['version']})\n\n"
                    f"The workbook was cleansed but cannot be published until the issues below are corrected. Correct the file and "
                    f"resubmit it as a new version; genuine terminology changes are routed to the mapping owner.\n\n"
                    + issue_table_text(issues) + f"\n\nFull exception report: {link}")
            sev = "ACTION"
        payload = {"submission_id": sid, "file_name": sub["file_name"], "reporting_period": sub["reporting_period"], "version": sub["version"],
                   "blocking_issues": res.blocking, "issues": [{k: i[k] for k in ("worksheet", "column_name", "issue_type", "description", "expected",
                                                                                  "received", "severity", "recommended_action")} for i in issues], "link": link}
        self.notifier.enqueue(f"feedback:{sid}:{'pass' if res.passed else 'fail'}:{sub['updated_at']:%Y%m%d%H%M%S}", "EMAIL", sub["submitted_by"],
                              subject, body, payload, sev, "submission", sid, "exception_feedback")
        if not res.passed:
            self.notifier.enqueue(f"feedback-teams:{sid}:{sub['updated_at']:%Y%m%d%H%M%S}", "TEAMS", "role:FINANCE_SUBMITTER", subject,
                                  f"{res.blocking} blocking issue(s) in {sub['file_name']}. Exception report: {link}",
                                  {"submission_id": sid, "blocking_issues": res.blocking}, sev, "submission", sid, "exception_feedback")
        for p in res.proposals:
            mid = mids.get((p["mapping_type"], M._norm(p["source_value"])))
            if mid is None:
                continue
            e = self.store.select("mapping_entry", {"mapping_id": mid})
            if not e or e[0]["status"] != "PENDING" or e[0]["origin_submission_id"] != sid:
                continue
            self.notifier.enqueue(f"approval:{mid}", "TEAMS", "role:MAPPING_OWNER",
                                  f"Mapping approval requested: {p['mapping_type']} '{p['source_value']}'"
                                  + (f" -> '{p['suggested_value']}' ({p['confidence']:.0%} match)" if p["suggested_value"] else " (no close match)"),
                                  f"The {sub['reporting_period']} finance pack {sub['file_name']} introduced '{p['source_value']}' on "
                                  f"'{p['worksheet']}'. Approve it as an alias, override the target, or reject it with a reason: {self.app_url}/mappings",
                                  {"mapping_id": mid, "mapping_type": p["mapping_type"], "source_value": p["source_value"],
                                   "suggested": p["suggested_value"], "confidence": p["confidence"]}, "ACTION", "mapping", str(mid), "approval_request")

    def revalidate(self, ident: Identity, sid: str) -> dict:
        require(ident, "revalidate")
        sub = self.get_submission(sid)
        if sub["status"] not in ("VALIDATION_FAILED", "VALIDATED", "PUBLISH_FAILED"):
            raise Conflict(f"{sid} is {sub['status']}; only failed or not-yet-published submissions can be re-validated")
        content = self.files.get(sub["original_path"])
        history = [{"checksum": s["checksum"], "submission_id": s["submission_id"], "version": s["version"], "status": s["status"]}
                   for s in self.store.select("submission") if s["submission_id"] != sid]
        self.store.update("validation_issue", {"submission_id": sid, "status": "OPEN"},
                          {"status": "SUPERSEDED", "resolved_by": ident.email, "resolved_at": now(), "resolution_note": "Re-validated with current mappings"})
        self.event(sid, "REVALIDATE", "STARTED", ident.email, "Re-validation against the current approved mappings")
        self.audit(ident, "REVALIDATE", "submission", sid)
        return self._process(ident, sid, content, sub["file_name"], sub["reporting_period"], history, [])

    # ── publishing (§11) ──────────────────────────────────────────────────────────────────────
    def publish(self, ident: Identity | None, sid: str, auto: bool = False, retry: bool = False) -> dict:
        if ident is not None:
            require(ident, "publish")
        sub = self.get_submission(sid)
        if sub["status"] not in ("VALIDATED", "PUBLISH_FAILED"):
            raise Conflict(f"{sid} is {sub['status']}; only validated submissions can be published")
        if self.store.count("validation_issue", {"submission_id": sid, "status": "OPEN", "blocking": True}):
            raise Conflict(f"{sid} has open blocking issues")
        if self.store.count("publish_run", {"status": "RUNNING"}):
            raise Conflict("another publish run is in progress; it is queued behind it automatically when it finishes")
        approved = self.store.select("mapping_entry", {"status": "APPROVED"})
        manifest = {"mode": "publish", "submission_id": sid, "version": sub["version"], "period": sub["reporting_period"],
                    "publish_key": f"{sid}:v{sub['version']}", "cleansed_path": sub["cleansed_path"],
                    "mapping_snapshot": [jsonable({k: e[k] for k in ("mapping_id", "mapping_type", "source_value", "canonical_value", "canonical_code",
                                                                    "parent_code", "is_canonical", "source_system", "status", "attributes",
                                                                    "decided_by", "decided_at")}) for e in approved],
                    "requested_by": ident.email if ident else "system (auto after validation)", "requested_at": now().isoformat()}
        mpath = self.cfg.manifest_path(sub["reporting_period"], sid)
        self.files.put(mpath, json.dumps(manifest).encode())
        run_id = self.jobs.run(mpath)
        actor = ident.email if ident else "system (auto after validation)"
        self.store.insert("publish_run", {"run_id": run_id, "submission_id": sid, "period": sub["reporting_period"], "mode": "publish",
                                          "status": "RUNNING", "triggered_by": actor, "triggered_at": now(), "finished_at": None, "message": None,
                                          "checks_passed": None, "checks_failed": None, "checks_warned": None,
                                          "retry_of": sub["job_run_id"] if retry else None, "run_page_url": None})
        self.store.update("submission", {"submission_id": sid}, {"status": "PUBLISHING", "publish_status": "RUNNING", "dq_status": "RUNNING",
                                                                  "manifest_path": mpath, "job_run_id": run_id, "updated_at": now()})
        self.event(sid, "PUBLISH", "RUNNING", actor, f"Publish job run {run_id} triggered ({'retry' if retry else 'auto' if auto else 'manual'}); "
                                                      f"{len(approved)} approved mappings in the manifest")
        self.audit(ident, "PUBLISH_TRIGGER", "submission", sid, {"run_id": run_id, "retry": retry})
        return {"run_id": run_id, "submission_id": sid}

    def reconcile(self) -> list[dict]:
        """Bring RUNNING publish runs to their terminal state (Jobs API + ops_publish_runs + gold_dq_results)."""
        done = []
        for run in self.store.select("publish_run", {"status": "RUNNING"}):
            try:
                st = self.jobs.state(run["run_id"])
            except PlatformUnavailable as e:
                log.warning("reconcile: %s", e)
                continue
            if st.get("url") and not run.get("run_page_url"):
                self.store.update("publish_run", {"run_id": run["run_id"]}, {"run_page_url": st["url"]})
            if not st["terminal"]:
                continue
            outcome, dq = None, []
            try:
                rows = self.uc.table("ops_publish_runs", f"publish_run_id = '{run['run_id']}'", fresh=True)
                outcome = rows[0] if rows else None
                dq = self.uc.table("gold_dq_results", f"publish_run_id = '{run['run_id']}'", fresh=True)
            except PlatformUnavailable as e:
                log.warning("reconcile: outcome unavailable: %s", e)
            ok = st["result"] == "SUCCESS" and (outcome is None or outcome["status"] == "SUCCEEDED")
            msg = (outcome or {}).get("message") or st.get("message") or ("Succeeded" if ok else f"Job run ended {st['result']}")
            passed = sum(c["status"] == "PASS" for c in dq)
            failed = sum(c["status"] == "FAIL" for c in dq)
            warned = sum(c["status"] == "WARN" for c in dq)
            n = self.store.update("publish_run", {"run_id": run["run_id"], "status": "RUNNING"},
                                  {"status": "SUCCEEDED" if ok else "FAILED", "finished_at": now(), "message": msg[:900],
                                   "checks_passed": passed, "checks_failed": failed, "checks_warned": warned, "run_page_url": st.get("url")})
            if not n:
                continue
            self.uc.invalidate()
            sid = run["submission_id"]
            if run["mode"] == "rollback":
                self.notifier.enqueue(f"rollback:{run['run_id']}", "EMAIL", "role:REPORTING_ADMIN",
                                      f"[Demo reset] analytics restored to {run['period']} ({'succeeded' if ok else 'FAILED'})", msg, {"run_id": run["run_id"]},
                                      "INFO" if ok else "CRITICAL", "publish_run", run["run_id"], "publish_completed")
                done.append(run)
                continue
            sub = self.get_submission(sid)
            dq_status = "FAIL" if failed else ("WARN" if warned else "PASS") if dq else ("PASS" if ok else "FAIL")
            with self.store.tx() as tx:
                tx.update("submission", {"submission_id": sid}, {"status": "PUBLISHED" if ok else "PUBLISH_FAILED", "dq_status": dq_status,
                                                                  "publish_status": "SUCCEEDED" if ok else "FAILED", "updated_at": now()})
                self.event(sid, "DQ", dq_status, "publish job", f"{passed} passed, {warned} warnings, {failed} failed (§10 checks)", tx)
                self.event(sid, "PUBLISH", "SUCCEEDED" if ok else "FAILED", "publish job", msg, tx)
                if ok:
                    for old in tx.select("submission", {"reporting_period": sub["reporting_period"], "status": "PUBLISHED"}):
                        if old["submission_id"] != sid:
                            tx.update("submission", {"submission_id": old["submission_id"]}, {"status": "SUPERSEDED", "superseded_by": sid, "updated_at": now()})
            if ok:
                self.notifier.enqueue(f"published:{run['run_id']}", "EMAIL", f"{sub['submitted_by']}",
                                      f"[Published] {sub['reporting_period']} finance data is validated and available for reporting",
                                      f"{sub['file_name']} ({sid}) was standardised, integrated with demand planning, sales, inventory and operational "
                                      f"data, and published.\n{msg}\nReadiness: {self.app_url}/", {"submission_id": sid, "run_id": run["run_id"],
                                                                                                  "checks_passed": passed, "checks_warned": warned},
                                      "INFO", "submission", sid, "publish_completed")
                self.notifier.enqueue(f"published-stakeholders:{run['run_id']}", "TEAMS", "role:FINANCE_SUBMITTER,DEMAND_PLANNER,REPORTING_ADMIN",
                                      f"[Published] FY{sub['reporting_period'][2:4]} P{sub['reporting_period'][5:]} analytics refreshed",
                                      f"KPI, demand vs financial, quarterly, plan evolution, decomposition, Base vs NPI and adjustment analyses now "
                                      f"include {sub['reporting_period']}. {passed}/{len(dq) or passed} DQ checks passed.",
                                      {"submission_id": sid, "period": sub["reporting_period"]}, "INFO", "submission", sid, "publish_completed")
            else:
                self.notifier.enqueue(f"publish-failed:{run['run_id']}", "EMAIL", f"role:REPORTING_ADMIN",
                                      f"[Publish failed] {sub['reporting_period']} - reporting keeps the last validated data", msg,
                                      {"submission_id": sid, "run_id": run["run_id"], "checks_failed": failed}, "CRITICAL", "submission", sid,
                                      "publish_failed")
            done.append(run)
        return done

    # ── exceptions ────────────────────────────────────────────────────────────────────────────
    def waive_issue(self, ident: Identity, issue_id: int, reason: str) -> dict:
        require(ident, "waive_issue")
        if not (reason or "").strip():
            raise BadRequest("a reason is required to waive an issue")
        rows = self.store.select("validation_issue", {"issue_id": int(issue_id)})
        if not rows:
            raise NotFound("issue not found")
        iss = rows[0]
        if iss["blocking"]:
            raise Conflict("blocking issues cannot be waived: correct the file or have the mapping approved, then resubmit")
        n = self.store.update("validation_issue", {"issue_id": int(issue_id), "status": "OPEN"},
                              {"status": "WAIVED", "resolved_by": ident.email, "resolved_at": now(), "resolution_note": reason.strip()[:500]})
        if not n:
            raise Conflict("issue is no longer open")
        self.audit(ident, "WAIVE_ISSUE", "validation_issue", str(issue_id), {"reason": reason})
        self.event(iss["submission_id"], "EXCEPTION", "WAIVED", ident.email, f"{iss['issue_type']} on {iss['worksheet']} waived: {reason}")
        return self.store.select("validation_issue", {"issue_id": int(issue_id)})[0]

    def exception_csv(self, sid: str) -> str:
        sub = self.get_submission(sid)
        out = io.StringIO()
        wr = csv.writer(out)
        wr.writerow(["Submitted file", "Reporting period", "Version", "Worksheet", "Column / measure", "Cells", "Issue identified", "Description",
                     "Expected", "Received", "Severity", "Blocking", "Recommended action", "Status"])
        for i in self.store.select("validation_issue", {"submission_id": sid}, order_by="issue_id"):
            wr.writerow([sub["file_name"], sub["reporting_period"], sub["version"], i["worksheet"], i["column_name"], i["cell_refs"], i["issue_type"],
                         i["description"], i["expected"], i["received"], i["severity"], i["blocking"], i["recommended_action"], i["status"]])
        return out.getvalue()

    # ── mapping governance (§5.4) ─────────────────────────────────────────────────────────────
    def decide_mapping(self, ident: Identity, mapping_id: int, decision: str, reason: str = "", canonical_code: str | None = None,
                       expected_version: int | None = None) -> dict:
        require(ident, "decide_mapping")
        decision = (decision or "").upper()
        if decision not in ("APPROVE", "OVERRIDE", "REJECT"):
            raise BadRequest("decision must be APPROVE, OVERRIDE or REJECT")
        if decision in ("OVERRIDE", "REJECT") and not (reason or "").strip():
            raise BadRequest("a reason is required to override or reject a mapping")
        with self.store.tx() as tx:
            rows = tx.select("mapping_entry", {"mapping_id": int(mapping_id)})
            if not rows:
                raise NotFound("mapping not found")
            e = rows[0]
            if e["status"] != "PENDING":
                raise Conflict(f"mapping is {e['status']}, not PENDING")
            if expected_version is not None and int(expected_version) != int(e["version"] or 1):
                raise Conflict("the mapping changed since you loaded it; refresh and decide again")
            changes = {"decided_by": ident.email, "decided_at": now(), "decision_reason": (reason or "").strip()[:500] or None,
                       "version": int(e["version"] or 1) + 1, "updated_at": now()}
            if decision == "REJECT":
                changes["status"] = "REJECTED"
            else:
                code = canonical_code if decision == "OVERRIDE" else e["canonical_code"]
                if not code:
                    raise BadRequest("no canonical target: use OVERRIDE and choose the canonical value")
                canon = [c for c in tx.select("mapping_entry", {"mapping_type": e["mapping_type"], "canonical_code": code, "status": "APPROVED"})
                         if c["is_canonical"]]
                if not canon:
                    raise BadRequest(f"'{code}' is not an approved canonical {e['mapping_type'].lower()}")
                c0 = canon[0]
                changes.update({"status": "APPROVED", "canonical_code": code, "canonical_value": c0["canonical_value"],
                                "parent_code": c0["parent_code"], "attributes": c0.get("attributes") or {}})
            n = tx.update("mapping_entry", {"mapping_id": int(mapping_id), "status": "PENDING"}, changes)
            if not n:
                raise Conflict("mapping was decided concurrently")
            after = tx.select("mapping_entry", {"mapping_id": int(mapping_id)})[0]
            tx.insert("mapping_change", {"mapping_id": int(mapping_id), "at": now(), "actor": ident.email, "action": decision,
                                         "before": jsonable({k: e[k] for k in ("status", "canonical_value", "canonical_code")}),
                                         "after": jsonable({k: after[k] for k in ("status", "canonical_value", "canonical_code")}), "reason": reason})
            self.audit(ident, f"MAPPING_{decision}", "mapping_entry", str(mapping_id),
                       {"type": e["mapping_type"], "source": e["source_value"], "target": after["canonical_value"], "reason": reason}, tx)
        if e.get("origin_submission_id"):
            subs = self.store.select("submission", {"submission_id": e["origin_submission_id"]})
            if subs:
                s = subs[0]
                verdict = {"APPROVE": "approved", "OVERRIDE": "approved with a different target", "REJECT": "rejected"}[decision]
                self.notifier.enqueue(f"decision:{mapping_id}", "EMAIL", s["submitted_by"],
                                      f"Mapping {verdict}: {e['mapping_type']} '{e['source_value']}'"
                                      + (f" -> '{after['canonical_value']}'" if decision != "REJECT" else ""),
                                      (f"The mapping owner {verdict} '{e['source_value']}'" + (f" as '{after['canonical_value']}'" if decision != "REJECT" else "")
                                       + (f". Reason: {reason}" if reason else "") + ".\n"
                                       + ("Re-validate the submission or resubmit the corrected workbook; the value is now recognised automatically."
                                          if decision != "REJECT" else "Use the approved name in the workbook and resubmit.")
                                       + f"\n{self.app_url}/exceptions?submission={s['submission_id']}"),
                                      {"mapping_id": mapping_id, "decision": decision, "submission_id": s["submission_id"]},
                                      "INFO" if decision != "REJECT" else "ACTION", "mapping", str(mapping_id), "mapping_decision")
        return after

    def create_mapping(self, ident: Identity, mapping_type: str, source_value: str, canonical_code: str, reason: str) -> dict:
        require(ident, "create_mapping")
        if mapping_type not in M.MAPPING_TYPES:
            raise BadRequest("unknown mapping type")
        if not (source_value or "").strip() or not (reason or "").strip():
            raise BadRequest("source value and reason are required")
        with self.store.tx() as tx:
            canon = [c for c in tx.select("mapping_entry", {"mapping_type": mapping_type, "canonical_code": canonical_code, "status": "APPROVED"})
                     if c["is_canonical"]]
            if not canon:
                raise BadRequest(f"'{canonical_code}' is not an approved canonical {mapping_type.lower()}")
            c0 = canon[0]
            row = {"mapping_type": mapping_type, "source_value": source_value.strip(), "source_key": M._norm(source_value),
                   "canonical_value": c0["canonical_value"], "canonical_code": canonical_code, "parent_code": c0["parent_code"],
                   "attributes": c0.get("attributes") or {}, "is_canonical": False, "source_system": "Mapping owner (manual)", "status": "APPROVED",
                   "owner_role": M.OWNER_ROLE, "proposed_by": ident.email, "proposed_at": now(), "decided_by": ident.email, "decided_at": now(),
                   "decision_reason": reason.strip()[:500], "origin_submission_id": None, "confidence": None, "version": 1, "updated_at": now()}
            ins = tx.insert("mapping_entry", row)
            tx.insert("mapping_change", {"mapping_id": ins["mapping_id"], "at": now(), "actor": ident.email, "action": "CREATE", "before": None,
                                         "after": jsonable({k: row[k] for k in ("mapping_type", "source_value", "canonical_value")}), "reason": reason})
            self.audit(ident, "MAPPING_CREATE", "mapping_entry", str(ins["mapping_id"]), {"source": source_value, "target": c0["canonical_value"]}, tx)
        return ins

    def retire_mapping(self, ident: Identity, mapping_id: int, reason: str) -> dict:
        require(ident, "create_mapping")
        if not (reason or "").strip():
            raise BadRequest("a reason is required")
        with self.store.tx() as tx:
            rows = tx.select("mapping_entry", {"mapping_id": int(mapping_id)})
            if not rows:
                raise NotFound("mapping not found")
            e = rows[0]
            if e["is_canonical"]:
                raise Conflict("canonical values cannot be retired here (they anchor the hierarchy)")
            if e["status"] != "APPROVED":
                raise Conflict(f"mapping is {e['status']}")
            tx.update("mapping_entry", {"mapping_id": int(mapping_id)}, {"status": "RETIRED", "decided_by": ident.email, "decided_at": now(),
                                                                        "decision_reason": reason, "version": int(e["version"] or 1) + 1, "updated_at": now()})
            tx.insert("mapping_change", {"mapping_id": int(mapping_id), "at": now(), "actor": ident.email, "action": "RETIRE",
                                         "before": {"status": "APPROVED"}, "after": {"status": "RETIRED"}, "reason": reason})
            self.audit(ident, "MAPPING_RETIRE", "mapping_entry", str(mapping_id), {"reason": reason}, tx)
        return self.store.select("mapping_entry", {"mapping_id": int(mapping_id)})[0]

    # ── datasets ──────────────────────────────────────────────────────────────────────────────
    def certify_dataset(self, ident: Identity, dataset_id: str, period: str) -> dict:
        require(ident, "certify_dataset")
        rows = self.store.select("dataset_registry", {"dataset_id": dataset_id})
        if not rows:
            raise NotFound("dataset not found")
        d = rows[0]
        if not (ident.effective_role == ADMIN or d["owner_role"] in ident.effective_roles):
            raise Forbidden(f"only the owner ({ROLES[d['owner_role']]}) or an admin can certify {d['name']}")
        if not re.fullmatch(r"\d{4}-\d{2}", period or ""):
            raise BadRequest("period must be YYYY-MM")
        self.store.update("dataset_registry", {"dataset_id": dataset_id}, {"certified_period": period, "certified_by": ident.email, "certified_at": now()})
        self.audit(ident, "DATASET_CERTIFY", "dataset", dataset_id, {"period": period})
        return self.store.select("dataset_registry", {"dataset_id": dataset_id})[0]

    def certify_owned(self, ident: Identity, period: str) -> list[dict]:
        """Certify every dataset the caller's (effective) role owns for the period."""
        require(ident, "certify_dataset")
        owned = [d for d in self.store.select("dataset_registry") if d["owner_role"] in ident.effective_roles]
        if not owned:
            raise BadRequest("your role does not own any dataset")
        return [self.certify_dataset(ident, d["dataset_id"], period) for d in owned]

    # ── demo reset (presenter tool) ───────────────────────────────────────────────────────────
    def reset_demo(self, ident: Identity, confirm: str) -> dict:
        require(ident, "reset_demo")
        if confirm != "RESET":
            raise BadRequest("type RESET to confirm")
        if self.store.count("publish_run", {"status": "RUNNING"}):
            raise Conflict("a publish run is in progress; wait for it to finish")
        with self.store.tx() as tx:
            for t in ("validation_issue", "validation_check", "submission_event", "submission", "publish_run", "mapping_change",
                      "mapping_entry", "notification_outbox", "dataset_registry", "audit_log"):
                tx.delete(t, {})
        seed(self.store, self.cfg, self._baseline_run_id())
        self.audit(ident, "DEMO_RESET", "app", self.cfg.app_name, {"note": "operational tables re-seeded; UC rolled back to the baseline period"})
        base = next(h for h in HISTORY if h["submission_id"] == "FIN-2026-08-V2")
        manifest = {"mode": "rollback", "submission_id": base["submission_id"], "version": base["version"], "period": base["period"],
                    "publish_key": f"rollback:{base['period']}:{now():%Y%m%d%H%M%S}", "cleansed_path": None,
                    "mapping_snapshot": [jsonable(e) for e in self.store.select("mapping_entry", {"status": "APPROVED"})],
                    "requested_by": ident.email}
        mpath = f"{self.cfg.volume_root}/manifests/rollback_{now():%Y%m%d%H%M%S}.json"
        self.files.put(mpath, json.dumps(manifest, default=str).encode())
        run_id = self.jobs.run(mpath)
        self.store.insert("publish_run", {"run_id": run_id, "submission_id": base["submission_id"], "period": base["period"], "mode": "rollback",
                                          "status": "RUNNING", "triggered_by": ident.email, "triggered_at": now(), "finished_at": None,
                                          "message": "Demo reset: restoring analytics to the baseline period", "checks_passed": None,
                                          "checks_failed": None, "checks_warned": None, "retry_of": None, "run_page_url": None})
        return {"run_id": run_id, "restored_period": base["period"]}

    def _baseline_run_id(self) -> str | None:
        try:
            rows = [r for r in self.uc.table("ops_publish_runs", fresh=True) if r["submission_id"] == "FIN-2026-08-V2" and r["status"] == "SUCCEEDED"]
            rows.sort(key=lambda r: str(r["started_at"]))
            return rows[0]["publish_run_id"] if rows else None
        except Exception:
            return None

    # ── read models ───────────────────────────────────────────────────────────────────────────
    def submission_detail(self, sid: str, st=None) -> dict:
        st = st or self.store
        rows = st.select("submission", {"submission_id": sid})
        if not rows:
            raise NotFound(f"submission {sid} not found")
        s = rows[0]
        return {"submission": s, "checks": st.select("validation_check", {"submission_id": sid}),
                "issues": st.select("validation_issue", {"submission_id": sid}, order_by="issue_id"),
                "events": st.select("submission_event", {"submission_id": sid}, order_by="event_id"),
                "runs": st.select("publish_run", {"submission_id": sid}, order_by="triggered_at", desc=True)}


def seed_if_empty(store, cfg, uc=None):
    rid = None
    if uc is not None:
        try:
            rows = [r for r in uc.table("ops_publish_runs", fresh=True) if r["submission_id"] == "FIN-2026-08-V2" and r["status"] == "SUCCEEDED"]
            rows.sort(key=lambda r: str(r["started_at"]))
            rid = rows[0]["publish_run_id"] if rows else None
        except Exception:
            rid = None
    return seed(store, cfg, rid)


def seeded_memory_store(cfg) -> object:
    from .store import MemoryStore
    m = MemoryStore()
    seed(m, cfg, None)
    return m


_ = (mapping_rows, timedelta)
