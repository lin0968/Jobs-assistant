"""Music intent rules (detect_music_intent) and the LLM fallback (classify_music). No I/O."""
from __future__ import annotations

import asyncio
import dataclasses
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
    # (text, query) for one song, (text, query, "list") for a song list
    ("play songs by Taylor Swift", "Taylor Swift songs", "list"),
    ("play some music by Adele", "Adele songs", "list"),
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
    ("play some music", EN_DEFAULT, "list"),
    ("play music", EN_DEFAULT, "list"),
    ("please play a song", EN_DEFAULT),
    ("can you play something", EN_DEFAULT),
    ("play 周杰倫的晴天", "周杰倫 晴天"),
    # Chinese (Traditional and Simplified, with and without punctuation)
    ("播放晴天", "晴天"),
    ("播放周杰倫的晴天", "周杰倫 晴天"),
    ("播放 Yellow", "Yellow"),
    ("播晴天", "晴天"),
    ("放晴天", "晴天"),
    ("幫我放周杰倫的歌", "周杰倫 歌曲", "list"),
    ("帮我放周杰伦的歌", "周杰伦 歌曲", "list"),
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
    ("可以放五月天的歌嗎", "五月天 歌曲", "list"),
    ("播放 周杰倫 的 晴天", "周杰倫 晴天"),
    ("放輕音樂", "輕音樂"),
    ("放點音樂", ZH_DEFAULT, "list"),
    ("放点音乐吧", ZH_DEFAULT, "list"),
    ("放首歌", ZH_DEFAULT),
    ("來首歌吧", ZH_DEFAULT),
    ("播放音樂", ZH_DEFAULT, "list"),
    ("我想聽歌", ZH_DEFAULT, "list"),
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
    "再放一次", "我想聽", "放牛", "放這首歌", "放學了嗎", "誰唱的", "好聽", "", "   ",
]

MAYBE = [
    "I'm in the mood for some Jay Chou",
    "something relaxing to listen to?",
    "有沒有好聽的歌",
    "I need some music to focus",
    "我今天心情不好想要一些音樂",
]


@pytest.mark.parametrize("case", POSITIVE, ids=[c[0] for c in POSITIVE])
def test_music_positive(case):
    text, query, mode = (*case, "single")[:3]
    assert detect_music_intent(text) == Intent("music", query, mode)


@pytest.mark.parametrize("text", NEGATIVE)
def test_music_negative(text):
    assert detect_music_intent(text).kind == "none"


@pytest.mark.parametrize("text", MAYBE)
def test_music_maybe(text):
    assert detect_music_intent(text).kind == "maybe"


def test_counts():
    assert len(POSITIVE) + len(NEGATIVE) + len(MAYBE) >= 60


# ---- Playlists (UI v3.1): list requests, single requests that must stay single, player control ----

LIST = [
    # English (speech recognition: often no punctuation)
    ("play songs by Coldplay", "Coldplay songs"),
    ("Play songs by Coldplay.", "Coldplay songs"),
    ("play some Coldplay songs", "Coldplay songs"),
    ("play Coldplay songs", "Coldplay songs"),
    ("can you play some Taylor Swift songs please", "Taylor Swift songs"),
    ("play Coldplay's greatest hits", "Coldplay greatest hits"),
    ("play the greatest hits by Queen", "Queen greatest hits"),
    ("play the best of Queen", "best of Queen"),
    ("play top songs by Adele", "Adele top songs"),
    ("play an Adele playlist", "Adele playlist"),
    ("play Adele playlist", "Adele playlist"),
    ("play a chill playlist", "chill playlist"),
    ("play more Coldplay", "Coldplay songs"),
    ("play more Coldplay songs", "Coldplay songs"),
    ("play more music", EN_DEFAULT),
    ("I want to listen to Coldplay songs", "Coldplay songs"),
    ("I'd like to hear some Beatles songs", "Beatles songs"),
    ("hey play me some songs by Norah Jones", "Norah Jones songs"),
    ("play classical music", "classical music"),
    ("play songs", EN_DEFAULT),
    ("play 周杰倫的歌", "周杰倫 歌曲"),
    # Chinese
    ("播放周杰倫的歌", "周杰倫 歌曲"),
    ("播放周杰倫的歌。", "周杰倫 歌曲"),
    ("播放周杰倫的歌曲", "周杰倫 歌曲"),
    ("我想聽周杰倫的歌曲", "周杰倫 歌曲"),
    ("我想听周杰伦的歌", "周杰伦 歌曲"),
    ("來幾首周杰倫", "周杰倫 歌曲"),
    ("來幾首周杰倫的歌", "周杰倫 歌曲"),
    ("来几首周杰伦的歌吧", "周杰伦 歌曲"),
    ("播放周杰倫的歌單", "周杰倫 歌單"),
    ("播放周杰倫的精選", "周杰倫 精選"),
    ("放一些周杰倫的歌", "周杰倫 歌曲"),
    ("播周杰倫的歌給我聽", "周杰倫 歌曲"),
    ("請播放五月天的音樂", "五月天 歌曲"),
    ("播放周杰倫歌曲", "周杰倫 歌曲"),
    ("來點周杰倫", "周杰倫 歌曲"),
    ("放點音樂吧", ZH_DEFAULT),
]

