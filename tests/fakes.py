"""Offline test doubles for the platform adapters (UC volume files, the publish job)."""
from uc13.platform import PlatformUnavailable


class MemoryFiles:
    def __init__(self):
        self.files: dict[str, bytes] = {}
        self.fail = False

    def put(self, path, content):
        if self.fail:
            raise PlatformUnavailable("memory files unavailable")
        self.files[path] = content

    def get(self, path):
        if self.fail or path not in self.files:
            raise PlatformUnavailable(f"not found: {path}")
        return self.files[path]


class FakeJobRunner:
    """Offline twin: runs nothing, completes on demand (tests drive ``complete``)."""

    def __init__(self):
        self.runs: dict[str, dict] = {}
        self.manifests: list[str] = []
        self.fail = False
        self._n = 1000

    def run(self, manifest_path):
        if self.fail:
            raise PlatformUnavailable("fake job unavailable")
        self._n += 1
        rid = str(self._n)
        self.runs[rid] = {"terminal": False, "life_cycle": "RUNNING", "result": None, "message": "", "url": f"https://job/{rid}", "tasks": []}
        self.manifests.append(manifest_path)
        return rid

    def complete(self, run_id, ok=True):
        self.runs[run_id].update({"terminal": True, "life_cycle": "TERMINATED", "result": "SUCCESS" if ok else "FAILED"})

    def state(self, run_id):
        if run_id not in self.runs:
            raise PlatformUnavailable("unknown run")
        return dict(self.runs[run_id])
