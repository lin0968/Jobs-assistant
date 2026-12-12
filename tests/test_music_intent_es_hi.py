"""Music intent phrases in Spanish and Hindi (rules only, no I/O)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from vv.music import DEFAULT_QUERY, detect_music_intent  # noqa: E402

MUSIC = [
    # Spanish
    ("pon Despacito", "Despacito", "single"),
    ("Pon Despacito de Luis Fonsi.", "Despacito de Luis Fonsi", "single"),
    ("ponme La Bamba", "La Bamba", "single"),
    ("reproduce Bailando de Enrique Iglesias", "Bailando de Enrique Iglesias", "single"),
    ("¿Puedes poner Vivir mi vida?", "Vivir mi vida", "single"),
    ("oye, pon la canción Hawái por favor", "Hawái", "single"),
    ("quiero escuchar Shakira", "Shakira", "single"),
    ("pon canciones de Shakira", "Shakira canciones", "list"),
    ("pon música", DEFAULT_QUERY["es"], "list"),
    ("pon una canción", DEFAULT_QUERY["es"], "single"),
    # Hindi
    ("तुम ही हो चलाओ", "तुम ही हो", "single"),
    ("केसरिया गाना चलाओ", "केसरिया", "single"),
    ("अरिजीत सिंह का गाना बजाओ", "अरिजीत सिंह", "single"),
    ("अरिजीत सिंह के गाने चलाओ", "अरिजीत सिंह songs", "list"),
    ("कोई गाना चला दो", DEFAULT_QUERY["hi"], "single"),
    ("प्लीज़ कुछ संगीत बजाओ", DEFAULT_QUERY["hi"], "list"),
    ("मुझे केसरिया सुनना है", "केसरिया", "single"),
    ("गाना लगाओ", DEFAULT_QUERY["hi"], "single"),
]

NOT_MUSIC = [
    # Spanish
    "pon la mesa", "ponme una alarma a las siete", "pon atención", "pon el temporizador de cinco minutos",
    "¿qué tiempo hace hoy?", "¿Qué ves en la foto?", "hola, ¿cómo estás?", "me gusta la música",
    "reproduce the results of the experiment",
    # Hindi
    "पंखा चलाओ", "गाड़ी चलाओ", "ताली बजाओ", "एक कहानी सुनाओ", "कोई चुटकुला सुनाओ", "आज का मौसम कैसा है?",
    "इस तस्वीर में क्या है?", "खाना लगाओ", "नमस्ते, आप कैसे हैं?",
]


@pytest.mark.parametrize("text,query,mode", MUSIC)
def test_music(text, query, mode):
    it = detect_music_intent(text)
    assert (it.kind, it.query, it.mode) == ("music", query, mode)


@pytest.mark.parametrize("text", NOT_MUSIC)
def test_not_music(text):
    assert detect_music_intent(text).kind in ("none", "maybe") and detect_music_intent(text).kind != "music"


def test_english_and_chinese_unchanged():
    assert detect_music_intent("play Yellow by Coldplay").query == "Yellow by Coldplay"
    assert detect_music_intent("put on some jazz").kind == "music"
    assert detect_music_intent("播放周杰倫的晴天").kind == "music"
