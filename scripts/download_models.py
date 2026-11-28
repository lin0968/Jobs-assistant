"""Download the pinned models into ./models (run once). Sizes: Qwen3.5-2B ~4.5 GB."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from huggingface_hub import snapshot_download  # noqa: E402

from vv.config import CONFIG  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("which", nargs="*", default=["llm"], help="llm | asr | tts")
    a = ap.parse_args()
    if "llm" in a.which:
        snapshot_download(CONFIG.llm_repo, revision=CONFIG.llm_revision, local_dir=CONFIG.llm_path)
        print("LLM ->", CONFIG.llm_path)
    if "asr" in a.which:
        snapshot_download(CONFIG.asr_repo, revision=CONFIG.asr_revision, local_dir=CONFIG.asr_path)
        print("ASR ->", CONFIG.asr_path)
    if "tts" in a.which:
        print("TTS models are sherpa-onnx release tarballs; see README (models/tts/).")


if __name__ == "__main__":
    main()
