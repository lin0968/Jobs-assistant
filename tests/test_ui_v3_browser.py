"""UI v3 browser run (scripts/ui_v3_screens.py: headless Chromium against its own fake-model scratch server on
port 7884, no real network). Slow (about a minute) and needs Playwright's Chromium, so it runs only with
VV_BROWSER_TESTS=1:

    VV_BROWSER_TESTS=1 PLAYWRIGHT_BROWSERS_PATH=/workspace/vision-voice-ui/.cache/ms-playwright \\
        .venv/bin/python -m pytest -q tests/test_ui_v3_browser.py
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

pytestmark = pytest.mark.skipif(os.environ.get("VV_BROWSER_TESTS") != "1", reason="set VV_BROWSER_TESTS=1")


def test_ui_v3_screens():
    r = subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "ui_v3_screens.py")], cwd=ROOT,
                       capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr[-2000:]
