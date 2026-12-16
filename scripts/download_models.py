"""Download the pinned models into ./models (idempotent: verified models are skipped).

    .venv/bin/python scripts/download_models.py [llm] [asr] [tts] [kws]     (no argument = all four)
    .venv/bin/python scripts/download_models.py voiceprint                  (optional, only for Kids mode)
    .venv/bin/python scripts/download_models.py --check [...]   (offline presence check, exit 0/1)

- llm: Qwen/Qwen3.5-2B at a pinned revision (~4.3 GB)
- asr: Whisper large-v3-turbo, CTranslate2 (deepdml), pinned revision (~1.6 GB)
- tts: MeloTTS zh_en and Kokoro multi-lang v1.1 (sherpa-onnx release tarballs, sha256-pinned, ~530 MB)
- kws: sherpa-onnx KWS zipformer zh-en 3M (wake word, CPU; release tarball, sha256-pinned, ~33 MB)
- voiceprint: 3D-Speaker CAM++ zh+en (speaker embedding for Kids mode, CPU; Apache-2.0, sha256-pinned, ~28 MB)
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
from vv.config import CONFIG  # noqa: E402

TTS_BASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/"
# name -> (sha256 of the tarball, size in bytes, target directory)
TTS = {
    "vits-melo-tts-zh_en": ("e58351ed7149f290a54534538badd4077cdbe6fddc964b24d0bee870415d1514", 167006755,
                            CONFIG.tts_melo_path),
    "kokoro-multi-lang-v1_1": ("b78e1ac42b852e839cceaafbe88f66806bf5860992d1d7b9a3f2ad1198427aed", 364855331,
                               CONFIG.tts_kokoro_path),
}
# Optional, not in the default selection: Kokoro v1.0 multi-lang (Spanish/Hindi speakers, Apache-2.0, ~350 MB).
# sherpa-onnx >= 2.0 no longer phonemizes with espeak-ng, so es/hi need an external phonemizer before this
# model is useful (docs/LANGUAGES_ES_HI.md). Download explicitly with the "tts-ml" argument.
TTS_OPTIONAL = {
    "kokoro-multi-lang-v1_0": ("60703707bc05ccd48d60e1eb723f38b07d6e474795a0b6a588d7220400e0f7a4", 349886476,
                               CONFIG.tts_multilang_path),
}
KWS_URL = ("https://github.com/k2-fsa/sherpa-onnx/releases/download/kws-models/"
           "sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20.tar.bz2")
KWS_SHA256 = "68447f4fbc67e70eee3a93961f36e81e98f47aef73ce7e7ca00885c6cd3616a6"
KWS_SIZE = 32885699
# Optional, not in the default selection: a child's voice can switch INTO Kids mode (vv/kids/voiceprint.py).
VOICEPRINT_URL = ("https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/"
                  "3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx")
VOICEPRINT_SHA256 = "53cab20ba8f2eb2f6e2d89ecc18e88ef3222169b61b4419cbc13666744a4574b"
VOICEPRINT_SIZE = 28281165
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


def tts_present(target: Path) -> bool:
    return present(target, ["tokens.txt", "model.onnx"])


def kws_present() -> bool:
    return present(CONFIG.kws_path, ["tokens.txt", "en.phone"])


def voiceprint_path() -> Path:
    return CONFIG.models_dir / "voiceprint" / VOICEPRINT_URL.rsplit("/", 1)[1]


def voiceprint_present() -> bool:
    p = voiceprint_path()
    return p.is_file() and p.stat().st_size == VOICEPRINT_SIZE


def get_tts(name: str) -> None:
    digest, size, target = {**TTS, **TTS_OPTIONAL}[name]
    if tts_present(target):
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


def get_kws() -> None:
    target = CONFIG.kws_path
    name = "sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20"
    if kws_present():
        print("kws: present")
        return
    if target.name != name:
        raise SystemExit(f"error: VV_KWS_MODEL={target.name} is not the pinned download ({name})")
    dl = CONFIG.models_dir / "kws" / ".download"
    dl.mkdir(parents=True, exist_ok=True)
    tarball = dl / f"{name}.tar.bz2"
    print(f"kws: downloading {KWS_SIZE / 1e6:.0f} MB")
    with urllib.request.urlopen(KWS_URL, timeout=60) as r, open(tarball, "wb") as f:
        shutil.copyfileobj(r, f, 1 << 20)
    got = sha256(tarball)
    if got != KWS_SHA256 or tarball.stat().st_size != KWS_SIZE:
        tarball.unlink()
        raise SystemExit(f"error: sha256/size mismatch for {name}: {got}")
    with tarfile.open(tarball, "r:bz2") as t:
        for m in t.getmembers():  # only the expected top-level folder
            if not (m.name == name or m.name.startswith(name + "/")):
                raise SystemExit(f"error: unexpected path in {name} tarball: {m.name}")
        # filter="data" refuses absolute paths, links outside and devices, and drops owner/group
        # (same effect as tar --no-same-owner when extracting as root)
        t.extractall(target.parent, filter="data")
    tarball.unlink()
    print("kws: ok (sha256 verified)")


def get_voiceprint() -> None:
    target = voiceprint_path()
    if voiceprint_present():
        print("voiceprint: present")
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    print(f"voiceprint: downloading {VOICEPRINT_SIZE / 1e6:.0f} MB")
    with urllib.request.urlopen(VOICEPRINT_URL, timeout=60) as r, open(part, "wb") as f:
        shutil.copyfileobj(r, f, 1 << 20)
    got = sha256(part)
    if got != VOICEPRINT_SHA256 or part.stat().st_size != VOICEPRINT_SIZE:
        part.unlink()
        raise SystemExit(f"error: sha256/size mismatch for {target.name}: {got}")
    part.replace(target)
    print("voiceprint: ok (sha256 verified)")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("which", nargs="*", default=["llm", "asr", "tts", "kws"],
                    help="llm | asr | tts | kws | voiceprint (optional, Kids mode) | tts-ml (optional Kokoro v1.0 "
                         "es/hi); the optional ones are not in the default")
    ap.add_argument("--check", action="store_true",
                    help="only verify that the selected model files are present (offline, no download); "
                         "exit 0 if all are present, 1 and the missing names otherwise")
    a = ap.parse_args()
    if a.check:
        missing = check(a.which)
        print("models: all present" if not missing else "models missing: " + ", ".join(missing))
        raise SystemExit(1 if missing else 0)
    from huggingface_hub import snapshot_download  # only for downloads (--check stays light)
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
    if "kws" in a.which:
        get_kws()
    if "voiceprint" in a.which:
        get_voiceprint()
    if "tts-ml" in a.which:
        for name in TTS_OPTIONAL:
            get_tts(name)


def check(which: list[str]) -> list[str]:
    """Names of the selected models whose files are missing or empty (presence check only: the sha256 pins
    are for the tarballs, not the extracted files). No network."""
    missing = [k for k in ("llm", "asr") if k in which and not present(*REQUIRED[k])]
    if "tts" in which:
        missing += [n for n, (_, _, t) in TTS.items() if not tts_present(t)]
    if "kws" in which and not kws_present():
        missing.append("kws")
    if "voiceprint" in which and not voiceprint_present():
        missing.append("voiceprint")
    if "tts-ml" in which:
        missing += [n for n, (_, _, t) in TTS_OPTIONAL.items() if not tts_present(t)]
    return missing


if __name__ == "__main__":
    main()
