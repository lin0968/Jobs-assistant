""".github/workflows/token-expiry.yml: YAML structure, and its check script run with a fake curl (no network)."""
import datetime as dt
import os
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
WF = yaml.safe_load((ROOT / ".github" / "workflows" / "token-expiry.yml").read_text())
ON = WF.get("on", WF.get(True))
STEP = WF["jobs"]["check"]["steps"][0]


def test_structure():
    assert "workflow_dispatch" in ON and len(ON["schedule"]) == 1
    assert WF["permissions"] == {} and WF["jobs"]["check"]["permissions"] == {}
    assert "${{" not in STEP["run"]
    assert STEP["env"]["TOKEN"] == "${{ secrets.RELEASES_TOKEN }}"


def _run(tmp_path, status, expiry, token="tok-placeholder"):
    fake = tmp_path / "bin"
    fake.mkdir(exist_ok=True)
    hdr = f"HTTP/2 {status}\r\ncontent-type: application/json\r\n"
    if expiry:
        hdr += f"github-authentication-token-expiration: {expiry}\r\n"
    (fake / "curl").write_text("#!/bin/sh\nprintf '%s\\r\\n' \"$FAKE_HEADERS\"\n")
    (fake / "curl").chmod(0o755)
    env = {"PATH": f"{fake}:/usr/bin:/bin", "FAKE_HEADERS": hdr, "TOKEN": token, "WARN_DAYS": "30",
           "RELEASES_REPO": "owner/repo"}
    return subprocess.run(["bash", "-c", STEP["run"]], capture_output=True, text=True, env=env, timeout=30)


def _in_days(n):
    return (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=n)).strftime("%Y-%m-%d %H:%M:%S UTC")


def test_far_expiry_passes(tmp_path):
    r = _run(tmp_path, 200, _in_days(200))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "expires in 199 day" in r.stdout or "expires in 200 day" in r.stdout
    assert "tok-placeholder" not in r.stdout + r.stderr


def test_near_expiry_fails(tmp_path):
    r = _run(tmp_path, 200, _in_days(10))
    assert r.returncode == 1 and "renew it" in r.stdout


def test_rejected_token_fails(tmp_path):
    r = _run(tmp_path, 401, None)
    assert r.returncode == 1 and "HTTP 401" in r.stdout


def test_no_expiry_header_passes(tmp_path):
    assert _run(tmp_path, 200, None).returncode == 0


def test_missing_token_fails(tmp_path):
    assert _run(tmp_path, 200, _in_days(200), token="").returncode == 1
