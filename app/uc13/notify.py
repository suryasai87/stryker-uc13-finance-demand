"""Notification service: an outbox table plus delivery adapters, and the SLA rules that create reminders and
escalations.

* E-mail adapter: SMTP (``SMTP_HOST`` ...) when configured; Teams adapter: POSTs an Adaptive Card to
  ``TEAMS_WEBHOOK_URL`` when configured. Otherwise a message is marked ``SIMULATED`` and is visible in the in-app
  Outbox. ``dedupe_key`` is unique, so re-evaluating a rule or re-processing a run never sends twice.
* Rules (real SLA / age, evaluated in the background and on demand):
    R1 mapping approval: pending > 24 h -> reminder to the mapping owners; > 72 h -> escalation to admins.
    R2 open blocking exceptions: a failed, not superseded submission > 48 h -> reminder to the submitter; > 96 h
       -> escalation to admins.
    R3 publish stalled: a publish run RUNNING > 30 min -> alert to admins.
"""
from __future__ import annotations

import json
import logging
import smtplib
import urllib.request
from datetime import timedelta
from email.message import EmailMessage

from .store import Conflict, now

log = logging.getLogger("uc13.notify")
RULES = {
    "R1_MAPPING_SLA": {"reminder_h": 24, "escalate_h": 72, "label": "Mapping approval SLA"},
    "R2_EXCEPTION_SLA": {"reminder_h": 48, "escalate_h": 96, "label": "Open blocking exceptions"},
    "R3_PUBLISH_STALLED": {"alert_min": 30, "label": "Publish run stalled"},
}


