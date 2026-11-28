"""Phase 2 end-to-end voice test: test clip (+ optional image) -> ASR -> Qwen3.5-2B -> MeloTTS.

For each clip: transcript, reply, timings (ASR, first token, first audio, total) and an intelligibility check
that runs the spoken reply back through Whisper. Reply audio goes to data/phase2_out/ (git-ignored) for
listening. Run: .venv/bin/python scripts/phase2_voice_test.py
"""
from __future__ import annotations

import asyncio
import subprocess
import sys
import time
from difflib import SequenceMatcher
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402

from scripts.phase1_vision_test import img_bars, img_shapes, img_sign_en, img_sign_zh  # noqa: E402
from vv.config import ROOT  # noqa: E402
from vv.llm import Turn  # noqa: E402
from vv.pipeline import Assistant  # noqa: E402
from vv.textnorm import to_taiwan  # noqa: E402

CLIPS = ROOT / "data" / "test_clips"
OUT = ROOT / "data" / "phase2_out"
CASES = [  # clip, image, expected transcript
    ("q1_shapes_zh", img_shapes, "請問這張圖裡面有哪些形狀？"),
    ("q2_sign_zh", img_sign_zh, "這個牌子上寫的營業時間是幾點到幾點？"),
    ("q3_platform_en", img_sign_en, "Which platform is this, and when does the next train leave?"),
    ("q4_bars_en", img_bars, "Which bar is the tallest in this chart?"),
    ("q5_text_zh", None, "請推薦一個適合週末去的台北景點。"),
    ("q6_mixed", img_bars, "這個 chart 裡面哪一個 bar 最高？"),
]


def norm(s: str) -> str:
    return "".join(c.lower() for c in s if c.isalnum())


def sim(a: str, b: str) -> float:
    return SequenceMatcher(None, norm(a), norm(b)).ratio()


def gpu_used() -> int:
    return int(subprocess.check_output(["nvidia-smi", "--query-gpu=memory.used",
                                        "--format=csv,noheader,nounits"]).split()[0])


async def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    g0 = gpu_used()
    a = Assistant()
    t = time.perf_counter()
    a.start()
    print(f"start: {time.perf_counter() - t:.1f}s, GPU used {g0} -> {gpu_used()} MiB")
    # warm-up all three stages
    warm = a.asr.decode((CLIPS / "q1_shapes_zh.wav").read_bytes())
    async for _ in a.voice_turn(warm, img_shapes(), []):
        pass
    rows = []
    try:
        for name, mk, expected in CASES:
            audio = a.asr.decode((CLIPS / f"{name}.wav").read_bytes())  # same path as browser uploads
            transcript, reply, chunks, tm = "", "", [], {}
            async for ev in a.voice_turn(audio, mk() if mk else None, []):
                if ev.kind == "transcript":
                    transcript = ev.text
                    tm.update(ev.timings)
                elif ev.kind == "audio":
                    # resample every chunk to 16 kHz (Whisper's rate) for the spoken-back check
                    n = int(len(ev.audio) * 16000 / ev.sample_rate)
                    chunks.append(np.interp(np.linspace(0, len(ev.audio) - 1, n), np.arange(len(ev.audio)),
                                            ev.audio).astype(np.float32))
                elif ev.kind == "done":
                    reply = ev.text
                    tm.update(ev.timings)
            speech = np.concatenate(chunks) if chunks else np.zeros(1, np.float32)
            sf.write(OUT / f"{name}_reply.wav", speech, 16000, subtype="PCM_16")
            back = (await a.transcribe(speech)).text  # intelligibility: transcribe the spoken reply
            s_in, s_back = sim(transcript, to_taiwan(expected)), sim(back, reply)
            rows.append((name, tm, s_in, s_back, len(speech) / 16000))
            print(f"\n[{name}] ({tm['language']}, clip {tm['audio_s']:.1f}s)\n  heard : {transcript}   (match {s_in:.0%})"
                  f"\n  reply : {reply}\n  spoken-back: {back}   (match {s_back:.0%})"
                  f"\n  ASR {tm['asr_s']:.2f}s | first token {tm['first_token_s']:.2f}s | first audio "
                  f"{tm['first_audio_s']:.2f}s | LLM done {tm['llm_done_s']:.2f}s | all audio {tm['total_s']:.2f}s")
        # history follow-up by voice
        hist = [Turn("user", "請問這張圖裡面有哪些形狀？"), Turn("assistant", "圖中有紅色圓形、藍色正方形和綠色三角形。")]
        async for ev in a.reply("那綠色的是什麼形狀？", None, hist, speak=False):
            if ev.kind == "done":
                print(f"\n[history] 那綠色的是什麼形狀？ -> {ev.text}")
        peak = gpu_used()
    finally:
        t = time.perf_counter()
        a.shutdown()
        stop_s = time.perf_counter() - t
    await asyncio.sleep(2)
    print(f"\nGPU MiB: before {g0}, running {peak}, after stop {gpu_used()} (stop {stop_s:.1f}s)")
    print("\nsummary (seconds from end of speech):")
    print(f"  {'clip':15s} {'ASR':>5s} {'1st tok':>7s} {'1st audio':>9s} {'all audio':>9s} {'reply len':>9s} heard  back")
    for name, tm, s_in, s_back, dur in rows:
        print(f"  {name:15s} {tm['asr_s']:5.2f} {tm['first_token_s']:7.2f} {tm['first_audio_s']:9.2f} "
              f"{tm['total_s']:9.2f} {dur:8.1f}s {s_in:5.0%} {s_back:5.0%}")
    fa = [r[1]['first_audio_s'] for r in rows]
    print(f"  first audio: mean {np.mean(fa):.2f}s, max {max(fa):.2f}s")


if __name__ == "__main__":
    asyncio.run(main())
