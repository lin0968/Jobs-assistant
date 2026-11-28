"""Generate spoken test questions with Kokoro v1.1 (Apache-2.0, a different voice from the reply voice).

Writes 16-bit WAV clips to data/test_clips/ (git-ignored). CPU only.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402

from vv.config import CONFIG, ROOT  # noqa: E402
from vv.textnorm import to_simplified  # noqa: E402

OUT = ROOT / "data" / "test_clips"

# (name, speaker id, text). Kokoro v1.1 ids: 0-2 English female, 3-57 Mandarin female, 58-102 Mandarin male.
CLIPS = [
    ("q1_shapes_zh", 3, "請問這張圖裡面有哪些形狀？"),
    ("q2_sign_zh", 60, "這個牌子上寫的營業時間是幾點到幾點？"),
    ("q3_platform_en", 0, "Which platform is this, and when does the next train leave?"),
    ("q4_bars_en", 2, "Which bar is the tallest in this chart?"),
    ("q5_text_zh", 10, "請推薦一個適合週末去的台北景點。"),
    ("q6_mixed", 70, "這個 chart 裡面哪一個 bar 最高？"),
]


def main() -> None:
    import sherpa_onnx
    d = CONFIG.tts_kokoro_path
    kok = sherpa_onnx.OfflineTtsKokoroModelConfig(
        model=str(d / "model.onnx"), voices=str(d / "voices.bin"), tokens=str(d / "tokens.txt"),
        lexicon=f"{d / 'lexicon-us-en.txt'},{d / 'lexicon-zh.txt'}",
        data_dir=str(d / "espeak-ng-data"), dict_dir=str(d / "dict"),
    )
    model = sherpa_onnx.OfflineTtsModelConfig(kokoro=kok, num_threads=4, provider="cpu")
    fsts = ",".join(str(d / f) for f in ("date-zh.fst", "phone-zh.fst", "number-zh.fst"))
    tts = sherpa_onnx.OfflineTts(sherpa_onnx.OfflineTtsConfig(model=model, rule_fsts=fsts))
    OUT.mkdir(parents=True, exist_ok=True)
    for name, sid, text in CLIPS:
        # Kokoro's Chinese lexicon has Simplified entries only; Traditional characters are mispronounced.
        a = tts.generate(to_simplified(text), sid=sid, speed=1.0)
        samples = np.asarray(a.samples, dtype=np.float32)
        # add 0.3 s of silence on each side, like a real push-to-talk recording
        pad = np.zeros(int(0.3 * a.sample_rate), dtype=np.float32)
        sf.write(OUT / f"{name}.wav", np.concatenate([pad, samples, pad]), a.sample_rate, subtype="PCM_16")
        print(f"{name}: sid={sid} {len(samples) / a.sample_rate:.1f}s  {text}")


if __name__ == "__main__":
    main()
