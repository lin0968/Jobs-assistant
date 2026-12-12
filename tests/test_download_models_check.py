"""scripts/download_models.py --check: offline presence check against a temp models dir (no network)."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "download_models.py"


def run_check(models: Path, *which: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "VV_MODELS_DIR": str(models), "VV_TTS_MULTILANG_DIR": str(models / "tts" / "kokoro-multi-lang-v1_0"),
           "HF_HUB_OFFLINE": "1", "no_proxy": "*", "https_proxy": "http://127.0.0.1:9", "http_proxy": "http://127.0.0.1:9"}
    env.pop("VV_KWS_MODEL", None)
    return subprocess.run([sys.executable, str(SCRIPT), "--check", *which], env=env, capture_output=True, text=True,
                          timeout=60)


def touch(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")


def fill(models: Path) -> None:
    for f in ("config.json", "model.safetensors-00001-of-00001.safetensors", "tokenizer.json"):
        touch(models / "Qwen3.5-2B" / f)
    for f in ("model.bin", "tokenizer.json", "config.json"):
        touch(models / "whisper-large-v3-turbo" / f)
    for d in ("vits-melo-tts-zh_en", "kokoro-multi-lang-v1_1"):
        for f in ("tokens.txt", "model.onnx"):
            touch(models / "tts" / d / f)
    for f in ("tokens.txt", "en.phone"):
        touch(models / "kws" / "sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20" / f)


def test_check_empty_dir_lists_everything(tmp_path):
    r = run_check(tmp_path)
    assert r.returncode == 1
    for name in ("llm", "asr", "vits-melo-tts-zh_en", "kokoro-multi-lang-v1_1", "kws"):
        assert name in r.stdout
    assert "kokoro-multi-lang-v1_0" not in r.stdout  # optional model is not in the default selection
    assert not list(tmp_path.rglob("*"))  # nothing downloaded or created


def test_check_all_present(tmp_path):
    fill(tmp_path)
    r = run_check(tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "all present" in r.stdout


@pytest.mark.parametrize("victim,name", [
    ("Qwen3.5-2B/tokenizer.json", "llm"),
    ("whisper-large-v3-turbo/model.bin", "asr"),
    ("tts/vits-melo-tts-zh_en/model.onnx", "vits-melo-tts-zh_en"),
    ("kws/sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20/en.phone", "kws"),
])
def test_check_one_missing_or_empty(tmp_path, victim, name):
    fill(tmp_path)
    (tmp_path / victim).unlink()
    r = run_check(tmp_path)
    assert r.returncode == 1 and name in r.stdout
    (tmp_path / victim).write_bytes(b"")  # empty file (interrupted download) counts as missing
    r = run_check(tmp_path)
    assert r.returncode == 1 and name in r.stdout


def test_check_selection(tmp_path):
    fill(tmp_path)
    (tmp_path / "Qwen3.5-2B" / "tokenizer.json").unlink()
    assert run_check(tmp_path, "asr", "tts", "kws").returncode == 0
    assert run_check(tmp_path, "llm").returncode == 1
    r = run_check(tmp_path, "tts-ml")
    assert r.returncode == 1 and "kokoro-multi-lang-v1_0" in r.stdout