SINGLE = [
    ("play Yellow", "Yellow"),
    ("play Coldplay", "Coldplay"),  # artist only: rules cannot tell an artist from a title -> one song
    ("play the song Yellow by Coldplay", "Yellow by Coldplay"),
    ("play a song", EN_DEFAULT),
    ("play something", EN_DEFAULT),
    ("play some jazz", "jazz"),
    ("put on Kind of Blue", "Kind of Blue"),
    ("播放周杰倫的晴天", "周杰倫 晴天"),
    ("播放晴天這首歌", "晴天"),
    ("來一首周杰倫的歌", "周杰倫"),
    ("來首歌", ZH_DEFAULT),
    ("放輕音樂", "輕音樂"),
    ("我想聽周杰倫", "周杰倫"),
]

CONTROL = [
    ("next song", "next"), ("Next song.", "next"), ("skip", "next"), ("skip this song", "next"),
    ("please skip", "next"), ("play the next song", "next"), ("can you play the next song please", "next"),
    ("go to the next track", "next"), ("下一首", "next"), ("播放下一首", "next"), ("換一首", "next"),
    ("跳過", "next"), ("請幫我跳過這首", "next"), ("下一首歌吧", "next"),
    ("previous song", "previous"), ("go back to the last song", "previous"), ("play the previous song", "previous"),
    ("上一首", "previous"), ("播放上一首", "previous"),
    ("stop the music", "stop"), ("stop playing", "stop"), ("please stop the music", "stop"),
    ("turn off the music", "stop"), ("停止音樂", "stop"), ("停止播放", "stop"), ("不要聽了", "stop"),
    ("關掉音樂", "stop"), ("把音樂關掉", "stop"),
    ("pause the music", "pause"), ("pause", "pause"), ("Pause.", "pause"), ("暫停音樂", "pause"), ("暫停", "pause"),
    ("請暫停一下", "pause"),
    ("resume", "resume"), ("continue playing", "resume"), ("resume the music", "resume"), ("keep playing", "resume"),
    ("繼續播放", "resume"), ("继续播放", "resume"), ("繼續放音樂", "resume"),
]

NOT_CONTROL = [
    "what's the next song about", "what is the next song", "stop telling me that", "stop", "next", "go back",
    "skip the intro", "pause for a second and think", "resume my essay", "continue", "continue the story",
    "can you stop talking", "the next song is great", "停止", "繼續", "下一個問題", "跳過這一題", "暫停一下再說吧好不好我想想",
    "下一首歌是什麼", "不要停", "上一首歌叫什麼名字",
]


@pytest.mark.parametrize("text,query", LIST)
def test_list_requests(text, query):
    assert detect_music_intent(text) == Intent("music", query, "list")


@pytest.mark.parametrize("text,query", SINGLE)
def test_single_stays_single(text, query):
    assert detect_music_intent(text) == Intent("music", query, "single")


@pytest.mark.parametrize("text,action", CONTROL)
def test_control_commands(text, action):
    r = detect_music_intent(text)
    assert (r.kind, r.action, r.query) == ("control", action, "")


@pytest.mark.parametrize("text", NOT_CONTROL)
def test_not_control(text):
    assert detect_music_intent(text).kind != "control"


def test_intent_defaults_and_frozen():
    i = Intent("music", "x")
    assert (i.mode, i.action) == ("single", "") and i == Intent("music", "x", "single", "")
    with pytest.raises(dataclasses.FrozenInstanceError):
        i.mode = "list"  # type: ignore[misc]


def test_playlist_counts():
    assert len(LIST) + len(SINGLE) + len(CONTROL) + len(NOT_CONTROL) >= 30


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
    assert "JSON" in seen["system"] and '"list"' in seen["system"] and seen["max_tokens"] <= 40


@pytest.mark.parametrize("reply,mode", [('{"music": true, "query": "Jay Chou songs", "list": true}', "list"),
                                        ('{"music": true, "query": "Jay Chou", "list": false}', "single"),
                                        ('{"music": true, "query": "Jay Chou", "list": "yes"}', "single")])
def test_classify_list_flag(reply, mode):
    complete, _ = _complete(reply)
    r = asyncio.run(classify_music("I'm in the mood for some Jay Chou", complete))
    assert r.kind == "music" and r.mode == mode and r.query.startswith("Jay Chou")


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
