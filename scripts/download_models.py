"""Download the pinned models into ./models (idempotent: verified models are skipped).

    .venv/bin/python scripts/download_models.py [llm] [asr] [tts]     (no argument = all three)

- llm: Qwen/Qwen3.5-2B at a pinned revision (~4.3 GB)
- asr: Whisper large-v3-turbo, CTranslate2 (deepdml), pinned revision (~1.6 GB)
- tts: MeloTTS zh_en and Kokoro multi-lang v1.1 (sherpa-onnx release tarballs, sha256-pinned, ~530 MB)
Breeze-ASR-26 (台語) is separate: scripts/convert_breeze.py (download + fp16 conversion).
"""
from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
import tarfile
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from huggingface_hub import snapshot_download  # noqa: E402

from vv.config import CONFIG  # noqa: E402

TTS_BASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/"
# name -> (sha256 of the tarball, size in bytes, target directory)
TTS = {
    "vits-melo-tts-zh_en": ("e58351ed7149f290a54534538badd4077cdbe6fddc964b24d0bee870415d1514", 167006755,
                            CONFIG.tts_melo_path),
    "kokoro-multi-lang-v1_1": ("b78e1ac42b852e839cceaafbe88f66806bf5860992d1d7b9a3f2ad1198427aed", 364855331,
                               CONFIG.tts_kokoro_path),
}
# files that must exist for a model to count as present
REQUIRED = {
    "llm": (CONFIG.llm_path, ["config.json", "model.safetensors-00001-of-00001.safetensors", "tokenizer.json"]),
    "asr": (CONFIG.asr_path, ["model.bin", "tokenizer.json", "config.json"]),
}


def present(path: Path, files: list[str]) -> bool:
    return all((path / f).is_file() and (path / f).stat().st_size > 0 for f in files)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def get_tts(name: str) -> None:
    digest, size, target = TTS[name]
    if (target / "tokens.txt").is_file() and (target / "model.onnx").is_file():
        print(f"tts {name}: present")
        return
    dl = CONFIG.models_dir / "tts" / ".download"
    dl.mkdir(parents=True, exist_ok=True)
    tarball = dl / f"{name}.tar.bz2"
    print(f"tts {name}: downloading {size / 1e6:.0f} MB")
    with urllib.request.urlopen(TTS_BASE + f"{name}.tar.bz2", timeout=60) as r, open(tarball, "wb") as f:
        shutil.copyfileobj(r, f, 1 << 20)
    got = sha256(tarball)
    if got != digest:
        tarball.unlink()
        raise SystemExit(f"error: sha256 mismatch for {name}: {got}")
    with tarfile.open(tarball, "r:bz2") as t:
        for m in t.getmembers():  # only the expected top-level folder
            if not (m.name == name or m.name.startswith(name + "/")):
                raise SystemExit(f"error: unexpected path in {name} tarball: {m.name}")
        t.extractall(target.parent, filter="data")  # refuses absolute paths, links outside, devices
    tarball.unlink()
    print(f"tts {name}: ok (sha256 verified)")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("which", nargs="*", default=["llm", "asr", "tts"], help="llm | asr | tts")
    a = ap.parse_args()
    if "llm" in a.which:
        path, files = REQUIRED["llm"]
        if present(path, files):
            print("llm: present")
        else:
            snapshot_download(CONFIG.llm_repo, revision=CONFIG.llm_revision, local_dir=path)
            print("llm ->", path)
    if "asr" in a.which:
        path, files = REQUIRED["asr"]
        if present(path, files):
            print("asr: present")
        else:
            snapshot_download(CONFIG.asr_repo, revision=CONFIG.asr_revision, local_dir=path)
            print("asr ->", path)
    if "tts" in a.which:
        for name in TTS:
            get_tts(name)


if __name__ == "__main__":
    main()
