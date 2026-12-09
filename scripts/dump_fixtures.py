"""Dump every GET endpoint payload from the offline app (memory fakes) to frontend/src/test/fixtures/*.json."""
import json, os, pathlib, sys
ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests")); sys.path.insert(0, str(ROOT / "app"))
os.environ["UC13_BACKGROUND"] = "0"; os.environ.setdefault("BOOTSTRAP_ADMINS", "deployer@example.com")
import conftest
from conftest import ADMIN, upload
gen = conftest.env.__wrapped__()
e = next(gen)
c = e["client"]
upload(c, "FY26_P09_Finance_Pack_v1.xlsx")
out = ROOT / "frontend" / "src" / "test" / "fixtures"
paths = {"me": "/api/me", "options": "/api/options", "readiness": "/api/readiness", "monitoring": "/api/monitoring", "submissions": "/api/submissions",
         "submission": "/api/submissions/FIN-2026-09-V1", "exceptions": "/api/exceptions", "mappings": "/api/mappings", "mapping_queue": "/api/mappings/queue",
         "mapping_history": "/api/mappings/history", "kpis": "/api/kpis", "demand_financial": "/api/demand-financial", "quarterly": "/api/quarterly",
         "plan_evolution": "/api/plan-evolution", "decomposition": "/api/decomposition", "base_npi": "/api/base-npi", "adjustments": "/api/adjustments",
         "dq": "/api/dq", "notifications": "/api/notifications", "data_model": "/api/data-model", "roles": "/api/admin/roles", "audit": "/api/admin/audit",
         "settings": "/api/admin/settings", "platform": "/api/platform/resources", "samples": "/api/samples"}
for k, p in paths.items():
    r = c.get(p, headers=ADMIN)
    assert r.status_code == 200, (p, r.status_code, r.text[:300])
    j = r.json()
    (out / f"{k}.json").write_text(json.dumps(j, indent=1, default=str))
    print(f"{k:18s} {r.status_code} source={j.get('source')} bytes={len(r.content)}")
