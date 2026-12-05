"""Music intent rules (detect_music_intent) and the LLM fallback (classify_music). No I/O."""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from vv.music import DEFAULT_QUERY, Intent, classify_music, detect_music_intent  # noqa: E402

EN_DEFAULT = DEFAULT_QUERY["en"]
ZH_DEFAULT = DEFAULT_QUERY["zh"]

POSITIVE = [
    # English
    ("play Yellow by Coldplay", "Yellow by Coldplay"),
    ("Play Yellow by Coldplay.", "Yellow by Coldplay"),
    ("please play Bohemian Rhapsody", "Bohemian Rhapsody"),
    ("Can you play Shape of You?", "Shape of You"),
    ("could you please play Hotel California", "Hotel California"),
    ("Hey, play Blinding Lights", "Blinding Lights"),
    ("hey can you play the song Yellow", "Yellow"),
    ("play the song Let It Be", "Let It Be"),
    ("play a song called Imagine", "Imagine"),
    ("play some jazz", "jazz"),
    ("play me some Jay Chou", "Jay Chou"),
    ("play me Yesterday", "Yesterday"),
    ("play songs by Taylor Swift", "Taylor Swift"),
    ("play some music by Adele", "Adele"),
    ("play The Beatles", "The Beatles"),
    ("play Stand by Me", "Stand by Me"),
    ("play Hey Jude", "Hey Jude"),
    ("play Despacito on YouTube", "Despacito"),
    ("play Bad Guy please", "Bad Guy"),
    ("put on some Miles Davis", "Miles Davis"),
    ("put on Kind of Blue", "Kind of Blue"),
    ("I want to hear Yellow", "Yellow"),
    ("I want to listen to Coldplay", "Coldplay"),
    ("I'd like to listen to lo-fi beats", "lo-fi beats"),
    ("I'd like to hear Clair de Lune", "Clair de Lune"),
    ("I wanna hear Bruno Mars", "Bruno Mars"),
    ("let me hear Fly Me to the Moon", "Fly Me to the Moon"),
    ("let's listen to Norah Jones", "Norah Jones"),
    ("I'd like you to play Dancing Queen", "Dancing Queen"),
    ("okay play \"Viva la Vida\"", "Viva la Vida"),
    ("play some music", EN_DEFAULT),
    ("play music", EN_DEFAULT),
    ("please play a song", EN_DEFAULT),
    ("can you play something", EN_DEFAULT),
    ("play 周杰倫的晴天", "周杰倫 晴天"),
    # Chinese (Traditional and Simplified, with and without punctuation)
    ("播放晴天", "晴天"),
    ("播放周杰倫的晴天", "周杰倫 晴天"),
    ("播放 Yellow", "Yellow"),
    ("播晴天", "晴天"),
    ("放晴天", "晴天"),
    ("幫我放周杰倫的歌", "周杰倫"),
    ("帮我放周杰伦的歌", "周杰伦"),
    ("幫我放周杰倫的晴天好嗎", "周杰倫 晴天"),
    ("我想聽周杰倫", "周杰倫"),
    ("我想听稻香", "稻香"),
    ("我要聽告白氣球", "告白氣球"),
    ("我要听《七里香》", "七里香"),
    ("來一首周杰倫的歌", "周杰倫"),
    ("来一首晴天吧", "晴天"),
    ("放一首鄧紫棋的光年之外", "鄧紫棋 光年之外"),
    ("唱晴天給我聽", "晴天"),
    ("聽一下晴天", "晴天"),
    ("請播放「小幸運」。", "小幸運"),
    ("请播放夜曲这首歌", "夜曲"),
    ("可以放五月天的歌嗎", "五月天"),
    ("播放 周杰倫 的 晴天", "周杰倫 晴天"),
    ("放輕音樂", "輕音樂"),
    ("放點音樂", ZH_DEFAULT),
    ("放点音乐吧", ZH_DEFAULT),
    ("放首歌", ZH_DEFAULT),
    ("來首歌吧", ZH_DEFAULT),
    ("播放音樂", ZH_DEFAULT),
    ("我想聽歌", ZH_DEFAULT),
    ("播放下雨天", "下雨天"),
    ("播個周杰倫", "周杰倫"),
    ("你可以播放周杰倫嗎", "周杰倫"),
]

