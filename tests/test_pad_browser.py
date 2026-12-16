"""Kids drawing pad in a real browser, driven by touch input (scripts/pad_screens.py: own stub server on port 7872, headless
Chromium as a tablet, a phone and a desktop). Slow and needs Playwright's Chromium, so the browser part runs only with
VV_UI_BROWSER=1:

    VV_UI_BROWSER=1 PLAYWRIGHT_BROWSERS_PATH=/workspace/vision-voice-ui/.cache/ms-playwright \\
        flock /workspace/.locks/e2e.lock .venv/bin/python -m pytest -q tests/test_pad_browser.py
"""
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
browser = pytest.mark.skipif(os.environ.get("VV_UI_BROWSER") != "1", reason="set VV_UI_BROWSER=1")


@browser
@pytest.mark.parametrize("device", ["tablet", "portrait", "phone", "desktop", "kids", "sizes", "errors"])
def test_pad_screens(device, tmp_path):
    r = subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "pad_screens.py"), "--only", device, "--shots", str(tmp_path)],
                       cwd=ROOT, capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr[-2000:]


def test_pad_files_respect_the_csp():
    """No inline styles or handlers in the markup strings, no outside addresses (script-src / style-src 'self')."""
    for name in ("pad.js", "sections/draw.js"):
        js = (ROOT / "static" / name).read_text(encoding="utf-8")
        assert not re.search(r"""style=["'\\]|\son\w+=["']|javascript:""", js), name
        assert set(re.findall(r"https?://[^\s\"']+", js)) <= {"http://www.w3.org/2000/svg"}, name
    css = (ROOT / "static" / "pad.css").read_text(encoding="utf-8")
    assert "url(" not in css and "@import" not in css


def test_pad_strings_have_both_languages():
    js = (ROOT / "static" / "pad.js").read_text(encoding="utf-8")
    table = js[js.index("const STRINGS = {"):js.index("if (W.VVI18n && W.VVI18n.add)")]
    entries = re.findall(r'"(pad\.[\w.]+)": \{ en: "([^"]+)", zh: "([^"]+)" \}', table)
    assert len(entries) > 40 and len(entries) == table.count('"pad.')
    assert all(re.search(r"[\u4e00-\u9fff]", zh) for _, _, zh in entries)
    known = {k for k, _, _ in entries}
    used = set(re.findall(r'"(pad\.[a-zA-Z]+(?:\.[a-z]+)?)"', js[js.index("if (W.VVI18n && W.VVI18n.add)"):]))
    assert used <= known, used - known
