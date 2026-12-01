"""Keep a copy of .venv (and the Python it uses) on the pod's container disk, for a fast app start.

Why: the RunPod network volume (/workspace, MooseFS over FUSE) costs ~9 ms per file open, and Python/vLLM
start-up opens tens of thousands of files (twice: the vLLM engine is a second process). Measured on an L4
pod (2026-12-01): 603 s from start to "models loaded" with .venv on the volume. The container disk is a
normal local disk, but it is reset at every pod start, so the copy is made again once per pod start (app
restarts reuse it). After copying, the copy is byte-compiled once (.pyc), because the venv has none and the
app runs with PYTHONDONTWRITEBYTECODE=1 (otherwise every start recompiles torch/vLLM from source).

    local_venv.py ensure   make or refresh the copy if needed; print the local python path on stdout
                           (exit 0), or exit 1 (the caller then runs from the volume)
    local_venv.py status   say whether the copy is present and current
    local_venv.py drop     delete the copy

Environment: VV_LOCAL_DIR (default /root/.vv-local), VV_LOCAL_SRC_VENV (default <project>/.venv),
VV_LOCAL_COPY_THREADS (default 32), VV_LOCAL_COMPILE (default 1), VV_LOCAL_MARGIN_BYTES (free space to
keep after the copy, default 2 GB). Progress goes to stderr.
Standard library only; run with -I.
"""
from __future__ import annotations

import compileall
import concurrent.futures as cf
import fcntl
import hashlib
import json
import os
import shutil
import stat
import sys
import time
import warnings
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
LOCAL = Path(os.environ.get("VV_LOCAL_DIR", "/root/.vv-local"))
SRC_VENV = Path(os.environ.get("VV_LOCAL_SRC_VENV", str(APP / ".venv")))
THREADS = int(os.environ.get("VV_LOCAL_COPY_THREADS", "32"))
COMPILE = os.environ.get("VV_LOCAL_COMPILE", "1") == "1"
MARGIN = int(os.environ.get("VV_LOCAL_MARGIN_BYTES", str(2 * 1024**3)))  # keep 2 GB free after the copy
STAMP_VERSION = 1


def note(msg: str) -> None:
    print(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} [local-venv] {msg}", file=sys.stderr, flush=True)


def venv_home(venv: Path, resolve: bool = True) -> Path:
    """Base Python's bin directory from pyvenv.cfg (resolved by default: uv uses a version-less symlink)."""
    for line in (venv / "pyvenv.cfg").read_text().splitlines():
        k, _, v = line.partition("=")
        if k.strip() == "home":
            return Path(v.strip()).resolve() if resolve else Path(v.strip())
    raise RuntimeError("pyvenv.cfg has no 'home'")


def stamp_of(venv: Path) -> dict:
    """Cheap fingerprint of the source venv: changes when packages are (re)installed."""
    def h(p: Path) -> str:
        try:
            return hashlib.sha256(p.read_bytes()).hexdigest()[:16]
        except OSError:
            return "-"
    site = next((venv / "lib").glob("python3*/site-packages"))
    return {"v": STAMP_VERSION, "src": str(venv.resolve()), "home": str(venv_home(venv)),
            "cfg": h(venv / "pyvenv.cfg"), "marker": h(venv / ".vv-installed"),
            "lock": h(APP / "requirements.lock.txt"), "site_mtime": site.stat().st_mtime_ns,
            "compiled": COMPILE}


def scan(root: Path) -> tuple[list[str], list[tuple[str, str]], list[str]]:
    """Relative dirs, symlinks (rel, target) and regular files under root."""
    dirs, links, files = [], [], []
    stack = [""]
    while stack:
        rel = stack.pop()
        dirs.append(rel)
        with os.scandir(root / rel) as it:
            for e in it:
                r = f"{rel}/{e.name}" if rel else e.name
                if e.is_symlink():
                    links.append((r, os.readlink(e.path)))
                elif e.is_dir(follow_symlinks=False):
                    stack.append(r)
                elif e.is_file(follow_symlinks=False):
                    files.append(r)
    return dirs, links, files


