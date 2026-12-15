"""Conversion of uploads to a printable PDF.

- docx/xlsx/pptx/txt: LibreOffice headless (`soffice --convert-to pdf`) in a sandboxed subprocess:
  * a fresh temporary profile (-env:UserInstallation) seeded with macro security "very high" and macro
    execution disabled; no macro arguments are ever passed;
  * a minimal environment (no proxy variables, HOME/TMPDIR inside the temp dir);
  * its own process group, killed after VV_DOCS_CONVERT_TIMEOUT seconds (default 60);
  * no network namespace (`unshare -n`) when the kernel allows it (it does not in an unprivileged
    container; then this layer is skipped, see docs/DOCUMENTS.md);
  * as user `nobody` via setpriv when we run as root and the drop works (probed once), otherwise as the
    current user;
  * at most VV_DOCS_CONVERT_PARALLEL (default 2) conversions at the same time.
- png/jpg: Pillow (pixel limit against decompression bombs), one image per A4-sized page.
Nothing here logs file names or content.
"""
from __future__ import annotations

import functools
import io
import logging
import os
import shutil
import signal
import subprocess
import tempfile
import threading
from pathlib import Path

from .errors import DocError

log = logging.getLogger("vv.docs")

MAX_PIXELS = 40_000_000
NOBODY_UID = 65534
_SEM = threading.BoundedSemaphore(max(1, int(os.environ.get("VV_DOCS_CONVERT_PARALLEL", "2") or 2)))

_PROFILE_XCU = """<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry" xmlns:xs="http://www.w3.org/2001/XMLSchema" \
xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="MacroSecurityLevel" \
oor:op="fuse"><value>3</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="DisableMacrosExecution" \
oor:op="fuse"><value>true</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="BlockUntrustedRefererLinks" \
oor:op="fuse"><value>true</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Misc"><prop oor:name="FirstRun" oor:op="fuse"><value>false</value>\
</prop></item>
</oor:items>
"""


def timeout_s() -> float:
    try:
        return max(5.0, float(os.environ.get("VV_DOCS_CONVERT_TIMEOUT", "60")))
    except ValueError:
        return 60.0


def soffice_bin() -> str | None:
    return shutil.which("soffice") or shutil.which("libreoffice")


@functools.lru_cache(maxsize=1)
def _can_unshare_net() -> bool:
    if not shutil.which("unshare"):
        return False
    try:
        return subprocess.run(["unshare", "-n", "true"], capture_output=True, timeout=5).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


@functools.lru_cache(maxsize=1)
def _can_drop_to_nobody() -> bool:
    if os.geteuid() != 0 or not shutil.which("setpriv"):
        return False
    try:
        return subprocess.run(_drop_prefix() + ["true"], capture_output=True, timeout=5).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _drop_prefix() -> list[str]:
    return ["setpriv", f"--reuid={NOBODY_UID}", f"--regid={NOBODY_UID}", "--clear-groups", "--"]


def sandbox_info() -> dict:
    """Which sandbox layers are active on this machine (for docs/status; no secrets)."""
    return {"soffice": bool(soffice_bin()), "no_network": _can_unshare_net(), "nobody": _can_drop_to_nobody()}


