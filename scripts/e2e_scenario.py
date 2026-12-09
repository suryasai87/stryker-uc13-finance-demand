"""§13 end-to-end scenario against the DEPLOYED app, with DB effects verified in Lakebase and Unity Catalog.

  bad workbook -> exceptions + feedback in the outbox -> mapping owner approves the new header (and rejects the
  bogus franchise) -> corrected workbook -> validation passes -> publish job succeeds -> analytics reflect P09 ->
  completion notification -> demand planner certifies -> readiness READY; plus the waterfall reconciling to the cent.
Personas are walked with the bootstrap admin's "view as role" header (X-View-As-Role).
"""
import json, pathlib, subprocess, sys, time

import requests

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from lb_query import query as lb  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP = "https://stryker-uc13-finance-demand-7474646946702553.aws.databricksapps.com"
TOK = subprocess.run(["sh", str(ROOT / "scripts" / "token.sh")], capture_output=True, text=True, check=True).stdout.strip()
S = requests.Session()
S.headers["Authorization"] = f"Bearer {TOK}"
SCHEMA = "stryker_uc13_finance_demand"
EVID = []


def log(msg):
    print(msg, flush=True)
    EVID.append(msg)


def call(method, path, role=None, **kw):
    h = {"X-View-As-Role": role} if role else {}
    r = S.request(method, APP + path, headers=h, timeout=180, **kw)
    return r.status_code, (r.json() if r.headers.get("content-type", "").startswith("application/json") else r.text)


def upload(name, role="FINANCE_SUBMITTER", period="2026-09"):
    with open(ROOT / "app" / "samples" / name, "rb") as fh:
        return call("POST", "/api/submissions", role, files={"file": (name, fh.read())}, data={"period": period})


def uc(sql):
    out = subprocess.run([str(ROOT / ".venv" / "bin" / "python"), str(ROOT / "scripts" / "sql.py"), sql], capture_output=True, text=True, env={
        **__import__("os").environ, "DATABRICKS_CONFIG_PROFILE": ""})
    return out.stdout.strip().splitlines()


