"""Production import chain must work without test-only sys.path hacks."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def test_amp_ui_server_imports_from_repo_root_clean_env():
    """Same entry as `python -m amp_ui`: repo root on path, not amp_ui/ alone."""
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    cmd = [sys.executable, "-c", "import amp_ui.server"]
    proc = subprocess.run(
        cmd,
        cwd=str(REPO),
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout


def test_main_module_import_chain():
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    proc = subprocess.run(
        [sys.executable, "-c", "import amp_ui; from amp_ui.server import main; assert callable(main)"],
        cwd=str(REPO),
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout