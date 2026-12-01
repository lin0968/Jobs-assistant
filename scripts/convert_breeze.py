"""Download Breeze-ASR-26 (pinned, ~6 GB fp32) and convert it to CTranslate2 fp16 (~2.9 GB) for faster-whisper.

Run once:  .venv/bin/python scripts/convert_breeze.py [--keep-source]
The fp32 source (models/breeze-asr-26-src) is deleted afterwards unless --keep-source is given.
training_args.bin (a pickle, not needed) is never downloaded.
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from vv.config import CONFIG  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep-source", action="store_true")
    a = ap.parse_args()
    import ctranslate2.converters as c
    from huggingface_hub import snapshot_download
    from transformers import WhisperTokenizerFast

    if (CONFIG.taigi_path / "model.bin").is_file() and (CONFIG.taigi_path / "tokenizer.json").is_file():
        print("breeze: present", CONFIG.taigi_path)
        return
    src = CONFIG.models_dir / "breeze-asr-26-src"
    snapshot_download(CONFIG.taigi_repo, revision=CONFIG.taigi_revision, local_dir=src,
                      ignore_patterns=["training_args.bin"])
    WhisperTokenizerFast.from_pretrained(src).save_pretrained(src)  # repo has no tokenizer.json
    c.TransformersConverter(str(src), copy_files=["tokenizer.json", "preprocessor_config.json"],
                            load_as_float16=True).convert(str(CONFIG.taigi_path), quantization="float16", force=True)
    print("converted ->", CONFIG.taigi_path)
    if not a.keep_source:
        shutil.rmtree(src)
        print("removed", src)


if __name__ == "__main__":
    main()
