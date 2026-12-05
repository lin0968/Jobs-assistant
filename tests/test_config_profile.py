"""VV_PROFILE: the default profile keeps the earlier values; "small" (16 GB cards) changes the memory defaults;
an explicitly set VV_* variable always wins; an unknown profile is an error."""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIELDS = "llm_gpu_memory_utilization llm_max_model_len llm_kv_cache_bytes llm_max_batch_tokens llm_max_num_seqs tts_threads"


def _cfg(**env):
    clean = {k: v for k, v in os.environ.items() if not k.startswith("VV_")}
    clean.update(env)
    code = f"from vv.config import CONFIG as c; print(*[getattr(c, f) for f in {FIELDS.split()!r}])"
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=clean, capture_output=True, text=True)
    return r.returncode, r.stdout.split(), r.stderr


def test_default_profile_unchanged():
    rc, out, err = _cfg()
    assert rc == 0, err
    assert out == ["0.33", "8192", "0", "0", "4", "8"]
    assert _cfg(VV_PROFILE="default")[1] == out


def test_small_profile():
    rc, out, err = _cfg(VV_PROFILE="small")
    assert rc == 0, err
    assert out == ["0.4", "4096", str(512 * 1024 * 1024), "2048", "2", "4"]


def test_explicit_variable_wins_over_profile():
    _, out, _ = _cfg(VV_PROFILE="small", VV_LLM_MAX_LEN="6144", VV_TTS_THREADS="6")
    assert out[1] == "6144" and out[5] == "6"


def test_unknown_profile_is_an_error():
    rc, _, err = _cfg(VV_PROFILE="huge")
    assert rc != 0 and "unknown VV_PROFILE" in err