NEGATIVE = [
    "play a game", "let's play chess", "how do I play guitar", "play with the dog", "who sang Yellow?",
    "what is this song", "what song is this?", "playground", "play the guitar", "play chess with me",
    "can you play a game with me", "play it again", "play dead", "play", "what do you see",
    "tell me about this picture", "hello", "how are you today", "I want to hear your opinion",
    "I'd like to hear more about that", "I want to hear a joke", "put on your glasses", "put on a coat",
    "the kids play outside", "I love this song",
    "播放速度太快", "我想玩遊戲", "放在桌上", "放心", "放假", "放學", "解放", "開放", "我想聽你說",
    "我想聽聽你的意見", "播報新聞", "播新聞", "廣播", "這是什麼歌", "這首歌叫什麼", "你好", "這是什麼",
    "放大一點", "放鬆一下", "放這裡", "幫我放在桌上", "我想聽故事", "聽不懂", "聽說今天會下雨",
    "再放一次", "我想聽", "播放下一首", "play the next song", "stop the music", "放牛", "放這首歌", "放學了嗎", "誰唱的", "好聽", "", "   ",
]

MAYBE = [
    "I'm in the mood for some Jay Chou",
    "something relaxing to listen to?",
    "有沒有好聽的歌",
    "I need some music to focus",
    "我今天心情不好想要一些音樂",
]


@pytest.mark.parametrize("text,query", POSITIVE)
def test_music_positive(text, query):
    assert detect_music_intent(text) == Intent("music", query)


@pytest.mark.parametrize("text", NEGATIVE)
def test_music_negative(text):
    assert detect_music_intent(text).kind == "none"


@pytest.mark.parametrize("text", MAYBE)
def test_music_maybe(text):
    assert detect_music_intent(text).kind == "maybe"


def test_counts():
    assert len(POSITIVE) + len(NEGATIVE) + len(MAYBE) >= 60


def test_query_cap_and_bad_input():
    r = detect_music_intent("play " + "x" * 250)
    assert r.kind == "music" and len(r.query) <= 100
    assert detect_music_intent(None).kind == "none"  # type: ignore[arg-type]
    assert detect_music_intent("play " + "a " * 400).kind == "none"  # long text is chat, not a command


def _complete(reply=None, exc=None):
    seen = {}

    async def complete(system, user, max_tokens):
        seen.update(system=system, user=user, max_tokens=max_tokens)
        if exc:
            raise exc
        return reply

    return complete, seen


def test_classify_good_json():
    complete, seen = _complete('{"music": true, "query": "Jay Chou"}')
    assert asyncio.run(classify_music("I'm in the mood for some Jay Chou", complete)) == Intent("music", "Jay Chou")
    assert "JSON" in seen["system"] and seen["max_tokens"] <= 40


def test_classify_json_with_noise():
    complete, _ = _complete('Sure! {"music": true, "query": "《晴天》"} done')
    assert asyncio.run(classify_music("有沒有好聽的歌", complete)) == Intent("music", "晴天")


def test_classify_music_without_query_uses_default():
    complete, _ = _complete('{"music": true, "query": ""}')
    assert asyncio.run(classify_music("有沒有好聽的歌", complete)) == Intent("music", ZH_DEFAULT)


@pytest.mark.parametrize("reply", ['{"music": false, "query": ""}', "no", "", None, "{not json}", "[1,2]",
                                   '{"music": "yes", "query": "x"}'])
def test_classify_negative_or_junk(reply):
    complete, _ = _complete(reply)
    assert asyncio.run(classify_music("something to listen to?", complete)).kind == "none"


def test_classify_never_raises():
    complete, _ = _complete(exc=RuntimeError("boom"))
    assert asyncio.run(classify_music("something to listen to?", complete)).kind == "none"
