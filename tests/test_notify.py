"""Notification outbox: adapters (SMTP / Teams / simulated), dedupe, and the SLA rules."""
from datetime import timedelta

from uc13.config import Config
from uc13.lakebase_seed import seed
from uc13.notify import Notifier, adaptive_card
from uc13.store import MemoryStore, now


def seeded():
    s = MemoryStore()
    seed(s, Config(), None)
    return s


def test_simulated_without_adapters_and_dedupe():
    s = seeded()
    n = Notifier(s, Config())
    m = n.enqueue("k1", "EMAIL", "a@example.com", "Subject", "Body")
    assert m and s.select("notification_outbox", {"dedupe_key": "k1"})[0]["status"] == "SIMULATED"
    assert n.enqueue("k1", "EMAIL", "a@example.com", "Subject", "Body") is None
    assert len(s.select("notification_outbox", {"dedupe_key": "k1"})) == 1


def test_smtp_and_teams_adapters_used_when_configured(monkeypatch):
    sent, posted = [], []

    class FakeSMTP:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def starttls(self): pass
        def login(self, *a): pass
        def send_message(self, m): sent.append(m["Subject"])

    class Resp:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *a): return False

    monkeypatch.setattr("uc13.notify.smtplib.SMTP", FakeSMTP)
    monkeypatch.setattr("uc13.notify.urllib.request.urlopen", lambda req, timeout=15: posted.append(req.full_url) or Resp())
    cfg = Config(smtp_host="smtp.example.com", teams_webhook_url="https://example.webhook.office.com/x")
    s = seeded()
    n = Notifier(s, cfg)
    n.enqueue("e", "EMAIL", "a@example.com", "Mail", "Body")
    n.enqueue("t", "TEAMS", "role:MAPPING_OWNER", "Card", "Body", {"x": 1})
    assert sent == ["Mail"] and posted == ["https://example.webhook.office.com/x"]
    assert {m["status"] for m in s.select("notification_outbox", {"dedupe_key": ("in", ["e", "t"])})} == {"SENT"}
    card = adaptive_card({"subject": "S", "body": "B", "payload": {"a": 1}})
    assert card["attachments"][0]["content"]["type"] == "AdaptiveCard"


def test_rules_escalate_aged_pending_mapping_and_remind_open_exceptions():
    s = seeded()
    n = Notifier(s, Config())
    created = n.evaluate_rules()
    rules = {(m["rule"], m["dedupe_key"].split(":")[1]) for m in created}
    assert ("R1_MAPPING_SLA", "escalate") in rules                 # seeded proposal is 6 days old (> 72 h)
    assert n.evaluate_rules() == []                                 # deduped
    s.insert("submission", {"submission_id": "FIN-2026-09-V9", "reporting_period": "2026-09", "version": 9, "status": "VALIDATION_FAILED",
                            "submitted_by": "f@example.com", "submitted_at": now() - timedelta(hours=50), "file_name": "x.xlsx", "blocking_issues": 2})
    created = n.evaluate_rules()
    assert any(m["rule"] == "R2_EXCEPTION_SLA" and m["recipients"] == "f@example.com" for m in created)
    s.insert("publish_run", {"run_id": "77", "status": "RUNNING", "triggered_at": now() - timedelta(minutes=45), "submission_id": "x", "period": "2026-09"})
    assert any(m["rule"] == "R3_PUBLISH_STALLED" for m in n.evaluate_rules())


def test_role_audience_resolves_members():
    s = seeded()
    s.insert("app_user_role", {"user_email": "owner@example.com", "role": "MAPPING_OWNER", "granted_by": "t", "granted_at": now()})
    assert Notifier(s, Config()).resolve("role:MAPPING_OWNER") == "owner@example.com"