def _run(cmd: list[str], env: dict, cwd: str) -> int:
    p = subprocess.Popen(cmd, env=env, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        return p.wait(timeout=timeout_s())
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
        p.wait()
        raise DocError("convert_failed", "The conversion took too long.")


def office_to_pdf(data: bytes, ext: str) -> bytes:
    """PDF bytes of an Office/TXT file via LibreOffice, or DocError("convert_failed")."""
    exe = soffice_bin()
    if not exe:
        raise DocError("convert_failed", "Office conversion is not available on this server.")
    with _SEM:
        tmp = tempfile.mkdtemp(prefix="vv-soffice-")
        try:
            root = Path(tmp)
            src = root / f"in.{ext}"
            src.write_bytes(data)
            prof = root / "profile" / "user"
            prof.mkdir(parents=True)
            (prof / "registrymodifications.xcu").write_text(_PROFILE_XCU, encoding="utf-8")
            out = root / "out"
            out.mkdir()
            env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": tmp, "TMPDIR": tmp, "LANG": "C.UTF-8",
                   "LC_ALL": "C.UTF-8", "SAL_USE_VCLPLUGIN": "svp"}
            target = "pdf"
            if ext == "txt":
                target = "pdf:writer_pdf_Export"
            cmd = [exe, "--headless", "--norestore", "--nologo", "--nodefault", "--nolockcheck",
                   f"-env:UserInstallation={(root / 'profile').as_uri()}"]
            if ext == "txt":
                cmd.append("--infilter=Text (encoded):UTF8,LF,,,")
            cmd += ["--convert-to", target, "--outdir", str(out), str(src)]
            prefix: list[str] = []
            if _can_drop_to_nobody():
                for dirpath, dirnames, filenames in os.walk(tmp):
                    for n in [dirpath] + [os.path.join(dirpath, f) for f in dirnames + filenames]:
                        os.chown(n, NOBODY_UID, NOBODY_UID)
                prefix = _drop_prefix()
            if _can_unshare_net():
                prefix = ["unshare", "-n", "--"] + prefix  # namespace first, then drop privileges
            rc = _run(prefix + cmd, env, tmp)
            pdf = out / "in.pdf"
            if rc != 0 or not pdf.is_file():
                raise DocError("convert_failed", "The file could not be converted to PDF.")
            b = pdf.read_bytes()
            if not b.startswith(b"%PDF-"):
                raise DocError("convert_failed", "The file could not be converted to PDF.")
            return b
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


_CJK_FONTS = ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
              "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")


def text_to_pdf(text: str) -> bytes:
    """PDF of a plain-text upload: LibreOffice Writer when installed, else a simple Pillow renderer."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if soffice_bin():
        return office_to_pdf(text.encode("utf-8"), "txt")
    return _text_to_pdf_pillow(text)


def _text_to_pdf_pillow(text: str, max_pages: int = 500) -> bytes:
    from PIL import Image, ImageDraw, ImageFont
    font = None
    for f in _CJK_FONTS:
        if os.path.exists(f):
            font = ImageFont.truetype(f, 22)
            break
    font = font or ImageFont.load_default()
    w, h, margin, line_h = 1240, 1754, 110, 34          # A4 at 150 dpi
    lines: list[str] = []
    for para in text.split("\n"):
        cur = ""
        for ch in para.expandtabs(4):
            if font.getlength(cur + ch) > w - 2 * margin:
                lines.append(cur)
                cur = ""
            cur += ch
        lines.append(cur)
    per_page = (h - 2 * margin) // line_h
    pages = []
    for i in range(0, max(1, len(lines)), per_page):
        im = Image.new("L", (w, h), 255)
        dr = ImageDraw.Draw(im)
        for j, ln in enumerate(lines[i:i + per_page]):
            dr.text((margin, margin + j * line_h), ln, font=font, fill=0)
        pages.append(im)
        if len(pages) >= max_pages:
            break
    buf = io.BytesIO()
    pages[0].save(buf, "PDF", resolution=150.0, save_all=True, append_images=pages[1:])
    return buf.getvalue()


def image_to_pdf(data: bytes) -> bytes:
    """One-page PDF of a PNG/JPEG (fitted at 150 dpi on A4 when larger)."""
    from PIL import Image, ImageOps
    try:
        with Image.open(io.BytesIO(data)) as im:
            if im.width * im.height > MAX_PIXELS:
                raise DocError("bad_type", "The image is too large.")
            im = ImageOps.exif_transpose(im)
            if im.mode not in ("RGB", "L"):
                bg = Image.new("RGB", im.size, "white")
                rgba = im.convert("RGBA")
                bg.paste(rgba, mask=rgba.split()[-1])
                im = bg
            # A4 at 150 dpi is 1240 x 1754 px: larger images are printed to fit the page
            dpi = max(72.0, im.width / 8.27, im.height / 11.69)
            buf = io.BytesIO()
            im.save(buf, "PDF", resolution=dpi)
            return buf.getvalue()
    except DocError:
        raise
    except Exception:  # noqa: BLE001 - truncated/corrupt image
        raise DocError("convert_failed", "The image could not be read.")
