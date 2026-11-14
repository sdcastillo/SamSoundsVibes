"""Short phone URLs: /c and /v redirects."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

_REDIRECT_CHECKS = r"""
import sys
from unittest.mock import MagicMock

sys.modules["sounddevice"] = MagicMock()

from fastapi.testclient import TestClient

import amp_ui.server as server_module

app = server_module.app
client = TestClient(app)

r = client.get("/c", follow_redirects=False)
assert r.status_code == 307, r.status_code
assert r.headers.get("location") == "/crowd"

r = client.get("/c?v=9", follow_redirects=False)
assert r.headers.get("location") == "/crowd?v=9"

r = client.get("/v", follow_redirects=False)
assert r.headers.get("location") == "/crowd#video-take"

r = client.get("/v?cache=1", follow_redirects=False)
assert r.headers.get("location") == "/crowd?cache=1#video-take"

r = client.get("/crowd")
assert r.status_code == 200
assert "Video Take" in r.text
print("redirects_ok")
"""


def test_short_url_redirects_subprocess():
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    proc = subprocess.run(
        [sys.executable, "-c", _REDIRECT_CHECKS],
        cwd=str(REPO),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    assert "redirects_ok" in proc.stdout


def test_start_script_prints_mdns_short_url():
    text = (REPO / "scripts/start-amp-ui.sh").read_text(encoding="utf-8")
    assert ".local:" in text
    assert "/c" in text
    assert "/v" in text