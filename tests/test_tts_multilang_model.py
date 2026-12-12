"""Optional Kokoro v1.0 multi-lang model (es/hi speakers): skipped when the model is absent."""
import pytest

from vv.config import CONFIG
from vv.tts import SpeechSynthesizer, voice_for

MODEL = CONFIG.tts_multilang_path / "model.onnx"


def test_es_hi_text_only_by_default():
    # Defaults stay -1: sherpa-onnx >= 2.0 cannot phonemize es/hi without an external phonemizer.
    assert CONFIG.tts_es_voice == -1 and CONFIG.tts_hi_voice == -1
    assert voice_for("es", CONFIG, multilang_loaded=True) is None
    assert not SpeechSynthesizer(CONFIG).can_speak("hi")


@pytest.mark.skipif(not MODEL.is_file(), reason="kokoro-multi-lang-v1_0 not installed")
def test_documented_speaker_ids_match_model_metadata():
    ort = pytest.importorskip("onnxruntime")
    meta = ort.InferenceSession(str(MODEL), providers=["CPUExecutionProvider"]).get_modelmeta().custom_metadata_map
    ids = dict(p.split("->")[::-1] for p in meta["id2speaker"].split(","))
    assert {k: int(ids[k]) for k in ("ef_dora", "em_alex", "em_santa", "hf_alpha", "hf_beta", "hm_omega", "hm_psi")} \
        == {"ef_dora": 28, "em_alex": 29, "em_santa": 53, "hf_alpha": 31, "hf_beta": 32, "hm_omega": 33, "hm_psi": 34}
