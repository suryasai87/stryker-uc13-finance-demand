"""API contract with fakes: reads never 500 (labelled synthetic fallback), writes fail loudly, roles enforced."""
import pytest
from conftest import ADMIN, upload

READS = ["/api/health", "/api/me", "/api/options", "/api/platform/resources", "/api/readiness", "/api/monitoring", "/api/submissions",
         "/api/exceptions", "/api/mappings", "/api/mappings/queue", "/api/mappings/history", "/api/kpis", "/api/kpis?view=FY&country=DE",
         "/api/demand-financial?adjusted=false", "/api/quarterly", "/api/plan-evolution", "/api/decomposition?comparison=L2_L1", "/api/base-npi",
         "/api/adjustments?quarter=ALL", "/api/dq", "/api/notifications", "/api/data-model", "/api/admin/roles", "/api/admin/audit",
         "/api/admin/settings", "/api/samples"]


def test_every_read_is_200_with_real_sources(env):
    c = env["client"]
    for p in READS:
        r = c.get(p, headers=ADMIN)
        assert r.status_code == 200, p
        assert r.json().get("source") != "synthetic", p


@pytest.mark.parametrize("which", ["store", "warehouse", "both"])
def test_reads_never_500_and_say_synthetic_when_stores_are_down(env, which):
    c = env["client"]
    if which in ("store", "both"):
        env["store"].fail = True
    if which in ("warehouse", "both"):
        env["wh"].fail = True
        env["ctx"]._fb_uc = __import__("uc13.platform", fromlist=["MemoryWarehouse"]).MemoryWarehouse()
    for p in READS:
        r = c.get(p, headers=ADMIN)
        assert r.status_code == 200, (p, r.text[:200])
    src = c.get("/api/readiness", headers=ADMIN).json()
    assert src["source"] == "synthetic" and src["data"]["q1_ready"]["verdict"] in ("READY", "NOT READY")


def test_writes_fail_loudly(env):
    c = env["client"]
    assert upload(c, "FY26_P09_Finance_Pack_v1.xlsx", period="2026-13").status_code == 400
    assert upload(c, "FY26_P09_Finance_Pack_v1.xlsx", period="2025-09").status_code == 400
    r = upload(c, "FY26_P09_Finance_Pack_v1.xlsx", headers={**ADMIN, "X-View-As-Role": "DEMAND_PLANNER"})
    assert r.status_code == 403 and "may not" in r.json()["error"]
    env["files"].fail = True
    assert upload(c, "FY26_P09_Finance_Pack_v1.xlsx").status_code == 503
    env["files"].fail = False
    env["store"].fail = True
    assert upload(c, "FY26_P09_Finance_Pack_v1.xlsx").status_code == 503
    assert c.post("/api/mappings/1/decision", json={"decision": "APPROVE"}, headers=ADMIN).status_code == 503


def test_mapping_decisions_require_reason_state_and_role(env):
    c = env["client"]
    upload(c, "FY26_P09_Finance_Pack_v1.xlsx")
    q = c.get("/api/mappings/queue", headers=ADMIN).json()["data"]
    p = next(x for x in q if x["source_value"] == "Ortho & Spine")
    assert c.post(f"/api/mappings/{p['mapping_id']}/decision", json={"decision": "REJECT"}, headers=ADMIN).status_code == 400
    assert c.post(f"/api/mappings/{p['mapping_id']}/decision", json={"decision": "APPROVE"},
                  headers={**ADMIN, "X-View-As-Role": "FINANCE_SUBMITTER"}).status_code == 403
    ok = c.post(f"/api/mappings/{p['mapping_id']}/decision", json={"decision": "OVERRIDE", "canonical_code": "ORTHO", "reason": "Finance label for Ortho"},
                headers={**ADMIN, "X-View-As-Role": "MAPPING_OWNER"})
    assert ok.status_code == 200 and ok.json()["data"]["canonical_value"] == "Orthopaedics"
    assert c.post(f"/api/mappings/{p['mapping_id']}/decision", json={"decision": "APPROVE"}, headers=ADMIN).status_code == 409
    hist = c.get(f"/api/mappings/history?mapping_id={p['mapping_id']}", headers=ADMIN).json()["data"]
    assert [h["action"] for h in hist] == ["OVERRIDE", "PROPOSE"]
    dup = c.post("/api/mappings", json={"mapping_type": "FRANCHISE", "source_value": "ortho & spine", "canonical_code": "ORTHO", "reason": "x"}, headers=ADMIN)
    assert dup.status_code == 409                        # one live alias per (type, value): conflicting mapping prevented


def test_blocking_issue_cannot_be_waived_but_non_blocking_can(env):
    c = env["client"]
    d = upload(c, "FY26_P09_Finance_Pack_v1.xlsx").json()["data"]
    blocking = next(i for i in d["issues"] if i["blocking"])
    low = next(i for i in d["issues"] if i["severity"] == "LOW" and i["status"] == "OPEN")
    assert c.post(f"/api/exceptions/{blocking['issue_id']}/waive", json={"reason": "x"}, headers=ADMIN).status_code == 409
    assert c.post(f"/api/exceptions/{low['issue_id']}/waive", json={"reason": ""}, headers=ADMIN).status_code == 400
    assert c.post(f"/api/exceptions/{low['issue_id']}/waive", json={"reason": "stray sheet, ignored"}, headers=ADMIN).json()["data"]["status"] == "WAIVED"