def copy_tree(src: Path, dst: Path, rewrite: dict[str, str]) -> tuple[int, int]:
    """Parallel copy (the volume's latency is per file, so many files at once). Absolute symlinks into a
    `rewrite` source prefix are pointed at the matching destination. Returns (files, bytes)."""
    t = time.perf_counter()
    dirs, links, files = scan(src)
    for d in dirs:
        (dst / d).mkdir(parents=True, exist_ok=True)
    with cf.ThreadPoolExecutor(THREADS) as ex:
        sizes = list(ex.map(lambda r: os.stat(src / r).st_size, files))
    need = sum(sizes)
    free = shutil.disk_usage(dst).free
    if free < need + MARGIN:
        raise OSError(f"not enough space on the container disk: need {need / 1e9:.1f} GB + "
                      f"{MARGIN / 1e9:.1f} GB, free {free / 1e9:.1f} GB")
    note(f"copying {src} ({len(files)} files, {need / 1e9:.1f} GB) to {dst}")

    def one(i: int) -> None:
        r = files[i]
        shutil.copy2(src / r, dst / r)
        if os.stat(dst / r).st_size != sizes[i]:
            raise OSError(f"size mismatch after copy: {r}")

    with cf.ThreadPoolExecutor(THREADS) as ex:
        for f in [ex.submit(one, i) for i in range(len(files))]:
            f.result()
    for r, target in links:
        for a, b in rewrite.items():
            if target == a or target.startswith(a + "/"):
                target = b + target[len(a):]
                break
        os.symlink(target, dst / r)
    for d in dirs:  # directory modes last (a read-only dir would block the copy into it)
        shutil.copystat(src / d, dst / d, follow_symlinks=False)
    note(f"copied {len(files)} files, {need / 1e9:.1f} GB in {time.perf_counter() - t:.0f} s")
    return len(files), need


def build(new: Path, st: dict) -> None:
    home = Path(st["home"])            # .../cpython-3.12.x/bin
    py_src = home.parent               # .../cpython-3.12.x
    py_dst, venv_dst = new / "python", new / "venv"
    copy_tree(py_src, py_dst, {})
    copy_tree(SRC_VENV, venv_dst, {str(py_src): str(LOCAL / "python"),
                                   str(venv_home(SRC_VENV, resolve=False).parent): str(LOCAL / "python")})
    # Point the venv at the local Python: its bin/python symlink and pyvenv.cfg "home". The final location
    # is LOCAL (after the rename below), so write those paths.
    exe = next(p.name for p in sorted(home.iterdir()) if p.name.startswith("python3.") and p.name[8:].isdigit())
    vpy = venv_dst / "bin" / "python"
    if vpy.is_symlink() or vpy.exists():
        vpy.unlink()
    os.symlink(str(LOCAL / "python" / "bin" / exe), vpy)
    cfg = venv_dst / "pyvenv.cfg"
    lines = [f"home = {LOCAL / 'python' / 'bin'}" if ln.split("=")[0].strip() == "home" else ln
             for ln in cfg.read_text().splitlines()]
    cfg.write_text("\n".join(lines) + "\n")
    if COMPILE:
        t = time.perf_counter()
        site = next((venv_dst / "lib").glob("python3*/site-packages"))
        stdlib = next((py_dst / "lib").glob("python3.*[0-9]"))
        # Errors and warnings (e.g. Python 2 test files inside some packages) are ignored: never imported.
        warnings.filterwarnings("ignore", category=SyntaxWarning)
        compileall.compile_dir(str(stdlib), quiet=2, workers=0, ddir=str(LOCAL / "python" / stdlib.relative_to(py_dst)))
        compileall.compile_dir(str(site), quiet=2, workers=0, ddir=str(LOCAL / "venv" / site.relative_to(venv_dst)))
        note(f"byte-compiled in {time.perf_counter() - t:.0f} s")


def current(st: dict) -> bool:
    try:
        return json.loads((LOCAL / "stamp.json").read_text()) == st and (LOCAL / "venv" / "bin" / "python").exists()
    except (OSError, ValueError):
        return False


def remove(p: Path) -> None:
    if p.is_symlink() or p.is_file():
        p.unlink()
    elif p.exists():
        shutil.rmtree(p)


def ensure() -> int:
    LOCAL.mkdir(parents=True, exist_ok=True)
    with open(LOCAL.parent / f".{LOCAL.name}.lock", "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)  # one copy at a time
        st = stamp_of(SRC_VENV)
        if current(st):
            note("local copy is current")
        else:
            note("local copy missing or out of date: making it (once per pod start)")
            t = time.perf_counter()
            for name in ("stamp.json", "venv", "python"):  # free the space of an old copy first
                remove(LOCAL / name)
            new = LOCAL / f".new-{os.getpid()}"
            remove(new)
            try:
                build(new, st)
                (new / "python").rename(LOCAL / "python")
                (new / "venv").rename(LOCAL / "venv")
                new.rmdir()
            except BaseException:
                remove(new)
                for name in ("venv", "python"):
                    remove(LOCAL / name)
                raise
            (LOCAL / "stamp.json").write_text(json.dumps(st))
            note(f"local copy ready in {time.perf_counter() - t:.0f} s")
    print(LOCAL / "venv" / "bin" / "python")
    return 0


def main() -> int:
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        if cmd == "ensure":
            return ensure()
        if cmd == "status":
            print("current" if current(stamp_of(SRC_VENV)) else "missing or out of date", f"({LOCAL})")
            return 0
        if cmd == "drop":
            for name in ("stamp.json", "venv", "python"):
                remove(LOCAL / name)
            print(f"removed {LOCAL}")
            return 0
    except Exception as e:  # noqa: BLE001
        note(f"failed: {type(e).__name__}: {e}")
        return 1
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
