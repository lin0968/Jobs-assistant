"""Measure Breeze-ASR-26 (CTranslate2) GPU memory and speed: float16 vs int8_float16.

Without real 台語 recordings this uses the Mandarin test clips (the model also handles Mandarin/code-switching)
and any files in data/taigi_clips/. Run: .venv/bin/python scripts/taigi_measure.py
"""
from __future__ import annotations

import gc
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from vv.asr import SpeechRecognizer  # noqa: E402
from vv.config import ROOT  # noqa: E402
from vv.textnorm import to_taiwan  # noqa: E402

MODEL = ROOT / "models" / "breeze-asr-26-ct2"


def my_gpu_mib() -> int:
    out = subprocess.check_output(["nvidia-smi", "--query-compute-apps=pid,used_memory",
                                   "--format=csv,noheader,nounits"]).decode()
    return sum(int(m) for p, m in (l.split(", ") for l in out.strip().splitlines()) if int(p) == os.getpid())


def main() -> None:
    from faster_whisper import WhisperModel
    clips = sorted((ROOT / "data" / "test_clips").glob("*_zh.wav")) + sorted((ROOT / "data" / "taigi_clips").glob("*"))
    audio = {c.name: SpeechRecognizer.decode(c.read_bytes()) for c in clips if c.is_file()}
    for ct in ("float16", "int8_float16"):
        t0 = time.perf_counter()
        m = WhisperModel(str(MODEL), device="cuda", compute_type=ct)
        load = time.perf_counter() - t0
        m.transcribe(next(iter(audio.values())), language="zh", beam_size=5)  # warm-up
        idle = my_gpu_mib()
        print(f"\n== {ct}: load {load:.1f}s, GPU {idle} MiB after warm-up")
        for name, a in audio.items():
            t = time.perf_counter()
            segs, _ = m.transcribe(a, language="zh", beam_size=5, vad_filter=True, condition_on_previous_text=False)
            text = to_taiwan("".join(s.text for s in segs).strip())
            print(f"  {name:22s} {len(a) / 16000:4.1f}s audio -> {time.perf_counter() - t:.2f}s  {text}")
        print(f"  peak GPU {my_gpu_mib()} MiB")
        del m
        gc.collect()


if __name__ == "__main__":
    main()
