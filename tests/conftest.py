import os
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "tests"))
os.environ.setdefault("UC13_BACKGROUND", "0")
os.environ.setdefault("BOOTSTRAP_ADMINS", "deployer@example.com")

from fastapi.testclient import TestClient  # noqa: E402

from uc13.config import HISTORY, Config  # noqa: E402
from fakes import FakeJobRunner, MemoryFiles  # noqa: E402
from uc13.platform import MemoryWarehouse  # noqa: E402
from uc13.server import Ctx, create_app  # noqa: E402
from uc13.store import MemoryStore  # noqa: E402

SAMPLES = ROOT / "app" / "samples"
ADMIN = {"X-Forwarded-Email": "deployer@example.com"}


@pytest.fixture()
def env():
    cfg = Config()
    files = MemoryFiles()
    for h in HISTORY:
        files.put(cfg.original_path(h["period"], h["submission_id"], h["file"]), (SAMPLES / h["file"]).read_bytes())
    store, jobs, wh = MemoryStore(), FakeJobRunner(), MemoryWarehouse()
    ctx = Ctx(cfg, store=store, files=files, jobs=jobs, uc=wh, wc=lambda: None, fallback_store=None, fallback_uc=wh)
    app = create_app(ctx, background=False)
    client = TestClient(app, raise_server_exceptions=False)
    client.__enter__()
    yield {"cfg": cfg, "ctx": ctx, "client": client, "store": store, "jobs": jobs, "files": files, "wh": wh}
    client.__exit__(None, None, None)


def upload(client, name, period="2026-09", headers=ADMIN):
    with open(SAMPLES / name, "rb") as fh:
        return client.post("/api/submissions", files={"file": (name, fh.read(), "application/octet-stream")},
                           data={"period": period}, headers=headers)
