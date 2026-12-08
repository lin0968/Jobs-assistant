"""Measure the wake-word spotter (vv/wake.py) on synthetic clips. CPU only, a few minutes.

    VV_MODELS_DIR=... .venv/bin/python scripts/wake_measure.py [--out data/wake_measure] [--write-docs]

Clips are synthesized locally with Kokoro v1.1 (sherpa-onnx OfflineTts), resampled to 16 kHz and cached in
data/wake_measure/clips/ (git-ignored). Background "music" is synthetic (chords + bass + drum-like noise bursts).
Measures, for a sweep of thresholds: miss rate on wake clips, false triggers on non-wake clips (clean, music at
-10 dB and -5 dB below the speech), and false triggers per hour on a 10-minute music + speech stream.
--write-docs replaces the "Measurements" section of docs/WAKE_WORD.md and writes docs/wake_word_measurements.json.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402

from vv.config import CONFIG, ROOT  # noqa: E402

SR = 16000
# (text for Kokoro: Simplified Chinese; Kokoro's lexicon has no Traditional entries)
WAKE_EN = ["Hey Jarvis", "Hey Jarvis!"]
WAKE_EN_CMD = ["Hey Jarvis, next song.", "Hey Jarvis, what time is it?"]
WAKE_ZH = ["嘿，贾维斯", "贾维斯"]
WAKE_ZH_CMD = ["贾维斯，下一首歌。"]
NEG_EN = [
    "The customer service team will call you back tomorrow.",
    "Travis said the jazz band plays on Friday night.",
    "Hey, can you play some relaxing music for me?",
    "The harvest festival starts next week in the village.",
    "Please turn the volume up a little bit.",
    "Davis and Marvin are driving to Paris.",
]
NEG_ZH = [
    "这是假的，你不要相信。",
    "我们要维持现在的速度。",
    "嘿，你好，今天天气怎么样？",
    "家里的维修师傅明天下午来。",
    "下一首歌是什么名字？",
    "拉斯维加斯晚上非常热闹。",
]
EN_VOICES = [0, 1, 2]                 # Kokoro v1.1: 0-2 English female
ZH_VOICES = [3, 25, 50, 60, 80, 100]  # 3-57 Mandarin female, 58-102 Mandarin male
THRESHOLDS = [0.15, 0.2, 0.25, 0.3, 0.35, 0.4, 0.5]


# ----------------------------------------------------------------------------------------------- audio
def resample_24k_16k(x: np.ndarray) -> np.ndarray:
    """24 kHz -> 16 kHz: upsample x2, windowed-sinc low-pass at 7.6 kHz, decimate /3 (no scipy needed)."""
    up = np.zeros(len(x) * 2, dtype=np.float64)
    up[::2] = x
    n = np.arange(-96, 97)
    fc = 7600 / 48000
    h = 2 * fc * np.sinc(2 * fc * n) * np.hamming(len(n))
    h *= 2 / h.sum()
    return np.convolve(up, h, mode="same")[::3].astype(np.float32)


def to_16k(samples, sr: int) -> np.ndarray:
    x = np.asarray(samples, dtype=np.float32)
    if sr == SR:
        return x
    if sr == 24000:
        return resample_24k_16k(x)
    t = np.arange(int(len(x) * SR / sr)) * sr / SR
    return np.interp(t, np.arange(len(x)), x).astype(np.float32)


def synth_music(seconds: float, seed: int = 0) -> np.ndarray:
    """Synthetic background music: triad chords + bass (2 s per chord) and kick/snare/hi-hat at 120 bpm."""
    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    t = np.arange(n) / SR
    out = np.zeros(n, dtype=np.float64)
    roots = [220.0, 174.6, 196.0, 261.6, 246.9, 164.8]
    seg = 2 * SR
    for i in range(0, n, seg):
        r = roots[rng.integers(len(roots))]
        tt = t[i:i + seg]
        env = np.minimum(1, (tt - tt[0]) * 20) * np.exp(-(tt - tt[0]) * 0.6)
        for f in (r, r * 1.26, r * 1.5, r / 2):
            for k, a in ((1, 1.0), (2, 0.4), (3, 0.2)):
                out[i:i + seg] += a * 0.15 * env * np.sin(2 * np.pi * f * k * tt + rng.uniform(0, 6.3))
    beat = SR // 2
    for b, i in enumerate(range(0, n, beat)):
        m = min(n - i, int(0.25 * SR))
        tt = np.arange(m) / SR
        if b % 2 == 0:  # kick
            out[i:i + m] += 0.9 * np.sin(2 * np.pi * (60 + 80 * np.exp(-tt * 30)) * tt) * np.exp(-tt * 12)
        else:           # snare: noise burst
            out[i:i + m] += 0.5 * rng.standard_normal(m) * np.exp(-tt * 20)
        h = min(n - i - beat // 2, int(0.05 * SR))
        if h > 0:       # off-beat hi-hat
            hh = rng.standard_normal(h)
            out[i + beat // 2:i + beat // 2 + h] += 0.2 * np.diff(hh, prepend=0) * np.exp(-np.arange(h) / SR * 80)
    return (out / (np.abs(out).max() + 1e-9) * 0.5).astype(np.float32)


def rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(x, dtype=np.float64)) + 1e-12))


def mix(speech: np.ndarray, music: np.ndarray | None, snr_db: float | None, pad_s: float = 0.6) -> np.ndarray:
    """Speech padded with silence; music (if any) under the whole clip at snr_db below the speech RMS."""
    pad = np.zeros(int(pad_s * SR), dtype=np.float32)
    x = np.concatenate([pad, speech, pad])
    if music is not None:
        m = music[: len(x)]
        x = x + m * (rms(speech) / rms(m) * 10 ** (-snr_db / 20))
    peak = np.abs(x).max()
    return x / peak * 0.9 if peak > 0.9 else x


def to_pcm(x: np.ndarray) -> bytes:
    return (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()


# ----------------------------------------------------------------------------------------------- clips
# Words missing from Kokoro's English lexicon (it would skip them silently), in its IPA-like notation.
EXTRA_LEXICON = """jarvis ʤ ˈ ɑ ɹ v ə s
travis t ɹ ˈ æ v ə s
marvin m ˈ ɑ ɹ v ə n
"""


def load_kokoro(work_dir: Path, threads: int = 8):
    import sherpa_onnx
    d = CONFIG.tts_kokoro_path
    work_dir.mkdir(parents=True, exist_ok=True)
    extra = work_dir / "lexicon-extra.txt"
    extra.write_text(EXTRA_LEXICON, encoding="utf-8")
    kok = sherpa_onnx.OfflineTtsKokoroModelConfig(
        model=str(d / "model.onnx"), voices=str(d / "voices.bin"), tokens=str(d / "tokens.txt"),
        lexicon=f"{extra},{d / 'lexicon-us-en.txt'},{d / 'lexicon-zh.txt'}",
        data_dir=str(d / "espeak-ng-data"), dict_dir=str(d / "dict"))
    model = sherpa_onnx.OfflineTtsModelConfig(kokoro=kok, num_threads=threads, provider="cpu")
    return sherpa_onnx.OfflineTts(sherpa_onnx.OfflineTtsConfig(model=model))


def speak(tts, text: str, sid: int, speed: float = 1.0) -> np.ndarray:
    a = tts.generate(text, sid=sid, speed=speed)
    return to_16k(a.samples, a.sample_rate)


def clip_specs() -> list[tuple[str, str, str, int, float]]:
    """(set, name, text, sid, speed)."""
    specs = []
    for i, txt in enumerate(WAKE_EN):
        for sid in EN_VOICES:
            for sp in (0.9, 1.1):
                specs.append(("wake_en", f"wen{i}_v{sid}_s{sp}", txt, sid, sp))
    for i, txt in enumerate(WAKE_EN_CMD):
        for sid in EN_VOICES:
            specs.append(("wake_en_cmd", f"wenc{i}_v{sid}", txt, sid, 1.0))
    for i, txt in enumerate(WAKE_ZH):
        for sid in ZH_VOICES:
            specs.append(("wake_zh", f"wzh{i}_v{sid}", txt, sid, 1.0))
    for i, txt in enumerate(WAKE_ZH_CMD):
        for sid in ZH_VOICES[::2]:
            specs.append(("wake_zh_cmd", f"wzhc{i}_v{sid}", txt, sid, 1.0))
    for i, txt in enumerate(NEG_EN):
        for sid in EN_VOICES:
            specs.append(("neg_en", f"nen{i}_v{sid}", txt, sid, 1.0))
    for i, txt in enumerate(NEG_ZH):
        for sid in ZH_VOICES[:3] + ZH_VOICES[4:5]:
            specs.append(("neg_zh", f"nzh{i}_v{sid}", txt, sid, 1.0))
    return specs


def make_clips(clip_dir: Path) -> dict[str, tuple[str, np.ndarray]]:
    """Synthesize (or load cached) speech clips at 16 kHz: name -> (set, samples)."""
    clip_dir.mkdir(parents=True, exist_ok=True)
    tts = None
    out = {}
    for st, name, text, sid, sp in clip_specs():
        p = clip_dir / f"{name}.wav"
        if not p.is_file():
            tts = tts or load_kokoro(clip_dir)
            sf.write(p, speak(tts, text, sid, sp), SR, subtype="PCM_16")
        x, _ = sf.read(p, dtype="float32")
        out[name] = (st, x)
    return out


# ----------------------------------------------------------------------------------------------- measuring
def run_clip(session, x: np.ndarray, chunk: int = 1600) -> list[str]:
    """Stream x in 100 ms frames through a WakeSession, then 0.5 s silence; detected phrases."""
    session.reset()
    pcm = to_pcm(np.concatenate([x, np.zeros(SR // 2, dtype=np.float32)]))
    found = []
    for i in range(0, len(pcm), chunk * 2):
        found += session.accept(pcm[i:i + chunk * 2])
    return found


def _eval_threshold(args) -> dict:
    th, clips, conditions, stream = args
    from vv.wake import DEFAULT_WAKE_WORDS, WakeSpotter
    sess = WakeSpotter(threshold=th, threshold_busy=th).make_session(DEFAULT_WAKE_WORDS, busy=False)
    res: dict = {"threshold": th, "sets": {}}
    for cond in conditions:
        for name, (st, x, y) in clips[cond].items():
            hit = bool(run_clip(sess, y))
            d = res["sets"].setdefault(f"{st}|{cond}", {"n": 0, "detected": 0})
            d["n"] += 1
            d["detected"] += hit
    t0 = time.time()
    sess.reset()
    hits = 0
    for i in range(0, len(stream), 3200):
        hits += len(sess.accept(stream[i:i + 3200]))
    res["stream_triggers"] = hits
    res["stream_s"] = len(stream) / 2 / SR
    res["stream_rtf"] = (time.time() - t0) / res["stream_s"]
    return res


def build_stream(speech: list[np.ndarray], minutes: float, seed: int = 1) -> bytes:
    """Long non-wake stream: music throughout (at -5 dB under speech level), speech clips with gaps."""
    rng = np.random.default_rng(seed)
    n = int(minutes * 60 * SR)
    music = synth_music(minutes * 60 + 1, seed=seed)[:n]
    voice = np.zeros(n, dtype=np.float32)
    pos = 0
    ref = np.median([rms(s) for s in speech])
    while True:
        pos += int(rng.uniform(0.5, 6) * SR)
        s = speech[rng.integers(len(speech))]
        if pos + len(s) >= n:
            break
        voice[pos:pos + len(s)] += s
        pos += len(s)
    x = voice + music * (ref / rms(music) * 10 ** (-5 / 20))
    return to_pcm(x / max(1.0, np.abs(x).max() / 0.9))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=ROOT / "data" / "wake_measure")
    ap.add_argument("--minutes", type=float, default=10)
    ap.add_argument("--write-docs", action="store_true")
    a = ap.parse_args()
    t0 = time.time()
    speech = make_clips(a.out / "clips")
    print(f"{len(speech)} clips ready ({time.time() - t0:.0f} s)")
    music = synth_music(30, seed=7)
    conditions = {"clean": None, "music-10dB": 10.0, "music-5dB": 5.0}
    clips = {c: {k: (st, x, mix(x, None if snr is None else music, snr)) for k, (st, x) in speech.items()}
             for c, snr in conditions.items()}
    stream = build_stream([x for st, x in speech.values() if st.startswith("neg")], a.minutes)
    with ProcessPoolExecutor(len(THRESHOLDS)) as ex:
        results = list(ex.map(_eval_threshold, [(th, clips, list(conditions), stream) for th in THRESHOLDS]))
    rows = []
    for r in results:
        row = {"threshold": r["threshold"]}
        for key, d in sorted(r["sets"].items()):
            st, cond = key.split("|")
            rate = d["detected"] / d["n"]
            row[key] = round(1 - rate if st.startswith("wake") else rate, 3)
        for kind in ("wake", "neg"):
            for cond in conditions:
                ds = [d for k, d in r["sets"].items() if k.startswith(kind) and k.endswith("|" + cond)]
                rate = sum(d["detected"] for d in ds) / sum(d["n"] for d in ds)
                row[f"{kind}|{cond}"] = round(1 - rate if kind == "wake" else rate, 3)
        row["stream_fa_per_h"] = round(r["stream_triggers"] / r["stream_s"] * 3600, 1)
        row["stream_rtf"] = round(r["stream_rtf"], 4)
        rows.append(row)
    summary = {"date": "2026-12-08", "model": CONFIG.kws_model_name, "int8": CONFIG.kws_int8,
               "chunk": CONFIG.kws_chunk, "clips": {s: sum(1 for st, _ in speech.values() if st == s)
                                                    for s in sorted({st for st, _ in speech.values()})},
               "stream_minutes": a.minutes, "note": "wake sets: miss rate; neg sets: false-trigger rate",
               "rows": rows, "runtime_s": round(time.time() - t0)}
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "results.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False))
    table = markdown_table(rows)
    print(table)
    if a.write_docs:
        (ROOT / "docs" / "wake_word_measurements.json").write_text(json.dumps(summary, indent=1,
                                                                              ensure_ascii=False) + "\n")
    print(f"done in {time.time() - t0:.0f} s -> {a.out / 'results.json'}")


def markdown_table(rows: list[dict]) -> str:
    """Compact table: miss rate (wake, all wake sets pooled) and false triggers per condition."""
    conds = ["clean", "music-10dB", "music-5dB"]
    head = ("| threshold | " + " | ".join(f"miss {c}" for c in conds) + " | "
            + " | ".join(f"false {c}" for c in conds) + " | false/h 10-min music+speech |")
    lines = [head, "|" + "---|" * (2 + 2 * len(conds))]
    for r in rows:
        def pooled(kind, cond):  # all clips of the kind pooled (weighted by clip count)
            return f"{100 * r[f'{kind}|{cond}']:.0f}%"
        lines.append(f"| {r['threshold']} | " + " | ".join(pooled("wake", c) for c in conds) + " | "
                     + " | ".join(pooled("neg", c) for c in conds) + f" | {r['stream_fa_per_h']} |")
    return "\n".join(lines)


if __name__ == "__main__":
    main()
