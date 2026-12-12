"""releases-repo/scripts/endpoint.py: pod selection, URL validation, health check and server.json writing, with a
fake RunPod API response (no network)."""
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "releases-repo" / "scripts" / "endpoint.py"
spec = importlib.util.spec_from_file_location("vv_endpoint_script", SCRIPT)
ep = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ep)

GOOD_ID = "72lwo5o5646px7"
FAKE_PODS = [
    {"id": "aaaaaaaaaaaaaa", "name": "vv-dev", "desiredStatus": "RUNNING"},
    {"id": "bbbbbbbbbbbbbb", "name": "vv-serving", "desiredStatus": "EXITED"},
    {"id": GOOD_ID, "name": "vv-serving", "desiredStatus": "RUNNING", "costPerHr": 0.25},
]


@pytest.mark.parametrize("shape", [lambda p: p, lambda p: {"pods": p}, lambda p: {"data": p}])
def test_select_running_named_pod(shape):
    pods = ep.pods_from_response(shape(FAKE_PODS))
    assert ep.select_pod_id(pods, "vv-serving") == GOOD_ID
    assert ep.build_url(GOOD_ID) == f"https://{GOOD_ID}-7870.proxy.runpod.net"


def test_select_none_or_ambiguous():
    assert ep.select_pod_id(FAKE_PODS, "other") is None
    assert ep.select_pod_id([p for p in FAKE_PODS if p["id"] != GOOD_ID], "vv-serving") is None
    two = FAKE_PODS + [{"id": "cccccccccccccc", "name": "vv-serving", "desiredStatus": "RUNNING"}]
    assert ep.select_pod_id(two, "vv-serving") is None
    assert ep.select_pod_id([], "vv-serving") is None


@pytest.mark.parametrize("bad_id", ["", "short", "UPPERCASEID123", "abc.evil.com/x", "a" * 21, "abcdefgh/../x"])
def test_select_rejects_bad_ids(bad_id):
    assert ep.select_pod_id([{"id": bad_id, "name": "vv-serving", "desiredStatus": "RUNNING"}], "vv-serving") is None


def test_bad_response_shape():
    with pytest.raises(ValueError):
        ep.pods_from_response({"error": "unauthorized"})


@pytest.mark.parametrize("url,ok", [
    (f"https://{GOOD_ID}-7870.proxy.runpod.net", True),
    ("https://abcdefgh-7870.proxy.runpod.net", True),
    (f"http://{GOOD_ID}-7870.proxy.runpod.net", False),
    (f"https://{GOOD_ID}-7871.proxy.runpod.net", False),
    (f"https://{GOOD_ID}-7870.proxy.runpod.net/", False),
    (f"https://{GOOD_ID}-7870.proxy.runpod.net.evil.com", False),
    (f"https://evil.com/{GOOD_ID}-7870.proxy.runpod.net", False),
    (f"https://{GOOD_ID}-7870.proxy.runpod.net\n", False),
    ("https://abc-7870.proxy.runpod.net", False),
    (None, False),
])
def test_valid_url(url, ok):
    assert ep.valid_url(url) is ok


def test_healthz_retries_and_succeeds():
    codes = iter([503, 0, 200])
    calls = []
    assert ep.healthz(f"https://{GOOD_ID}-7870.proxy.runpod.net",
                      status_fn=lambda u, t: calls.append((u, t)) or next(codes), sleep=lambda s: None)
    assert calls[0] == (f"https://{GOOD_ID}-7870.proxy.runpod.net/healthz", 20)
    assert len(calls) == 3


def test_healthz_fails_after_three():
    calls = []
    assert not ep.healthz(f"https://{GOOD_ID}-7870.proxy.runpod.net",
                          status_fn=lambda u, t: calls.append(u) or 503, sleep=lambda s: None)
    assert len(calls) == 3


def test_healthz_refuses_invalid_url():
    assert not ep.healthz("https://evil.example", status_fn=lambda u, t: pytest.fail("called"), sleep=lambda s: None)


def test_write_server_json(tmp_path):
    url = f"https://{GOOD_ID}-7870.proxy.runpod.net"
    assert ep.write_server_json(tmp_path, url) is True
    for rel in ("server.json", "docs/server.json"):
        assert json.loads((tmp_path / rel).read_text()) == {"server": url}
    assert ep.write_server_json(tmp_path, url) is False  # unchanged -> no commit
    (tmp_path / "docs" / "server.json").write_text('{"server": "https://old0000000-7870.proxy.runpod.net"}\n')
    assert ep.write_server_json(tmp_path, url) is True
    with pytest.raises(ValueError):
        ep.write_server_json(tmp_path, "https://evil.example")


def _run(args, tmp_path, env_extra=None):
    out = tmp_path / "gh_output"
    env = {"PATH": "/usr/bin:/bin", "GITHUB_OUTPUT": str(out), **(env_extra or {})}
    r = subprocess.run([sys.executable, "-I", str(SCRIPT), *args], capture_output=True, text=True, env=env,
                       timeout=30)
    return r, (out.read_text() if out.exists() else "")


def test_cli_select_with_fake_api(tmp_path):
    api = tmp_path / "api.json"
    api.write_text(json.dumps(FAKE_PODS))
    r, out = _run(["select", "--api-json", str(api)], tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    assert out == f"url=https://{GOOD_ID}-7870.proxy.runpod.net\n"
    assert "costPerHr" not in r.stdout and "0.25" not in r.stdout  # nothing from the API body is printed

    r, out = _run(["select", "--api-json", str(api)], tmp_path / "x", {"VV_POD_NAME": "missing"})
    assert r.returncode == 1 and "no single RUNNING pod" in r.stdout


def test_cli_select_needs_key(tmp_path):
    r, _ = _run(["select"], tmp_path)
    assert r.returncode == 2 and "RUNPOD_RO_KEY is not set" in r.stdout


def test_cli_write(tmp_path):
    url = f"https://{GOOD_ID}-7870.proxy.runpod.net"
    r, out = _run(["write", url, "--root", str(tmp_path)], tmp_path)
    assert r.returncode == 0 and out == "changed=true\n"
    r, _ = _run(["write", "https://evil.example", "--root", str(tmp_path)], tmp_path)
    assert r.returncode == 1