def test_roles_bootstrap_last_admin_guard_and_view_as(env):
    c = env["client"]
    me = c.get("/api/me", headers=ADMIN).json()["data"]
    assert me["bootstrap_admin"] and me["is_admin"] and "REPORTING_ADMIN" in me["roles"]
    other = {"X-Forwarded-Email": "someone@example.com"}
    assert c.get("/api/me", headers=other).json()["data"]["effective_role"] == "VIEWER"
    assert c.get("/api/me", headers={**other, "X-View-As-Role": "REPORTING_ADMIN"}).json()["data"]["is_admin"] is False   # view-as ignored for non-admins
    assert c.post("/api/admin/roles", json={"user_email": "planner@example.com", "role": "DEMAND_PLANNER"}, headers=other).status_code == 403
    assert c.post("/api/admin/roles", json={"user_email": "planner@example.com", "role": "DEMAND_PLANNER"}, headers=ADMIN).status_code == 200
    assert c.post("/api/admin/roles", json={"user_email": "planner@example.com", "role": "DEMAND_PLANNER"}, headers=ADMIN).status_code == 409
    assert c.get("/api/me", headers={"X-Forwarded-Email": "planner@example.com"}).json()["data"]["effective_role"] == "DEMAND_PLANNER"
    r = c.post("/api/admin/roles/revoke", json={"user_email": "deployer@example.com", "role": "REPORTING_ADMIN"}, headers=ADMIN)
    assert r.status_code == 409 and "admin" in r.json()["error"]
    audit = c.get("/api/admin/roles", headers=ADMIN).json()["data"]["audit"]
    assert {a["action"] for a in audit} >= {"BOOTSTRAP", "GRANT"}


def test_publish_failure_keeps_status_visible_and_retry_is_possible(env):
    c, jobs = env["client"], env["jobs"]
    q = None
    upload(c, "FY26_P09_Finance_Pack_v1.xlsx")
    for p in c.get("/api/mappings/queue", headers=ADMIN).json()["data"]:
        if p["source_value"] == "Net Revenue USD":
            q = p
    c.post(f"/api/mappings/{q['mapping_id']}/decision", json={"decision": "APPROVE", "reason": "ok"}, headers=ADMIN)
    d = upload(c, "FY26_P09_Finance_Pack_v2_corrected.xlsx").json()["data"]["submission"]
    jobs.complete(d["job_run_id"], ok=False)
    c.post("/api/reconcile", headers=ADMIN)
    s = c.get(f"/api/submissions/{d['submission_id']}", headers=ADMIN).json()["data"]["submission"]
    assert s["status"] == "PUBLISH_FAILED"
    msgs = c.get("/api/notifications", headers=ADMIN).json()["data"]["messages"]
    assert any(m["rule"] == "publish_failed" for m in msgs)
    r = c.post(f"/api/submissions/{d['submission_id']}/publish", headers=ADMIN)
    assert r.status_code == 200
    assert c.post(f"/api/submissions/{d['submission_id']}/publish", headers=ADMIN).status_code == 409   # already publishing


def test_revalidate_after_mapping_approval_clears_the_header_issue(env):
    c = env["client"]
    d = upload(c, "FY26_P09_Finance_Pack_v1.xlsx").json()["data"]
    sid = d["submission"]["submission_id"]
    hdr = next(p for p in c.get("/api/mappings/queue", headers=ADMIN).json()["data"] if p["source_value"] == "Net Revenue USD")
    c.post(f"/api/mappings/{hdr['mapping_id']}/decision", json={"decision": "APPROVE", "reason": "ok"}, headers=ADMIN)
    r = c.post(f"/api/submissions/{sid}/revalidate", headers=ADMIN).json()["data"]
    open_types = {i["issue_type"] for i in r["issues"] if i["status"] == "OPEN" and i["blocking"]}
    assert "Unrecognized column header" not in open_types and "Invalid financial value" in open_types


def test_demo_reset_reseeds_and_triggers_rollback(env):
    c, jobs = env["client"], env["jobs"]
    upload(c, "FY26_P09_Finance_Pack_v1.xlsx")
    assert c.post("/api/admin/reset-demo", json={"confirm": "no"}, headers=ADMIN).status_code == 400
    r = c.post("/api/admin/reset-demo", json={"confirm": "RESET"}, headers=ADMIN)
    assert r.status_code == 200 and r.json()["data"]["restored_period"] == "2026-08"
    subs = c.get("/api/submissions", headers=ADMIN).json()["data"]
    assert {s["submission_id"] for s in subs} == {"FIN-2026-07-V1", "FIN-2026-08-V1", "FIN-2026-08-V2"}
    assert jobs.manifests[-1].endswith(".json") and "rollback" in jobs.manifests[-1]


def test_validation_check_retention_keeps_the_table_bounded(env):
    c, store = env["client"], env["store"]
    for _ in range(5):
        upload(c, "FY26_P09_Finance_Pack_v1.xlsx")
    assert store.count("validation_check") <= 6 * 14
    latest = sorted(store.select("submission"), key=lambda s: s["submitted_at"])[-1]["submission_id"]
    assert store.count("validation_check", {"submission_id": latest}) == 14