class Notifier:
    def __init__(self, store, cfg, app_url: str = ""):
        self.store, self.cfg, self.app_url = store, cfg, app_url

    # ── recipients ────────────────────────────────────────────────────────────────────────────
    def members(self, role: str) -> list[str]:
        try:
            return sorted({r["user_email"] for r in self.store.select("app_user_role", {"role": role})})
        except Exception:
            return []

    def resolve(self, audience: str) -> str:
        """``role:A,B`` -> member emails of those roles; anything else is a person."""
        if audience.startswith("role:"):
            out = []
            for role in audience[5:].split(","):
                m = self.members(role.strip())
                out.append(", ".join(m) if m else f"{role.strip()} (no members assigned)")
            return "; ".join(out)
        return audience

    # ── enqueue + deliver ─────────────────────────────────────────────────────────────────────
    def enqueue(self, dedupe_key: str, channel: str, audience: str, subject: str, body: str, payload: dict | None = None,
                severity: str = "INFO", related_type: str | None = None, related_id: str | None = None, rule: str | None = None):
        row = {"dedupe_key": dedupe_key, "created_at": now(), "channel": channel, "audience": audience,
               "recipients": self.resolve(audience), "subject": subject[:300], "body": body, "payload": payload or {},
               "severity": severity, "related_type": related_type, "related_id": related_id, "status": "PENDING", "attempts": 0,
               "sent_at": None, "last_error": None, "rule": rule}
        try:
            ins = self.store.insert("notification_outbox", row, ignore_conflict_on=("dedupe_key",))
        except Conflict:
            return None
        if ins:
            self.deliver(ins)
        return ins

    def deliver(self, msg: dict):
        status, err = "SIMULATED", None
        try:
            if msg["channel"] == "EMAIL" and self.cfg.smtp_host:
                self._smtp(msg)
                status = "SENT"
            elif msg["channel"] == "TEAMS" and self.cfg.teams_webhook_url:
                self._teams(msg)
                status = "SENT"
        except Exception as e:
            status, err = "FAILED", f"{type(e).__name__}: {e}"
        self.store.update("notification_outbox", {"message_id": msg["message_id"]},
                          {"status": status, "attempts": (msg.get("attempts") or 0) + 1, "sent_at": now(), "last_error": err})
        return status

    def _smtp(self, msg):
        em = EmailMessage()
        em["Subject"], em["From"] = msg["subject"], self.cfg.smtp_from
        em["To"] = ", ".join(x for x in msg["recipients"].replace(";", ",").split(",") if "@" in x) or self.cfg.smtp_from
        em.set_content(msg["body"])
        with smtplib.SMTP(self.cfg.smtp_host, self.cfg.smtp_port, timeout=15) as s:
            s.starttls()
            if self.cfg.smtp_user:
                s.login(self.cfg.smtp_user, self.cfg.smtp_password)
            s.send_message(em)

    def _teams(self, msg):
        card = adaptive_card(msg)
        req = urllib.request.Request(self.cfg.teams_webhook_url, data=json.dumps(card).encode(), headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=15) as r:
            if r.status >= 300:
                raise RuntimeError(f"Teams webhook HTTP {r.status}")

    # ── SLA rules ─────────────────────────────────────────────────────────────────────────────
    def evaluate_rules(self) -> list[dict]:
        t = now()
        created = []
        for m in self.store.select("mapping_entry", {"status": "PENDING"}):
            age_h = (t - m["proposed_at"]).total_seconds() / 3600 if m.get("proposed_at") else 0
            label = f"{m['mapping_type']} '{m['source_value']}'" + (f" -> '{m['canonical_value']}'" if m.get("canonical_value") else "")
            if age_h > RULES["R1_MAPPING_SLA"]["escalate_h"]:
                created.append(self.enqueue(f"R1:escalate:{m['mapping_id']}", "EMAIL", "role:REPORTING_ADMIN",
                                            f"[Escalation] Mapping approval overdue {age_h / 24:.1f} days: {label}",
                                            f"The mapping proposal {label} has waited {age_h:.0f} h (SLA 72 h). It blocks any finance pack that uses it.\n"
                                            f"Assign a mapping owner or decide it in Mapping management: {self.app_url}/mappings",
                                            {"mapping_id": m["mapping_id"], "age_hours": round(age_h, 1)}, "CRITICAL", "mapping",
                                            str(m["mapping_id"]), "R1_MAPPING_SLA"))
            elif age_h > RULES["R1_MAPPING_SLA"]["reminder_h"]:
                created.append(self.enqueue(f"R1:remind:{m['mapping_id']}:{t.date()}", "TEAMS", "role:MAPPING_OWNER",
                                            f"[Reminder] Mapping approval pending {age_h:.0f} h: {label}",
                                            f"Please approve, override or reject {label}. SLA 24 h; escalation at 72 h.",
                                            {"mapping_id": m["mapping_id"], "age_hours": round(age_h, 1)}, "WARNING", "mapping",
                                            str(m["mapping_id"]), "R1_MAPPING_SLA"))
        for s in self.store.select("submission", {"status": "VALIDATION_FAILED"}):
            age_h = (t - s["submitted_at"]).total_seconds() / 3600
            if age_h > RULES["R2_EXCEPTION_SLA"]["escalate_h"]:
                created.append(self.enqueue(f"R2:escalate:{s['submission_id']}", "EMAIL", "role:REPORTING_ADMIN",
                                            f"[Escalation] {s['reporting_period']} finance pack still blocked after {age_h / 24:.1f} days",
                                            f"{s['file_name']} ({s['submission_id']}) has {s['blocking_issues']} open blocking issue(s).",
                                            {"submission_id": s["submission_id"]}, "CRITICAL", "submission", s["submission_id"], "R2_EXCEPTION_SLA"))
            elif age_h > RULES["R2_EXCEPTION_SLA"]["reminder_h"]:
                created.append(self.enqueue(f"R2:remind:{s['submission_id']}:{t.date()}", "EMAIL", s["submitted_by"],
                                            f"[Reminder] Please correct and resubmit {s['file_name']}",
                                            f"{s['blocking_issues']} blocking issue(s) remain open for {s['reporting_period']}. See {self.app_url}/exceptions",
                                            {"submission_id": s["submission_id"]}, "WARNING", "submission", s["submission_id"], "R2_EXCEPTION_SLA"))
        for r in self.store.select("publish_run", {"status": "RUNNING"}):
            age_m = (t - r["triggered_at"]).total_seconds() / 60
            if age_m > RULES["R3_PUBLISH_STALLED"]["alert_min"]:
                created.append(self.enqueue(f"R3:{r['run_id']}", "EMAIL", "role:REPORTING_ADMIN",
                                            f"[Alert] Publish run {r['run_id']} running for {age_m:.0f} min",
                                            "Check the job run; reporting keeps the last good data meanwhile.",
                                            {"run_id": r["run_id"]}, "CRITICAL", "publish_run", r["run_id"], "R3_PUBLISH_STALLED"))
        return [c for c in created if c]


def adaptive_card(msg: dict) -> dict:
    facts = [{"title": k, "value": str(v)} for k, v in (msg.get("payload") or {}).items() if not isinstance(v, (list, dict))][:8]
    return {"type": "message", "attachments": [{"contentType": "application/vnd.microsoft.card.adaptive", "content": {
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json", "type": "AdaptiveCard", "version": "1.4",
        "body": [{"type": "TextBlock", "size": "Medium", "weight": "Bolder", "text": msg["subject"], "wrap": True},
                 {"type": "TextBlock", "text": msg["body"][:1500], "wrap": True},
                 {"type": "FactSet", "facts": facts}]}}]}


def issue_table_text(issues: list[dict]) -> str:
    lines = ["Worksheet | Issue identified | Expected | Received | Severity | Recommended action"]
    for i in issues:
        lines.append(f"{i.get('worksheet') or '-'} | {i['issue_type']} | {i['expected']} | {i['received']} | {i['severity']} | {i['recommended_action']}")
    return "\n".join(lines)


def since(hours: float):
    return now() - timedelta(hours=hours)
