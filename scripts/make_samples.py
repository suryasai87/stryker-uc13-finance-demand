"""Write the sample finance-pack workbooks to app/samples/ (deterministic)."""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from uc13 import sample_workbooks  # noqa: E402

out = ROOT / "app" / "samples"
out.mkdir(parents=True, exist_ok=True)
for name, content in sample_workbooks.build_all().items():
    (out / name).write_bytes(content)
    print(f"wrote {name} ({len(content):,} bytes)")
