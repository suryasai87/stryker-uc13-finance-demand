"""Presenter reset on the deployed app: re-seed operational tables and roll UC analytics back to the P08 baseline."""
import pathlib, subprocess, sys, time
import requests

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP = "https://stryker-uc13-finance-demand-7474646946702553.aws.databricksapps.com"
S = requests.Session()
S.headers["Authorization"] = "Bearer " + subprocess.run(["sh", str(ROOT / "scripts" / "token.sh")], capture_output=True, text=True, check=True).stdout.strip()
r = S.post(APP + "/api/admin/reset-demo", json={"confirm": "RESET"}, timeout=120)
print("reset:", r.status_code, r.json())
r.raise_for_status()
run_id = r.json()["data"]["run_id"]
t0 = time.time()
while time.time() - t0 < 1500:
    S.post(APP + "/api/reconcile", json={}, timeout=120)
    runs = S.get(APP + "/api/monitoring", timeout=120).json()["data"]["publish_runs"]
    run = next((x for x in runs if x["run_id"] == run_id), None)
    if run and run["status"] != "RUNNING":
        break
    time.sleep(20)
k = S.get(APP + "/api/kpis", timeout=120).json()["data"]
print(f"rollback run {run_id}: {run['status']} after {time.time() - t0:.0f}s; KPI published_period={k['published_period']}")
sys.exit(0 if run["status"] == "SUCCEEDED" and k["published_period"] == "2026-08" else 1)
