"""Server must start when python-multipart is absent (degraded upload only)."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

_IMPORT_WITHOUT_MULTIPART = r"""
import importlib.util
import sys

_real_find = importlib.util.find_spec

def _no_multipart(name, package=None):
    if name == "multipart":
        return None
    return _real_find(name, package)

importlib.util.find_spec = _no_multipart

import amp_ui.server as srv

assert srv.MULTIPART_AVAILABLE is False, "expected degraded multipart"
paths = {getattr(r, "path", "") for r in srv.app.routes}
assert "/api/status" in paths
assert "/api/video/{take_id}/upload" in paths
print("degraded_ok")
"""


def test_server_imports_when_multipart_blocked_subprocess():
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    proc = subprocess.run(
        [sys.executable, "-c", _IMPORT_WITHOUT_MULTIPART],
        cwd=str(REPO),
        env=env,
        capture_output=True,
        text=True,
        timeout=45,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    assert "degraded_ok" in proc.stdout


def test_server_multipart_available_when_installed():
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    proc = subprocess.run(
        [sys.executable, "-c", "import amp_ui.server as s; assert s.MULTIPART_AVAILABLE"],
        cwd=str(REPO),
        env=env,
        capture_output=True,
        text=True,
        timeout=45,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout


def test_start_amp_ui_sh_syncs_requirements_via_stamp():
    text = (REPO / "scripts/start-amp-ui.sh").read_text(encoding="utf-8")
    assert ".req_stamp" in text
    assert "compute_req_stamp" in text
    assert "requirements-amp-ui.txt" in text