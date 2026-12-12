"""Mobile layout browser run (scripts/ui_mobile_screens.py: headless Chromium at 360x740 and 390x844, light and
dark, against its own fake-model scratch server on port 7879, no real network). Slow and needs Playwright's
Chromium, so it runs only with VV_UI_BROWSER=1:

    VV_UI_BROWSER=1 PLAYWRIGHT_BROWSERS_PATH=/workspace/vision-voice-ui/.cache/ms-playwright \\
        .venv/bin/python -m pytest -q tests/test_ui_mobile_browser.py
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

pytestmark = pytest.mark.skipif(os.environ.get("VV_UI_BROWSER") != "1", reason="set VV_UI_BROWSER=1")


def test_ui_mobile_screens():
    r = subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "ui_mobile_screens.py")], cwd=ROOT,
                       capture_output=True, text=True, timeout=900)
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr[-2000:]
