"""No TODO / FIXME / mock in app code; no hard-coded e-mail addresses in app code or seeds; every UC column commented."""
import pathlib
import re

from uc13.lakebase_schema import LB_TABLES
from uc13.schema_spec import TABLES

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP_FILES = [p for p in list((ROOT / "app" / "uc13").glob("*.py")) + [ROOT / "app" / "app.py", ROOT / "jobs" / "publish_job.py"]] + \
    [p for p in (ROOT / "frontend" / "src").rglob("*.ts*") if "/test/" not in str(p)]


def test_no_placeholders_in_app_code():
    for p in APP_FILES:
        t = p.read_text()
        assert not re.search(r"TODO|FIXME|mock", t), p


def test_no_hard_coded_email_addresses():
    pat = re.compile(r"[A-Za-z0-9._%+-]+@(?!example\.com)[A-Za-z0-9.-]+\.[a-z]{2,}")
    for p in APP_FILES + [ROOT / "databricks.yml"]:
        hits = [h for h in pat.findall(p.read_text()) if not h.endswith(("noreply.local",))]
        assert not hits, (p, hits)


def test_every_table_and_column_has_a_comment():
    for t in TABLES + LB_TABLES:
        assert t["comment"]
        assert all(c[2] for c in t["columns"]), t["name"]