def main():
    code, me = call("GET", "/api/me")
    assert code == 200 and me["data"]["is_admin"], me
    log(f"[0] identity {me['data']['email']} roles={me['data']['roles']} bootstrap_admin={me['data']['bootstrap_admin']}")
    code, k = call("GET", "/api/kpis")
    p_before = k["data"]["published_period"]
    log(f"[0] before: KPI published_period={p_before}, source={k['source']}")

    # 1. bad workbook
    code, d = upload("FY26_P09_Finance_Pack_v1.xlsx")
    assert code == 200, d
    sub1 = d["data"]["submission"]
    assert sub1["status"] == "VALIDATION_FAILED", sub1["status"]
    blocking = [i for i in d["data"]["issues"] if i["blocking"]]
    log(f"[1] uploaded {sub1['file_name']} -> {sub1['submission_id']} {sub1['status']}, {sub1['blocking_issues']} blocking / {sub1['total_issues']} findings")
    for i in blocking:
        log(f"      {i['worksheet']:16s} | {i['issue_type']:28s} | expected: {i['expected'][:48]:48s} | received: {i['received']} | {i['severity']}")
    kinds = {(i["worksheet"], i["issue_type"]) for i in blocking}
    for k_ in [("Actuals", "Unrecognized column header"), ("Budget", "Invalid financial value"), ("Projection", "Missing mandatory column"),
               ("Finance Summary", "Unmapped value")]:
        assert k_ in kinds, k_
    code, n = call("GET", "/api/notifications")
    fb = [m for m in n["data"]["messages"] if m["related_id"] == sub1["submission_id"] and m["rule"] == "exception_feedback"]
    assert fb and all(m["status"] == "SIMULATED" for m in fb), fb
    log(f"[1] feedback in outbox: {len(fb)} message(s): " + "; ".join(f"{m['channel']} to {m['recipients']} '{m['subject']}' [{m['status']}]" for m in fb))
    assert "#REF!" in fb[-1]["body"] or "#REF!" in fb[0]["body"]

    # 2. mapping owner decisions (and a role check)
    code, q = call("GET", "/api/mappings/queue")
    hdr = next(p for p in q["data"] if p["source_value"] == "Net Revenue USD")
    fr = next(p for p in q["data"] if p["source_value"] == "Ortho & Spine")
    code, denied = call("POST", f"/api/mappings/{hdr['mapping_id']}/decision", "DEMAND_PLANNER", json={"decision": "APPROVE"})
    assert code == 403, (code, denied)
    log(f"[2] demand planner approving -> HTTP {code} ({denied['error']})")
    code, a = call("POST", f"/api/mappings/{hdr['mapping_id']}/decision", "MAPPING_OWNER",
                   json={"decision": "APPROVE", "reason": "Finance renamed Net Sales to Net Revenue in the FY26 template", "expected_version": hdr["version"]})
    assert code == 200 and a["data"]["status"] == "APPROVED", a
    code, rj = call("POST", f"/api/mappings/{fr['mapping_id']}/decision", "MAPPING_OWNER",
                    json={"decision": "REJECT", "reason": "Not an approved franchise; Finance to use 'Orthopaedics'"})
    assert code == 200 and rj["data"]["status"] == "REJECTED", rj
    log(f"[2] mapping owner: APPROVED #{hdr['mapping_id']} 'Net Revenue USD' -> '{a['data']['canonical_value']}'; REJECTED #{fr['mapping_id']} 'Ortho & Spine'")

    # 3. corrected workbook
    code, d2 = upload("FY26_P09_Finance_Pack_v2_corrected.xlsx")
    assert code == 200, d2
    sub2 = d2["data"]["submission"]
    log(f"[3] uploaded {sub2['file_name']} -> {sub2['submission_id']} {sub2['status']}, {sub2['blocking_issues']} blocking; run {sub2['job_run_id']}")
    assert sub2["status"] == "PUBLISHING" and sub2["blocking_issues"] == 0, sub2
    alias_info = [i for i in d2["data"]["issues"] if i["issue_type"] == "Recognised alias" and i["received"] == "Net Revenue USD"]
    assert alias_info
    log(f"[3] {alias_info[0]['description']}")
    code, v1 = call("GET", f"/api/submissions/{sub1['submission_id']}")
    assert v1["data"]["submission"]["status"] == "SUPERSEDED"
    log(f"[3] {sub1['submission_id']} -> {v1['data']['submission']['status']} (superseded_by {v1['data']['submission']['superseded_by']}); "
        f"its issues now: {sorted({i['status'] for i in v1['data']['issues']})}")

    # 4. wait for the publish job
    t0 = time.time()
    while True:
        call("POST", "/api/reconcile")
        code, s = call("GET", f"/api/submissions/{sub2['submission_id']}")
        st = s["data"]["submission"]["status"]
        if st in ("PUBLISHED", "PUBLISH_FAILED"):
            break
        if time.time() - t0 > 1500:
            raise SystemExit("publish did not finish in 25 min")
        time.sleep(20)
    run = s["data"]["runs"][0]
    log(f"[4] publish run {run['run_id']} {run['status']} after {time.time() - t0:.0f}s: {run['message']}")
    assert st == "PUBLISHED", s["data"]["submission"]
    log(f"[4] stages: cleanse={s['data']['submission']['cleansing_status']} format={s['data']['submission']['format_status']} "
        f"mapping={s['data']['submission']['mapping_status']} dq={s['data']['submission']['dq_status']} publish={s['data']['submission']['publish_status']}")

    # 5. analytics reflect P09
    code, k2 = call("GET", "/api/kpis?month=2026-09&view=MTD")
    sales = next(x for x in k2["data"]["kpis"] if x["code"] == "SALES")
    assert k2["data"]["published_period"] == "2026-09" and sales["value"]
    log(f"[5] KPI: published_period {p_before} -> {k2['data']['published_period']}; Sep MTD sales {sales['value']:,.2f} vs budget {sales['budget']:,.2f} ({sales['var_budget_pct']:+.2%}); source={k2['source']}")
    code, df = call("GET", "/api/demand-financial")
    log(f"[5] Demand vs Financial: finance validated through {df['data']['fin_published_period']}; FY outlook {df['data']['fy']['fy_outlook']:,.2f} vs projection "
        f"{df['data']['fy']['projection']:,.2f} ({df['data']['fy']['dp_vs_projection_pct']:+.2%})")
    assert df["data"]["fin_published_period"] == "2026-09"
    code, dq = call("GET", "/api/dq")
    log(f"[5] DQ run {dq['data']['latest_run']['publish_run_id']}: {dq['data']['summary']}")
    assert dq["data"]["summary"]["fail"] == 0 and dq["data"]["latest_run"]["publish_run_id"] == run["run_id"]
    code, dec = call("GET", "/api/decomposition?comparison=L1_L0")
    log(f"[5] Waterfall {dec['data']['comparison_label']} (reconciles={dec['data']['reconciles']}, residual {dec['data']['residual']:.2f}):")
    for st_ in dec["data"]["steps"]:
        log(f"      {st_['label']:28s} {st_['value']:>20,.2f}   ({st_['value'] / 1e6:+,.1f}M)")
    assert dec["data"]["reconciles"] and dec["data"]["residual"] == 0
    code, adj = call("GET", "/api/adjustments?submission=L0&quarter=Q4&franchise=MSNT")
    log(f"[5] Adjustments L0/Q4/MedSurg: without {adj['data']['plan_without_adj']:,.2f} + adjustments {adj['data']['adjustments']:,.2f} = with {adj['data']['plan_with_adj']:,.2f} (reconciles={adj['data']['reconciles']})")
    code, n2 = call("GET", "/api/notifications")
    done = [m for m in n2["data"]["messages"] if m["rule"] == "publish_completed" and m["related_id"] == sub2["submission_id"]]
    assert done
    log(f"[5] completion notifications: " + "; ".join(f"{m['channel']} '{m['subject']}' [{m['status']}]" for m in done))

    # 6. owner certification -> readiness
    code, c = call("POST", "/api/datasets/certify-owned", "DEMAND_PLANNER", json={"period": "2026-09"})
    assert code == 200, c
    code, rd = call("GET", "/api/readiness")
    q1 = rd["data"]["q1_ready"]
    log(f"[6] planner certified {len(c['data'])} dataset(s); readiness: {q1['verdict']} for {q1['current_period']} (reasons={q1['reasons']}, notes={q1['notes']})")
    assert q1["ready"], q1

    # 7. DB effects
    rows = lb(f'SELECT submission_id, version, status, dq_status, publish_status, job_run_id FROM "{SCHEMA}".submission WHERE reporting_period = %s ORDER BY version', ["2026-09"])
    log("[7] Lakebase submission rows: " + "; ".join(f"{r['submission_id']} {r['status']} dq={r['dq_status']} run={r['job_run_id']}" for r in rows))
    ch = lb(f'SELECT mapping_id, action, actor, reason FROM "{SCHEMA}".mapping_change WHERE mapping_id = ANY(%s) ORDER BY change_id', [[hdr["mapping_id"], fr["mapping_id"]]])
    log("[7] Lakebase mapping_change: " + "; ".join(f"#{r['mapping_id']} {r['action']} by {r['actor']}" for r in ch))
    ev = lb(f'SELECT stage, status FROM "{SCHEMA}".submission_event WHERE submission_id = %s ORDER BY event_id', [sub2["submission_id"]])
    log("[7] Lakebase events " + sub2["submission_id"] + ": " + " -> ".join(f"{r['stage']}:{r['status']}" for r in ev))
    ucr = uc(f"SELECT publish_run_id, status, reporting_period, checks_passed, checks_failed FROM serverless_stable_bico5u_catalog.{SCHEMA}.ops_publish_runs WHERE publish_run_id = '{run['run_id']}'")
    log("[7] UC ops_publish_runs: " + " / ".join(ucr[1:]))
    sep = uc(f"SELECT count(*), sum(net_sales) FROM serverless_stable_bico5u_catalog.{SCHEMA}.silver_fin_actuals_fy2026 WHERE month = '2026-09'")
    log("[7] UC silver_fin_actuals_fy2026 Sep rows/sum: " + sep[-1])
    (ROOT / "docs" / "e2e_evidence.txt").write_text("\n".join(EVID) + "\n")
    log("E2E PASSED")


if __name__ == "__main__":
    main()
