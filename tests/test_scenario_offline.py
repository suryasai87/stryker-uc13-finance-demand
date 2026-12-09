"""The §13 end-to-end scenario through the HTTP API with offline fakes."""
from conftest import ADMIN, upload


def test_section13_scenario(env):
    c, store, jobs = env["client"], env["store"], env["jobs"]
    r = upload(c, "FY26_P09_Finance_Pack_v1.xlsx")
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    assert d["submission"]["status"] == "VALIDATION_FAILED"
    kinds = {(i["worksheet"], i["issue_type"]) for i in d["issues"] if i["blocking"]}
    assert ("Actuals", "Unrecognized column header") in kinds
    assert ("Budget", "Invalid financial value") in kinds
    assert ("Projection", "Missing mandatory column") in kinds
    assert ("Finance Summary", "Unmapped value") in kinds
    out = c.get("/api/notifications", headers=ADMIN).json()["data"]["messages"]
    assert any(m["rule"] == "exception_feedback" and m["status"] == "SIMULATED" and "#REF!" in m["body"] for m in out)
    q = c.get("/api/mappings/queue", headers=ADMIN).json()["data"]
    hdr = next(p for p in q if p["source_value"] == "Net Revenue USD")
    fr = next(p for p in q if p["source_value"] == "Ortho & Spine")
    assert c.post(f"/api/mappings/{hdr['mapping_id']}/decision", json={"decision": "APPROVE", "reason": "Finance renamed the measure"}, headers=ADMIN).status_code == 200
    assert c.post(f"/api/mappings/{fr['mapping_id']}/decision", json={"decision": "REJECT", "reason": "Not a franchise"}, headers=ADMIN).status_code == 200
    r2 = upload(c, "FY26_P09_Finance_Pack_v2_corrected.xlsx")
    d2 = r2.json()["data"]
    assert d2["submission"]["status"] == "PUBLISHING", d2["submission"]
    assert not [i for i in d2["issues"] if i["blocking"]]
    v1 = c.get("/api/submissions/FIN-2026-09-V1", headers=ADMIN).json()["data"]
    assert v1["submission"]["status"] == "SUPERSEDED"
    assert all(i["status"] != "OPEN" for i in v1["issues"])
    run_id = d2["submission"]["job_run_id"]
    jobs.complete(run_id, ok=True)
    c.post("/api/reconcile", headers=ADMIN)
    d3 = c.get("/api/submissions/FIN-2026-09-V2", headers=ADMIN).json()["data"]
    assert d3["submission"]["status"] == "PUBLISHED"
    msgs = c.get("/api/notifications", headers=ADMIN).json()["data"]["messages"]
    assert any(m["rule"] == "publish_completed" and m["related_id"] == "FIN-2026-09-V2" for m in msgs)
    dup = upload(c, "FY26_P09_Finance_Pack_v2_corrected.xlsx").json()["data"]
    assert dup["submission"]["status"] == "VALIDATION_FAILED"
    assert any(i["issue_type"] == "Duplicate submission" for i in dup["issues"])
