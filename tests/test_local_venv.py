"""Tests of scripts/local_venv.py (copy of .venv to the container disk) and of the supervisor's choice of
Python, on small fake trees in a temp dir (the real .venv and /root/.vv-local are not touched).
Run: .venv/bin/python -m pytest -q tests/test_local_venv.py
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "local_venv.py"


@pytest.fixture
def fake(tmp_path):
    """A fake uv Python (version-less symlink like uv's) and a venv pointing at it."""
    base = tmp_path / "uv-python" / "cpython-3.12.99-linux"
    (base / "bin").mkdir(parents=True)
    (base / "lib" / "python3.12").mkdir(parents=True)
    (base / "lib" / "python3.12" / "os_fake.py").write_text("X = 1\n")
    exe = base / "bin" / "python3.12"
    exe.write_text("#!/bin/sh\n"); exe.chmod(0o755)
    alias = tmp_path / "uv-python" / "cpython-3.12-linux"
    alias.symlink_to(base)
    venv = tmp_path / "venv"
    site = venv / "lib" / "python3.12" / "site-packages"
    (site / "pkg").mkdir(parents=True)
    (site / "pkg" / "__init__.py").write_text("Y = 2\n")
    (site / "pkg" / "data.bin").write_bytes(os.urandom(100_000))
    (site / "pkg" / "py2_only.py").write_text("print 'old syntax'\n")  # must not break compileall
    (venv / "bin").mkdir()
    (venv / "bin" / "python").symlink_to(alias / "bin" / "python3.12")
    (venv / "bin" / "python3").symlink_to("python")
    (venv / "pyvenv.cfg").write_text(f"home = {alias / 'bin'}\nversion_info = 3.12\n")
    (venv / ".vv-installed").write_text("cu130 abc\n")
    return tmp_path, venv, base


def run(tmp, venv, *args, **env):
    e = dict(os.environ, VV_LOCAL_DIR=str(tmp / "local"), VV_LOCAL_SRC_VENV=str(venv), VV_LOCAL_COMPILE="0")
    e.update({k: str(v) for k, v in env.items()})
    return subprocess.run([sys.executable, "-I", str(SCRIPT), *args], capture_output=True, text=True, env=e)


def test_copy_layout_and_rewrites(fake):
    tmp, venv, base = fake
    r = run(tmp, venv, "ensure")
    assert r.returncode == 0, r.stderr
    local = tmp / "local"
    assert r.stdout.strip() == str(local / "venv" / "bin" / "python")
    assert os.readlink(local / "venv" / "bin" / "python") == str(local / "python" / "bin" / "python3.12")
    assert os.readlink(local / "venv" / "bin" / "python3") == "python"          # relative link kept
    assert f"home = {local / 'python' / 'bin'}" in (local / "venv" / "pyvenv.cfg").read_text()
    rel = "lib/python3.12/site-packages/pkg/data.bin"
    assert (local / "venv" / rel).read_bytes() == (venv / rel).read_bytes()
    assert os.access(local / "python" / "bin" / "python3.12", os.X_OK)          # mode kept
    assert not list(local.glob(".new-*"))
    assert (venv / "pyvenv.cfg").read_text().startswith(f"home = {tmp / 'uv-python'}")  # source untouched


def test_second_run_reuses_and_change_recopies(fake):
    tmp, venv, _ = fake
    assert run(tmp, venv, "ensure").returncode == 0
    r = run(tmp, venv, "ensure")
    assert r.returncode == 0 and "local copy is current" in r.stderr and "copying" not in r.stderr
    assert run(tmp, venv, "status").stdout.startswith("current")
    (venv / ".vv-installed").write_text("cu130 new\n")                         # packages reinstalled
    assert run(tmp, venv, "status").stdout.startswith("missing or out of date")
    r = run(tmp, venv, "ensure")
    assert r.returncode == 0 and "copying" in r.stderr


def test_not_enough_space_fails_cleanly(fake):
    tmp, venv, _ = fake
    r = run(tmp, venv, "ensure", VV_LOCAL_MARGIN_BYTES=10**18)
    assert r.returncode == 1 and "not enough space" in r.stderr and r.stdout == ""
    local = tmp / "local"
    assert not (local / "venv").exists() and not (local / "python").exists() and not list(local.glob(".new-*"))


def test_compile_makes_pyc_and_drop(fake):
    tmp, venv, _ = fake
    r = run(tmp, venv, "ensure", VV_LOCAL_COMPILE=1)
    assert r.returncode == 0, r.stderr
    local = tmp / "local"
    assert list((local / "venv" / "lib" / "python3.12" / "site-packages" / "pkg" / "__pycache__").glob("__init__.*.pyc"))
    assert list((local / "python" / "lib" / "python3.12" / "__pycache__").glob("os_fake.*.pyc"))
    assert run(tmp, venv, "drop").returncode == 0 and not (local / "venv").exists()


@pytest.mark.skipif(not (ROOT / ".venv" / "bin" / "python").exists(), reason="no .venv")
def test_supervisor_python_choice_and_fallback(fake):
    tmp, venv, _ = fake
    env = dict(os.environ, VV_LOCAL_DIR=str(tmp / "local"), VV_LOCAL_SRC_VENV=str(venv), VV_LOCAL_COMPILE="0",
               VV_RUN_DIR=str(tmp / "run"), VV_LOG_DIR=str(tmp / "logs"))
    sh = ["bash", str(ROOT / "scripts" / "start_runpod.sh"), "_python"]
    r = subprocess.run(sh, capture_output=True, text=True, env=env)
    assert r.stdout.strip() == str(tmp / "local" / "venv" / "bin" / "python") and "container disk" in r.stderr
    subprocess.run([sys.executable, "-I", str(SCRIPT), "drop"], env=env, capture_output=True)
    r = subprocess.run(sh, capture_output=True, text=True, env=dict(env, VV_LOCAL_MARGIN_BYTES="1000000000000000000"))
    assert r.stdout.strip() == str(ROOT / ".venv" / "bin" / "python") and "local copy failed" in r.stderr
    r = subprocess.run(sh, capture_output=True, text=True, env=dict(env, VV_LOCAL_VENV="0"))
    assert r.stdout.strip() == str(ROOT / ".venv" / "bin" / "python") and "local copy" not in r.stderr
