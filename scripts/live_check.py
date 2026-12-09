"""Live check: every /api GET the UI calls returns 200 with real data (source != synthetic) on the deployed app."""
import json, subprocess, sys, urllib.request

APP = "https://stryker-uc13-finance-demand-7474646946702553.aws.databricksapps.com"
TOK = subprocess.run(["sh", "scripts/token.sh"], capture_output=True, text=True, check=True).stdout.strip()
PATHS = ["/api/health", "/api/me", "/api/options", "/api/platform/resources", "/api/readiness", "/api/monitoring", "/api/submissions",
         "/api/exceptions", "/api/mappings", "/api/mappings/queue", "/api/mappings/history", "/api/kpis", "/api/kpis?view=FY&by=country",
         "/api/kpis?view=QTD&region=EMEA", "/api/demand-financial", "/api/demand-financial?adjusted=false&by=bu", "/api/quarterly",
         "/api/plan-evolution", "/api/decomposition", "/api/decomposition?comparison=L2_L0&franchise=ORTHO", "/api/base-npi",
         "/api/adjustments", "/api/adjustments?submission=L1&quarter=ALL", "/api/dq", "/api/notifications", "/api/data-model",
         "/api/admin/roles", "/api/admin/audit", "/api/admin/settings", "/api/samples"]
extra = sys.argv[1:]
bad = 0
for p in PATHS + extra:
    req = urllib.request.Request(APP + p, headers={"Authorization": f"Bearer {TOK}"})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            code, body = r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        code, body = e.code, {}
    src = body.get("source") if isinstance(body, dict) else None
    ok = code == 200 and src not in ("synthetic", "unavailable") and (body.get("data") is not None or p == "/api/health")
    bad += not ok
    print(f"{'OK ' if ok else 'BAD'} {code} source={src!s:22s} {p}")
print(f"{len(PATHS) + len(extra) - bad}/{len(PATHS) + len(extra)} endpoints OK")
sys.exit(1 if bad else 0)
