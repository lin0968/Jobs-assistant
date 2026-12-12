"""Music requests: intent detection, YouTube search (Data API v3, server-side) and the spoken reply.

Privacy and secrets:
- The optional API key is read once at start (env VV_YOUTUBE_API_KEY or the key file); it is sent only in the
  "X-Goog-Api-Key" header, never in a URL, a log line or an exception message.
- Logs carry only the status, cache hit/miss, result count and timing: never the query or the key.

Query cleanup decisions (detect_music_intent):
- Only a command at the start of the utterance counts (after polite openers such as "please", "can you",
  "hey", "請", "幫我"); words that merely contain 放/播/play elsewhere are not music.
- "X by Y" is kept verbatim ("Yellow by Coldplay"): YouTube search handles it well, and dropping "by" would
  break titles such as "Stand by Me".
- Filler is removed: "the song", "some", "me", "on YouTube", "please", "for me"; 一首/首/的歌/這首歌/好嗎/吧/給我聽.
- Chinese "ARTIST的TITLE" becomes "ARTIST TITLE" (周杰倫的晴天 -> 周杰倫 晴天) when the artist part has 2+ chars.
- A generic request without a name ("play some music", "放點音樂") uses a default query: "relaxing music" in
  English, "輕音樂" in Chinese.
- Quotes and brackets 「」《》〈〉"" are removed, trailing punctuation is stripped, the query is capped at 100
  chars; an empty query means "none".

Playlists (UI v3.1):
- mode "list" when several songs are asked for: "songs by X", "(some) X songs", "X's greatest hits", "best of X",
  "X playlist", "play more X", 「X的歌/的歌曲/的音樂/的歌單/的精選」, 「來幾首X」, 「放一些X的歌」, 「來點X」. The list query is
  "X songs" / "X 歌曲", or keeps the playlist words ("Coldplay greatest hits", "chill playlist", "周杰倫 歌單").
  Generic plural requests ("play some music", 「放點音樂」, 「播放音樂」) are lists; "play a song", 「放首歌」 and
  「來一首X的歌」 (explicit 一首) stay single.
- "play Coldplay" (a bare name) and "play some jazz" stay single: rules cannot tell an artist from a title.
- 「播放周杰倫的晴天」 is single (ARTIST的TITLE); only the 的歌/的歌曲/的音樂/的歌單/的精選 endings make a list.
- kind "control" (action next/previous/stop/pause/resume) only for whole short commands, with optional openers
  and "please": "next song", "skip", 「下一首」, 「換一首」, "stop the music", 「暫停」, "resume", 「繼續播放」. Bare
  "stop", "next", "continue", 「停止」, 「繼續」 are not commands (they are common in chat).
"""
from __future__ import annotations

import asyncio
import html
import json
import logging
import os
import re
import stat
import time
import urllib.parse
from collections import OrderedDict, deque
from dataclasses import asdict, dataclass, field
from typing import Any, Awaitable, Callable

from typing import TYPE_CHECKING

if TYPE_CHECKING:  # httpx is imported only when a real search runs: it adds seconds to the app's start
    import httpx

from .config import CONFIG

log = logging.getLogger("vision-voice")

QUERY_MAX = 100
DEFAULT_QUERY = {"en": "relaxing music", "zh": "輕音樂", "es": "música relajante", "hi": "सुकून भरा संगीत"}

# ---------------------------------------------------------------------------------------------------------------
# Intent detection (rules only, no I/O)
# ---------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Intent:
    kind: str  # "music" | "control" | "none" | "maybe"
    query: str = ""
    mode: str = "single"  # music: "single" (one song) | "list" (a song list)
    action: str = ""  # control: "next" | "previous" | "stop" | "pause" | "resume"


NONE = Intent("none", "")

_CJK = "㐀-䶿一-鿿豈-﫿"
_HAS_CJK = re.compile(f"[{_CJK}]")
_CJK_SPACE = re.compile(f"(?<=[{_CJK}])\\s+(?=[{_CJK}])")
_CTRL = re.compile(r"[\x00-\x1f\x7f-\x9f​-‏  ﻿]")
_QUOTES = re.compile(r"[「」『』《》〈〉\"“”„‟«»【】\[\]()（）]")
_EDGE_PUNCT = " \t\r\n.,!?;:~…。，！？；：、·'‘’`-—"


def _has_cjk(s: str) -> bool:
    return bool(_HAS_CJK.search(s))


def clean_query(q: str) -> str:
    """Normalise a search query for display and search: no quotes/brackets/control chars, trimmed, capped."""
    q = _CTRL.sub(" ", q or "")
    q = _QUOTES.sub(" ", q)
    q = re.sub(r"\s+", " ", q)
    q = q.strip(_EDGE_PUNCT)
    if len(q) > QUERY_MAX:
        q = q[:QUERY_MAX].rstrip(_EDGE_PUNCT)
    return q


# ---- English ----

_EN_OPENER = re.compile(
    r"^(?:hey|hi|hello|ok|okay|so|well|alright|all right|um+|uh+|please|pls|just|now|"
    r"(?:can|could|would|will) you(?: please)?|"
    r"i(?:'d| would) like you to|i want you to|i need you to|go ahead and|"
    r"(?:would|do) you mind)\b[\s,]*",
    re.I,
)
_EN_TRAIL = re.compile(
    r"(?:[\s,]+(?:on youtube|from youtube|for me|for us|please|now|right now|thanks|thank you|again|"
    r"if you can|if you could|ok|okay))+$",
    re.I,
)
_EN_COMMANDS = [
    # (regex, kind) where kind "play" applies the play blocklist and "hear" the listen/hear blocklist
    (re.compile(r"^play\s+(?P<q>.+)$", re.I), "play"),
    (re.compile(r"^put\s+on\s+(?P<q>.+)$", re.I), "put"),
    (re.compile(r"^(?:i\s+)?(?:want|wanna|would like|'d like|d like)\s+(?:to\s+)?(?:hear|listen\s+to)\s+(?P<q>.+)$",
                re.I), "hear"),
    (re.compile(r"^i(?:'d| would)\s+like\s+to\s+(?:hear|listen\s+to)\s+(?P<q>.+)$", re.I), "hear"),
    (re.compile(r"^i\s+want\s+to\s+(?:hear|listen\s+to)\s+(?P<q>.+)$", re.I), "hear"),
    (re.compile(r"^let\s+me\s+(?:hear|listen\s+to)\s+(?P<q>.+)$", re.I), "hear"),
    (re.compile(r"^let'?s\s+(?:hear|listen\s+to)\s+(?P<q>.+)$", re.I), "hear"),
]
_EN_FILLER = re.compile(
    r"^(?:(?:me|us)\s+)?(?:some\s+)?"
    r"(?:(?:the|a|that|this|some)\s+(?:songs?|tracks?|tunes?|music)\s+(?:(?:called|named|by|from)\s+)?"
    r"|(?:songs?|tracks?|tunes?|music)\s+(?:called|named|by|from)\s+)?",
    re.I,
)
_EN_GENERIC = re.compile(
    r"^(?:(?:me|us)\s+)?(?:(?:some|a|any|the)\s+)?(?:(?:good|nice|great|random|cool)\s+)?"
    r"(?:music|songs?|tunes?|tracks?|something|anything)$",
    re.I,
)
_EN_PLAY_BLOCK = re.compile(
    r"^(?:(?:a|an|the|some|with|me|us)\s+)?(?:"
    r"games?|video\s?games?|chess|cards?|poker|checkers|sudoku|tag|hide and seek|catch|ball|football|soccer|"
    r"basketball|baseball|tennis|golf|volleyball|outside|dead|fair|nice|along|around|safe|it safe|it cool|"
    r"role|part|trick|tricks|joke|pranks?|guitar|piano|violin|drums|ukulele|flute|"
    r"cello|harmonica|saxophone|trumpet|minecraft|roblox|fortnite|with\b.*|it\b.*|that\b.*|this\b.*|again|"
    r"back|by ear|next\b.*|previous\b.*|(?:the )?(?:next|previous|last|same)\b.*|devil'?s advocate|pretend|house|doctor|mahjong|go|ping pong|badminton|truth or dare|"
    r"twenty questions|20 questions|i spy|rock paper scissors|a game\b.*|game\b.*|games\b.*|chess\b.*"
    r")$",
    re.I,
)
_EN_HEAR_BLOCK = re.compile(
    r"^(?:about\b|more\b|your\b|you\b|yours\b|what\b|how\b|why\b|when\b|where\b|who\b|from\b|it\b|that\b|"
    r"this\b|them\b|him\b|her\b|me\b|us\b|everything\b|anything else|a joke|jokes?\b|a story|stories|"
    r"the news|news\b|the weather|weather\b|an? (?:explanation|answer|opinion|idea)|the answer|"
    r"opinions?|thoughts?|ideas?|advice|feedback|the rest|the details|details\b|my\b)",
    re.I,
)
_EN_PUT_BLOCK = re.compile(
    r"^(?:(?:my|your|a|an|the|some|his|her)\s+)?(?:coat|jacket|shoes?|socks|hat|cap|glasses|clothes|shirt|"
    r"dress|pants|makeup|weight|lipstick|sunscreen|gloves|mask|the kettle|kettle|a show|the brakes|brakes|"
    r"hold|the lights?|lights?|airs|a smile|a brave face|it\b.*|that\b.*|this\b.*)$",
    re.I,
)
_EN_QUESTION = re.compile(
    r"^(?:what|what's|whats|who|who's|whose|which|how|why|where|when|is|are|was|were|does|do|did|has|have|"
    r"tell me|describe|name)\b",
    re.I,
)
_EN_MAYBE = re.compile(
    r"\b(?:songs?|music|tunes?|playlist|listen\s+to|in\s+the\s+mood\s+for|soundtrack)\b", re.I
)
_EN_NOT_MAYBE = re.compile(
    r"\b(?:this|that)\s+(?:song|music|tune)\b|^(?:stop|pause|turn|skip|mute|resume)\b|\blisten\s+to\s+(?:me|you|this|that|him|her|them|what)\b", re.I
)


def _strip_en_openers(s: str) -> str:
    prev = None
    while prev != s:
        prev = s
        s = _EN_OPENER.sub("", s, count=1).lstrip(" ,")
    return s


# List requests ("play songs by X", "play X's greatest hits", "play more X", "play a chill playlist").
# Each pattern returns the list-search query; "{x}" is the artist/topic.
_EN_LIST_PATTERNS = [
    (re.compile(r"^(?:songs|tracks|tunes|music|hits)\s+(?:by|from|of)\s+(?P<x>.+)$", re.I), "{x} songs"),
    (re.compile(r"^(?:the\s+)?(?P<w>greatest|best|top|biggest)\s+(?P<n>hits|songs|tracks)\s+(?:by|from|of)\s+"
                r"(?P<x>.+)$", re.I), "{x} {w} {n}"),
    (re.compile(r"^(?:the\s+)?best\s+of\s+(?P<x>.+)$", re.I), "best of {x}"),
    (re.compile(r"^(?:(?:an?|the|my|some)\s+)?(?P<x>.+?)(?:'s|s')?\s+(?P<w>(?:greatest|best|top|biggest)\s+"
                r"(?:hits|songs|tracks)|hits|playlist|mix)$", re.I), "{x} {w}"),
    (re.compile(r"^(?P<x>.+?)(?:'s|s')?\s+(?:songs|tracks|tunes)$", re.I), "{x} songs"),
    (re.compile(r"^(?P<x>.+?)\s+music$", re.I), "{x} music"),
]
_EN_MORE = re.compile(r"^(?:some\s+)?more\s+(?:of\s+)?(?P<x>.+)$", re.I)
_EN_SOME = re.compile(r"^(?:some|a few|a couple of|a couple|few|several)\s+", re.I)
_EN_GENERIC_LIST = re.compile(r"\b(?:music|songs|tunes|tracks)$", re.I)


def _en_list_query(q: str) -> str | None:
    """The list-search query when q (the text after "play"/"listen to") asks for several songs, else None."""
    s = re.sub(r"^(?:me|us)\s+", "", q, flags=re.I)
    m = _EN_MORE.match(s)
    more = bool(m)
    if m:
        s = m.group("x")
    s = _EN_SOME.sub("", s, count=1).strip(_EDGE_PUNCT)
    if more and _EN_GENERIC.match(s):
        return DEFAULT_QUERY["en"]
    for rx, fmt in _EN_LIST_PATTERNS:
        m = rx.match(s)
        if m:
            g = {k: clean_query(v or "") for k, v in m.groupdict().items()}
            x = g["x"]
            if not x or _EN_GENERIC.match(x) or re.fullmatch(r"(?:the|a|an|my|some|this|that)", x, re.I):
                return DEFAULT_QUERY["en"] if _EN_GENERIC.match(x or "music") else None
            return clean_query(fmt.format(**g))
    if more:
        x = clean_query(s)
        return clean_query(f"{x} songs") if x else None
    return None


def _detect_en(text: str) -> Intent | None:
    s = text.strip().strip(_EDGE_PUNCT).replace("’", "'")
    s = re.sub(r"\s+", " ", s)
    s = _strip_en_openers(s)
    s = s.rstrip(_EDGE_PUNCT)
    s = _EN_TRAIL.sub("", s).rstrip(_EDGE_PUNCT)
    for rx, kind in _EN_COMMANDS:
        m = rx.match(s)
        if not m:
            continue
        q = m.group("q").strip(_EDGE_PUNCT)
        q = _EN_TRAIL.sub("", q).strip(_EDGE_PUNCT)
        if kind == "play" and _EN_PLAY_BLOCK.match(q):
            return NONE
        if kind == "hear" and _EN_HEAR_BLOCK.match(q):
            return NONE
        if kind == "put" and _EN_PUT_BLOCK.match(q):
            return NONE
        if _EN_GENERIC.match(q):
            # "play some music" / "play songs" -> a list; "play a song" / "play something" -> one song
            mode = "list" if _EN_GENERIC_LIST.search(q) else "single"
            return Intent("music", DEFAULT_QUERY["en"], mode)
        if _has_cjk(q):
            zq = clean_query(_zh_query(q))
            lq = _zh_list_query(q)
            if lq:
                return Intent("music", lq, "list")
            zq = clean_query(_zh_artist_title(zq))
            return Intent("music", zq) if zq else NONE
        lq = _en_list_query(q)
        if lq:
            return Intent("music", lq, "list")
        q2 = _EN_FILLER.sub("", q, count=1).strip(_EDGE_PUNCT)
        q2 = clean_query(q2 or q)
        if not q2 or _EN_GENERIC.match(q2):
            return Intent("music", DEFAULT_QUERY["en"]) if q2 else NONE
        return Intent("music", q2) if q2 else NONE
    return None


# ---- Spanish and Hindi (intent phrases only: "pon …", "reproduce …", "X चलाओ") ----

_ES_EDGE = _EDGE_PUNCT + "¿¡।"
_ES_OPENER = re.compile(
    r"^(?:(?:oye|hola|por favor|porfa|porfis|venga|vale)[\s,]+)*"
    r"(?:(?:me\s+)?(?:puedes|podrías|podrias|podéis|podeis|quieres)\s+)?", re.I)
_ES_TRAIL = re.compile(r"[\s,]+(?:por favor|porfa|porfis|ahora|ya)$", re.I)
_ES_COMMANDS = [
    re.compile(r"^(?:pon|ponme|pónme|poner|ponnos)\s+(?P<q>.+)$", re.I),
    re.compile(r"^(?:reproduce|reprodúceme|reproduceme|reproducir|reprodúcenos)\s+(?P<q>.+)$", re.I),
    re.compile(r"^(?:quiero|quisiera|me gustaría|me gustaria|déjame|dejame)\s+(?:escuchar|oír|oir)\s+(?P<q>.+)$",
               re.I),
]
# "pon la mesa", "ponme una alarma", "pon atención": not music.
_ES_BLOCK = re.compile(
    r"^(?:la\s+mesa|atenci[oó]n|cuidado|una?\s+(?:alarma|temporizador|recordatorio|cita|nota)|"
    r"(?:la|el|las|los)\s+(?:alarma|temporizador|recordatorio|luz|luces|tele|televisi[oó]n|agua|volumen|"
    r"subt[ií]tulos|mesa|pantalla|c[aá]mara)\b|m[aá]s\s+(?:alto|bajo|fuerte)|agua|sal|az[uú]car|"
    r"en\s|a\s|de\s+acuerdo|las?\s+pilas|el\s+abrigo|la\s+chaqueta|guapo|guapa|bien)", re.I)
_ES_GENERIC = re.compile(
    r"^(?:(?:un\s+poco\s+de|algo\s+de|alguna|algunas|una|unas|la|las)\s+)?"
    r"(?:m[uú]sica|canci[oó]n|canciones|algo)$", re.I)
_ES_LIST = re.compile(
    r"^(?:(?:unas|algunas|las)\s+)?(?:canciones|m[uú]sica|[eé]xitos|temas)\s+(?:de|del)\s+(?P<x>.+)$", re.I)
_ES_FILLER = re.compile(r"^(?:la\s+canci[oó]n|el\s+tema|la\s+canción\s+llamada|una\s+canci[oó]n\s+de)\s+", re.I)
_ES_EN_OBJECT = re.compile(r"^(?:the|this|that|these|those|it|an?|my|your|our|their)\b", re.I)


def _detect_es(text: str) -> Intent | None:
    s = re.sub(r"\s+", " ", text.strip().strip(_ES_EDGE))
    s = _ES_OPENER.sub("", s, count=1).strip(_ES_EDGE)
    s = _ES_TRAIL.sub("", s).strip(_ES_EDGE)
    for rx in _ES_COMMANDS:
        m = rx.match(s)
        if not m:
            continue
        q = _ES_TRAIL.sub("", m.group("q").strip(_ES_EDGE)).strip(_ES_EDGE)
        if s.lower().startswith("reproduc") and _ES_EN_OBJECT.match(q):
            return None  # English "reproduce the results": leave it to the English rules
        if not q or _ES_BLOCK.match(q):
            return NONE
        if _ES_GENERIC.match(q):
            plural = re.search(r"m[uú]sica|canciones", q, re.I)
            return Intent("music", DEFAULT_QUERY["es"], "list" if plural else "single")
        lm = _ES_LIST.match(q)
        if lm:
            return Intent("music", clean_query(f"{lm.group('x')} canciones"), "list")
        q2 = clean_query(_ES_FILLER.sub("", q, count=1).strip(_ES_EDGE) or q)
        return Intent("music", q2) if q2 else NONE
    return None


_DEVA = re.compile(r"[ऀ-ॿ]")
_HI_EDGE = _EDGE_PUNCT + "।॥"
_HI_POLITE = re.compile(r"^(?:(?:प्लीज़?|कृपया|ज़रा|जरा|ज़रा सा|अरे|सुनो|हे)[\s,]+)+")
_HI_VERB = re.compile(
    r"^(?P<q>.+?)\s+(?:(?P<v>चलाओ|चलाइए|चलाना|चला\s+दो|चला\s+दीजिए|चला\s+दे|बजाओ|बजाइए|बजा\s+दो|बजा\s+दीजिए|"
    r"बजा\s+दे|सुनाओ|सुनाइए|सुना\s+दो|सुना\s+दीजिए|लगाओ|लगा\s+दो|प्ले\s+करो|प्ले\s+कीजिए|प्ले\s+कर\s+दो))"
    r"(?:\s+(?:ना|न|प्लीज़?|ज़रा|जरा))?$")
_HI_WANT = re.compile(r"^(?:मुझे\s+)?(?P<q>.+?)\s+(?:सुनना|सुनने)\s+(?:है|हैं|का\s+मन\s+है)$")
_HI_MUSIC_WORD = re.compile(r"(?:गाना|गाने|गीत|संगीत|म्यूज़िक|म्यूजिक|भजन|song|music)", re.I)
# "पंखा चलाओ" (fan), "गाड़ी चलाओ" (drive), "ताली बजाओ" (clap), "कहानी सुनाओ" (story): not music.
_HI_BLOCK = re.compile(
    r"(?:पंखा|पंखे|गाड़ी|गाडी|कार|बाइक|साइकिल|लाइट|बत्ती|टीवी|एसी|मशीन|कंप्यूटर|फ़ोन|फोन|अलार्म|टाइमर|"
    r"घंटी|ताली|सीटी|हॉर्न|कहानी|चुटकुला|चुटकुले|जोक|ख़बर|खबर|ख़बरें|खबरें|समाचार|मौसम|कविता|बात|दिमाग|"
    r"रिमाइंडर)")
_HI_GENERIC = re.compile(r"^(?:कोई|कुछ|एक|अच्छा|अच्छे|अच्छी|बढ़िया)?\s*(?:गाना|गाने|गीत|संगीत|म्यूज़िक|म्यूजिक)$")
_HI_LIST = re.compile(r"^(?P<x>.+?)\s+(?:के|की)\s+(?:गाने|गीत|सबसे अच्छे गाने|हिट\s+गाने)$")
_HI_SINGLE = re.compile(r"^(?P<x>.+?)\s+(?:(?:का|वाला)\s+)?(?:गाना|गीत)$|^(?:गाना|गीत)\s+(?P<y>.+)$")


def _detect_hi(text: str) -> Intent | None:
    s = re.sub(r"\s+", " ", text.strip().strip(_HI_EDGE))
    s = _HI_POLITE.sub("", s).strip(_HI_EDGE)
    m = _HI_VERB.match(s) or _HI_WANT.match(s)
    if not m:
        return None
    q = _HI_POLITE.sub("", m.group("q")).strip(_HI_EDGE)
    q = re.sub(r"^(?:मुझे|हमें|मेरे लिए)\s+", "", q).strip(_HI_EDGE)
    if not q or _HI_BLOCK.search(q):
        return NONE
    verb = m.groupdict().get("v") or ""
    if verb.startswith("लगा") and not _HI_MUSIC_WORD.search(q):
        return NONE  # "लगाओ" is music only with a music word ("गाना लगाओ"); "खाना लगाओ" is not
    if _HI_GENERIC.match(q):
        return Intent("music", DEFAULT_QUERY["hi"], "list" if re.search(r"गाने|संगीत|म्यूज़िक|म्यूजिक", q)
                      else "single")
    lm = _HI_LIST.match(q)
    if lm:
        return Intent("music", clean_query(f"{lm.group('x')} songs"), "list")
    sm = _HI_SINGLE.match(q)
    if sm:
        q = sm.group("x") or sm.group("y")
    q = clean_query(q)
    return Intent("music", q) if q else NONE


# ---- Chinese (Traditional and Simplified) ----

_ZH_OPENER = re.compile(
    r"^(?:嗨|嘿|喂|欸|誒|诶|哈囉|哈啰|好的(?=[\s,，])|好(?=[\s,，])|那|那你|你好|拜託|拜托|麻煩你|麻烦你|麻煩|麻烦|請你|请你|請|请|"
    r"你可以|你能|可以|能不能|能否|可不可以|你可不可以|你能不能|幫忙|帮忙|現在|现在|先|再)"
    r"[\s,，、]*"
)
_ZH_HELP = re.compile(r"^(?:幫我|帮我|給我|给我|替我|為我|为我|跟我)\s*")
_ZH_TRAIL = re.compile(
    r"(?:的歌曲|的歌|這首歌|这首歌|那首歌|這首|这首|那首|的音樂|的音乐|給我聽|给我听|來聽聽|来听听|來聽|来听|"
    r"聽聽|听听|聽一下|听一下|一下|好嗎|好吗|好不好|可以嗎|可以吗|行嗎|行吗|謝謝|谢谢|"
    r"嗎|吗|吧|啦|喔|哦|呢|嘛|啊|呀|唷|囉|啰|了)+$"
)
_ZH_LEAD = re.compile(r"^(?:一首|首|幾首|几首|一些|一點|一点|點|点|些|一下|個|个|一個|一个)+")
_ZH_GENERIC = re.compile(
    r"^(?:好聽的|好听的|好的|輕鬆的|轻松的)?(?:音樂|音乐|歌|歌曲|首歌|點歌|点歌|東西|东西|什麼|什么)?$"
)
# 播X: X must not start with these (播報 news, 播種 sowing, 播客 podcast ...)
_ZH_BO_BLOCK = re.compile(r"^(?:下一|上一|下首|上首|下個|下个|報|报|種|种|音|客|出|映|送|一次|一遍|再|新聞|新闻|天氣|天气|一下新聞|一下新闻)")
# 播放X: X must not be about playback settings
_ZH_BOFANG_BLOCK = re.compile(
    r"^(?:下一|上一|下首|上首|下個|下个|速度|速|器|鍵|键|按鈕|按钮|次數|次数|時間|时间|量|清單|清单|列表|設定|设定|模式|功能|"
    r"新聞|新闻|天氣|天气|太|很|不|有|的|中|完|了|一次|一遍|再)"
)
# 放X: X must not start with these (放在, 放心, 放假, 放學 ...)
_ZH_FANG_BLOCK = re.compile(
    r"^(?:在|到|進|进|回|好|下|大|小|心|假|學|学|棄|弃|鬆|松|輕鬆|轻松|開|开|手|這|这|那|著|着|了|慢|錯|错|"
    r"哪|上|入|水|火|電|电|屁|空|生|過|过|映|置|射|行|寬|宽|縱|纵|肆|榜|暑|寒|牛|風|风|煙|烟|鞭|再|一次|一遍|遍|"
    r"一下$|一邊|一边|旁邊|旁边|裡|里|起|出|掉|久|走|乾|干|涼|凉|冷|熱|热|那裡|那里|桌|書|书|東西|东西|"
    r"你|我|他|她|它|進去|进去)"
)
_ZH_FANG_CONTAINS_BLOCK = re.compile(r"(?:在|到|進|进|裡面|里面|上面|下面|旁邊|旁边|桌上)")
_ZH_LISTEN_BLOCK = re.compile(
    r"^(?:你|妳|您|他|她|它|他們|他们|大家|別人|别人|故事|笑話|笑话|新聞|新闻|天氣|天气|意見|意见|看法|"
    r"建議|建议|解釋|解释|說明|说明|說|说|講|讲|答案|想法|一下你|不懂|不到|不清楚|見|见|到|過|过|什麼|什么|"
    r"真話|真话|實話|实话|課|课|英文|中文|心聲|心声|分析|起來|起来|得|懂|錯|错|話|话|著|着|力|眾|众|一次|一遍)"
)
_ZH_COMMANDS = [
    # (regex, kind); order matters
    (re.compile(r"^唱(?P<q>.+?)給我聽$|^唱(?P<q2>.+?)给我听$"), "sing"),
    (re.compile(r"^(?:來|来|放|播|播放)(?P<c>一首|首|幾首|几首|一些|一點|一点|點|点|些)(?P<q>.*)$"), "count"),
    (re.compile(r"^播放(?P<q>.*)$"), "bofang"),
    (re.compile(r"^(?:我想要|我想|我要|想要|想|要|我也想|再來|再来|來|来)?(?:聽|听)(?P<q>.*)$"), "listen"),
    (re.compile(r"^播(?P<q>.+)$"), "bo"),
    (re.compile(r"^放(?P<q>.+)$"), "fang"),
]
_ZH_QUESTION = re.compile(r"(?:什麼歌|什么歌|哪首歌|哪一首|誰唱|谁唱|這是|这是|是什麼|是什么|叫什麼|叫什么|嗎$|吗$|\?$|？$)")
_ZH_MAYBE = re.compile(r"(?:歌|音樂|音乐|聽歌|听歌|曲子|旋律)")


def _strip_zh_openers(s: str) -> tuple[str, bool]:
    helped = False
    prev = None
    while prev != s:
        prev = s
        s = _ZH_OPENER.sub("", s, count=1)
        m = _ZH_HELP.match(s)
        if m:
            helped = True
            s = s[m.end():]
    return s, helped


def _zh_query(q: str) -> str:
    q = q.strip(_EDGE_PUNCT)
    prev = None
    while prev != q:
        prev = q
        q = _ZH_LEAD.sub("", q).strip(_EDGE_PUNCT)
        q = _ZH_TRAIL.sub("", q).strip(_EDGE_PUNCT)
    return q


def _zh_artist_title(q: str) -> str:
    parts = q.split("的")
    if len(parts) == 2 and len(parts[0]) >= 2 and parts[1]:
        return f"{parts[0]} {parts[1]}"
    return q


# List endings: 周杰倫的歌 / 的歌曲 / 的音樂 / 的歌單 / 的精選 (and 周杰倫歌曲 / 周杰倫歌單 without 的).
_ZH_LIST_END = re.compile(
    r"^(?P<x>.+?)\s*(?:的(?P<w1>歌曲|歌單|歌单|歌|音樂|音乐|精選集|精选集|精選|精选|金曲|經典歌曲|经典歌曲|熱門歌曲|热门歌曲|"
    r"成名曲)|(?P<w2>歌曲|歌單|歌单|精選集|精选集|精選|精选|金曲|熱門歌曲|热门歌曲|成名曲))"
    r"(?:給我聽|给我听|來聽聽|来听听|來聽|来听|聽聽|听听|聽一下|听一下|一下|好嗎|好吗|好不好|可以嗎|可以吗|行嗎|行吗|"
    r"謝謝|谢谢|嗎|吗|吧|啦|喔|哦|呢|嘛|啊|呀)*$"
)
# Counters that ask for several songs (來幾首X, 放一些X的歌, 來點X); 一首/首 always mean one song.
_ZH_LIST_COUNTERS = {"幾首", "几首", "一些", "些", "一點", "一点", "點", "点"}
_ZH_SINGLE_COUNTERS = {"一首", "首"}
_ZH_VAGUE = {"", "好聽", "好听", "好", "好的", "輕鬆", "轻松", "一些", "些"}


def _zh_list_topic(x: str) -> str:
    x = _zh_query(x)
    return "" if x in _ZH_VAGUE or _ZH_GENERIC.match(x) else clean_query(x)


def _zh_list_query(raw: str) -> str | None:
    """The list-search query for "X的歌" style requests ("周杰倫 歌曲", "周杰倫 歌單"), else None."""
    m = _ZH_LIST_END.match(raw.strip(_EDGE_PUNCT))
    if not m:
        return None
    w = m.group("w1") or m.group("w2")
    if not m.group("w1") and len(m.group("x")) < 2:
        return None
    x = _zh_list_topic(m.group("x"))
    if not x:
        return DEFAULT_QUERY["zh"]
    word = "歌曲" if w in ("歌", "歌曲", "音樂", "音乐") else w
    return clean_query(f"{x} {word}")


def _detect_zh(text: str) -> Intent | None:
    s = _QUOTES.sub("", text)
    s = re.sub(r"\s+", " ", s).strip(_EDGE_PUNCT)
    s = _CJK_SPACE.sub("", s)
    s, helped = _strip_zh_openers(s)
    s = s.strip(_EDGE_PUNCT)
    for rx, kind in _ZH_COMMANDS:
        m = rx.match(s)
        if not m:
            continue
        raw = (m.groupdict().get("q") or m.groupdict().get("q2") or "").strip(_EDGE_PUNCT)
        if kind == "listen":
            if raw.startswith(("聽", "听")):
                raw = raw[1:]
            if _ZH_LISTEN_BLOCK.match(raw):
                return NONE
        elif kind == "bo" and _ZH_BO_BLOCK.match(raw):
            return NONE
        elif kind == "bofang" and _ZH_BOFANG_BLOCK.match(raw):
            return NONE
        elif kind == "fang":
            if _ZH_FANG_BLOCK.match(raw) or _ZH_FANG_CONTAINS_BLOCK.search(raw):
                return NONE
            # Bare 放X without "幫我/給我" needs a music cue or a name-like X (no verbs we know of).
            if not helped and not re.search(r"(?:歌|音樂|音乐|曲)", raw) and len(raw) > 12:
                return NONE
        counter = m.groupdict().get("c") or ""
        q = _zh_query(raw)
        if _ZH_GENERIC.match(q):
            if kind == "listen" and not re.search(r"(?:歌|音樂|音乐)", raw):
                return NONE  # 我想聽 alone / 我想聽什麼
            # 放點音樂 / 播放音樂 / 我想聽歌 -> a list; 放首歌 / 來一首歌 -> one song
            mode = "single" if counter in _ZH_SINGLE_COUNTERS else "list"
            return Intent("music", DEFAULT_QUERY["zh"], mode)
        if counter not in _ZH_SINGLE_COUNTERS:
            lq = _zh_list_query(raw)
            if lq:
                return Intent("music", lq, "list")
            if counter in _ZH_LIST_COUNTERS and "的" not in q:
                x = _zh_list_topic(q)
                return Intent("music", f"{x} 歌曲" if x else DEFAULT_QUERY["zh"], "list")
        q = clean_query(_zh_artist_title(q))
        return Intent("music", q) if q else NONE
    return None


# ---- Player control ("next song", 「下一首」, "pause the music" ...): whole short commands only ----

_EN_CONTROL = [
    ("next", r"(?:(?:play|go to|skip to|give me)\s+)?(?:the\s+)?next\s+(?:song|track|one|video)"
             r"|skip(?:\s+(?:it|this|that|ahead|songs?|tracks?|(?:this|the|that|current)\s+(?:song|track|one|video)))?"
             r"|change\s+(?:the\s+)?(?:song|track)|(?:play\s+)?(?:a\s+)?different\s+song|another\s+song\s+please"),
    ("previous", r"(?:(?:play|go to|go back to|back to|skip back to)\s+)?(?:the\s+)?(?:previous|last)\s+"
                 r"(?:song|track|one|video)(?:\s+again)?|previous|go\s+back\s+(?:a|one)\s+(?:song|track)"),
    ("stop", r"stop(?:\s+(?:the|this|that))?\s+(?:music|song|track|video|playback|player)"
             r"|stop\s+playing(?:\s+(?:the\s+)?(?:music|songs?|this(?:\s+song)?|that(?:\s+song)?))?"
             r"|turn\s+off\s+(?:the\s+)?music|turn\s+(?:the\s+)?music\s+off|music\s+off|no\s+more\s+music"),
    ("pause", r"pause(?:\s+(?:it|playback|(?:the|this|that)?\s*(?:music|song|track|video)))?"),
    ("resume", r"(?:resume|unpause|un-pause)(?:\s+(?:it|playback|playing|(?:the|this|that)?\s*(?:music|song|track|video)))?"
               r"|continue\s+(?:playing(?:\s+(?:the\s+)?(?:music|song))?|the\s+(?:music|song))|keep\s+playing"
               r"|play\s+(?:the\s+)?music\s+again"),
]
_EN_CONTROL = [(a, re.compile(f"^(?:{rx})$", re.I)) for a, rx in _EN_CONTROL]

_ZH_CONTROL = [
    ("next", r"(?:播放|播|放|換|换|切|跳到|跳去|來|来)?(?:下一首|下首|下一曲)(?:歌|歌曲)?|(?:換|换)(?:一首|首)(?:歌|歌曲)?"
             r"|(?:換|换)歌|切歌|跳過(?:這首|這一首|這首歌|這一首歌)?|跳过(?:这首|这一首|这首歌|这一首歌)?|(?:不要|不想)(?:聽|听)這首(?:了)?"),
    ("previous", r"(?:播放|播|放|回到|回去|回|返回|跳到|跳回|來|来)?(?:上一首|上首|上一曲)(?:歌|歌曲)?"),
    ("stop", r"停止(?:播放)?(?:音樂|音乐|歌曲|歌)|停止播放|(?:關掉|关掉|關閉|关闭|關|关)(?:音樂|音乐|歌曲|歌)"
             r"|把(?:音樂|音乐|歌)(?:關掉|关掉|關了|关了|關閉|关闭|停了|停掉|停下來|停下来)|(?:音樂|音乐)停(?:下來|下来|掉|止)?"
             r"|(?:不要|不想|別|别|不用|不必)(?:再)?(?:聽|听|放|播)了"),
    ("pause", r"(?:暫停|暂停)(?:播放|音樂|音乐|歌曲|歌|一下)?|(?:音樂|音乐)(?:暫停|暂停)"),
    ("resume", r"(?:繼續|继续)(?:播放|放|播|聽|听)(?:音樂|音乐|歌|歌曲)?|(?:繼續|继续)(?:音樂|音乐)|(?:恢復|恢复)(?:播放|音樂|音乐)"
               r"|取消(?:暫停|暂停)"),
]
_ZH_CONTROL = [(a, re.compile(f"^(?:{rx})$")) for a, rx in _ZH_CONTROL]
_ZH_CONTROL_TRAIL = re.compile(r"(?:一下|好嗎|好吗|好不好|可以嗎|可以吗|謝謝|谢谢|吧|啦|喔|哦|呀|啊|嘛)+$")


def detect_control(text: str) -> Intent | None:
    """A player command ("next song", 「暫停」 ...) as Intent("control", action=...), else None."""
    if _has_cjk(text):
        s = _QUOTES.sub("", text)
        s = re.sub(r"\s+", "", s).strip(_EDGE_PUNCT)
        s, _ = _strip_zh_openers(s)
        s = s.strip(_EDGE_PUNCT)
        s = _ZH_CONTROL_TRAIL.sub("", s).strip(_EDGE_PUNCT) or s
        table = _ZH_CONTROL
    else:
        s = re.sub(r"\s+", " ", text.strip().strip(_EDGE_PUNCT).replace("’", "'"))
        s = _strip_en_openers(s).rstrip(_EDGE_PUNCT)
        s = _EN_TRAIL.sub("", s).rstrip(_EDGE_PUNCT)
        table = _EN_CONTROL
    if not s or len(s) > 40:
        return None
    for action, rx in table:
        if rx.match(s):
            return Intent("control", "", "single", action)
    return None


def detect_music_intent(text: str) -> Intent:
    """Rules-only music intent: "music" (query + mode "single"/"list"), "control" (action), "maybe" (ask the LLM)
    or "none"."""
    if not text or not isinstance(text, str):
        return NONE
    text = _CTRL.sub(" ", text).strip()
    if not text or len(text) > 300:
        return NONE
    try:
        c = detect_control(text)
        if c is not None:
            return c
        if _DEVA.search(text):
            r = _detect_hi(text)
            return r if r is not None else NONE
        if _has_cjk(text):
            r = _detect_zh(text)
            if r is None:
                r = _detect_en(text)  # e.g. "play 周杰倫"
        else:
            r = _detect_es(text)
            if r is None:
                r = _detect_en(text)
        if r is not None:
            return r
        return _maybe(text)
    except Exception:  # never break a turn because of the rules
        return NONE


def _maybe(text: str) -> Intent:
    t = text.strip()
    if _has_cjk(t):
        if _ZH_QUESTION.search(t) and not t.startswith(("有沒有", "有没有")):
            return NONE
        return Intent("maybe", "") if _ZH_MAYBE.search(t) else NONE
    s = _strip_en_openers(t.strip(_EDGE_PUNCT).replace("’", "'"))
    if _EN_QUESTION.match(s) or _EN_NOT_MAYBE.search(s):
        return NONE
    return Intent("maybe", "") if _EN_MAYBE.search(s) else NONE


# ---- LLM fallback for "maybe" ----

CLASSIFY_SYSTEM = (
    "You decide if the user wants music played. Reply with JSON only, exactly: "
    '{"music": true|false, "query": "...", "list": true|false}. '
    "music is true only if the user asks to play or listen to a song, artist or kind of music. "
    "query is a short YouTube search (artist and/or song title, or a genre), in the user's language; "
    "empty when music is false. list is true when they want several songs (an artist's songs, a genre, a playlist), "
    'false for one specific song. Example: {"music": true, "query": "Jay Chou songs", "list": true}'
)

CompleteFn = Callable[[str, str, int], Awaitable[str]]


async def classify_music(text: str, complete: CompleteFn) -> Intent:
    """Ask the LLM about an ambiguous utterance. Returns Intent "music" or "none"; never raises."""
    try:
        out = await complete(CLASSIFY_SYSTEM, (text or "")[:300], 40)
        m = re.search(r"\{.*?\}", out or "", re.S)
        if not m:
            return NONE
        data = json.loads(m.group(0))
        if not isinstance(data, dict) or data.get("music") is not True:
            return NONE
        q = data.get("query")
        q = clean_query(q) if isinstance(q, str) else ""
        mode = "list" if data.get("list") is True or data.get("mode") == "list" else "single"
        if not q:
            q = DEFAULT_QUERY["zh" if _has_cjk(text or "") else "en"]
        return Intent("music", q, mode)
    except Exception:
        return NONE


# ---------------------------------------------------------------------------------------------------------------
# Search results and providers
# ---------------------------------------------------------------------------------------------------------------

VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
TITLE_MAX = 200
CHANNEL_MAX = 100


def _clean_text(s: Any, cap: int) -> str:
    if not isinstance(s, str):
        return ""
    s = _CTRL.sub(" ", html.unescape(s))
    s = re.sub(r"\s+", " ", s).strip()
    return s[:cap].rstrip()


@dataclass(frozen=True)
class MusicResult:
    id: str
    title: str
    channel: str
    duration_s: int | None
    thumb: str
    url: str

    @classmethod
    def make(cls, vid: Any, title: Any, channel: Any, duration_s: int | None = None) -> "MusicResult | None":
        """Build a result only from a valid video id; URLs are derived from the id, never taken from input."""
        if not isinstance(vid, str) or not VIDEO_ID_RE.match(vid):
            return None
        if duration_s is not None and (not isinstance(duration_s, int) or duration_s <= 0):
            duration_s = None
        return cls(vid, _clean_text(title, TITLE_MAX), _clean_text(channel, CHANNEL_MAX), duration_s,
                   f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg", f"https://www.youtube.com/watch?v={vid}")

    def to_dict(self) -> dict:
        return asdict(self)


class ProviderError(Exception):
    """Search failed (HTTP error, timeout, bad JSON). The message never holds a URL, body or key."""


class QuotaError(ProviderError):
    """The API quota or rate limit is exhausted."""


_DURATION_RE = re.compile(r"^P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?)?$")


def parse_iso_duration(s: Any) -> int | None:
    """ISO-8601 duration -> seconds; None for zero (live streams: P0D), missing or malformed values."""
    if not isinstance(s, str):
        return None
    m = _DURATION_RE.match(s.strip())
    if not m or s.strip() in ("P", "PT"):
        return None
    w, d, h, mi, sec = m.groups()
    total = (int(w or 0) * 7 + int(d or 0)) * 86400 + int(h or 0) * 3600 + int(mi or 0) * 60 + int(float(sec or 0))
    return total or None


QUOTA_REASONS = {"quotaExceeded", "dailyLimitExceeded", "rateLimitExceeded", "userRateLimitExceeded"}
SEARCH_URL = "https://www.googleapis.com/youtube/v3/search"
VIDEOS_URL = "https://www.googleapis.com/youtube/v3/videos"


class YouTubeProvider:
    """YouTube Data API v3 search (embeddable, syndicated, safe-search strict videos)."""

    def __init__(self, api_key: str, http_client: httpx.AsyncClient | None = None, region: str = "TW",
                 timeout: float = 6, max_results: int = 3):
        self._key = api_key
        self._client = http_client
        self.region = region
        self.timeout = timeout
        self.max_results = max_results

    def __repr__(self) -> str:  # never show the key
        return f"YouTubeProvider(region={self.region!r})"

    async def _get(self, client: httpx.AsyncClient, url: str, params: dict) -> dict:
        import httpx
        try:
            r = await client.get(url, params=params, headers={"X-Goog-Api-Key": self._key},
                                 timeout=self.timeout)
        except httpx.TimeoutException:
            raise ProviderError("YouTube API timeout") from None
        except httpx.HTTPError as e:
            raise ProviderError(f"YouTube API request failed ({type(e).__name__})") from None
        if r.status_code != 200:
            if r.status_code in (403, 429) and self._quota_reason(r):
                raise QuotaError(f"YouTube API quota exceeded (HTTP {r.status_code})")
            raise ProviderError(f"YouTube API HTTP {r.status_code}")
        try:
            data = r.json()
        except Exception:
            raise ProviderError("YouTube API returned invalid JSON") from None
        if not isinstance(data, dict):
            raise ProviderError("YouTube API returned unexpected JSON")
        return data

    @staticmethod
    def _quota_reason(r: httpx.Response) -> bool:
        try:
            err = r.json().get("error", {})
            reasons = {e.get("reason") for e in err.get("errors", []) if isinstance(e, dict)}
            for d in err.get("details", []) or []:
                if isinstance(d, dict) and d.get("reason"):
                    reasons.add(d["reason"])
            return bool(reasons & QUOTA_REASONS) or (r.status_code == 429)
        except Exception:
            return r.status_code == 429

    async def search(self, query: str, lang: str, max_results: int | None = None) -> list[MusicResult]:
        """Up to max_results (default self.max_results, capped at 10) playable videos; one search.list call
        (maxResults max(5, max_results), at most 10) plus one videos.list call (two searches when the music
        category gives nothing)."""
        n = max(1, min(10, int(max_results if max_results is not None else self.max_results)))
        if self._client is not None:
            return await self._search(self._client, query, lang, n)
        import httpx
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            return await self._search(client, query, lang, n)

    async def _search(self, client: httpx.AsyncClient, query: str, lang: str, n: int) -> list[MusicResult]:
        params = {
            "part": "snippet", "type": "video", "videoEmbeddable": "true", "videoSyndicated": "true",
            "safeSearch": "strict", "regionCode": self.region,
            "relevanceLanguage": "zh-Hant" if lang == "zh" else "en",
            "videoCategoryId": "10", "maxResults": str(min(10, max(5, n))), "q": query,
        }
        data = await self._get(client, SEARCH_URL, params)
        items = data.get("items") or []
        if not items:
            params.pop("videoCategoryId")
            data = await self._get(client, SEARCH_URL, params)
            items = data.get("items") or []
        found: list[tuple[str, str, str]] = []
        for it in items if isinstance(items, list) else []:
            if not isinstance(it, dict):
                continue
            vid = (it.get("id") or {}).get("videoId") if isinstance(it.get("id"), dict) else None
            sn = it.get("snippet") if isinstance(it.get("snippet"), dict) else {}
            if isinstance(vid, str) and VIDEO_ID_RE.match(vid) and vid not in {f[0] for f in found}:
                found.append((vid, sn.get("title"), sn.get("channelTitle")))
        if not found:
            return []
        vdata = await self._get(client, VIDEOS_URL,
                                {"part": "contentDetails,status", "id": ",".join(f[0] for f in found)})
        details: dict[str, dict] = {}
        for v in vdata.get("items") or []:
            if isinstance(v, dict) and isinstance(v.get("id"), str):
                details[v["id"]] = v
        out: list[MusicResult] = []
        for vid, title, channel in found:
            v = details.get(vid)
            if v is None:
                continue  # removed or private since the search index was built
            st = v.get("status") if isinstance(v.get("status"), dict) else {}
            if st.get("embeddable") is False:
                continue
            cd = v.get("contentDetails") if isinstance(v.get("contentDetails"), dict) else {}
            rr = cd.get("regionRestriction") if isinstance(cd.get("regionRestriction"), dict) else {}
            if self.region in (rr.get("blocked") or []) or (rr.get("allowed") is not None
                                                             and self.region not in rr["allowed"]):
                continue
            r = MusicResult.make(vid, title, channel, parse_iso_duration(cd.get("duration")))
            if r is not None:
                out.append(r)
            if len(out) >= n:
                break
        return out


FAKE_IDS = ("yKNxeF4KMsY",) + tuple(f"Fake{n:07d}" for n in range(2, 11))  # 11-char ids


class FakeProvider:
    """Deterministic provider for tests and the scratch UI server. Records calls as (query, lang) and the
    requested max_results in .limits."""

    def __init__(self, results: list[MusicResult] | None = None, fail: str | None = None):
        self.results = results
        self.fail = fail  # None | "quota" | "error"
        self.calls: list[tuple[str, str]] = []
        self.limits: list[int] = []

    async def search(self, query: str, lang: str, max_results: int = 3) -> list[MusicResult]:
        self.calls.append((query, lang))
        self.limits.append(max_results)
        if self.fail == "quota":
            raise QuotaError("simulated quota error")
        if self.fail == "error":
            raise ProviderError("simulated provider error")
        n = max(0, min(int(max_results), len(FAKE_IDS)))
        if self.results is not None:
            return list(self.results)[:n]
        out = [MusicResult.make(FAKE_IDS[0], query, "Fake Channel", 269)]
        for i in range(2, n + 1):
            out.append(MusicResult.make(FAKE_IDS[i - 1], f"{query} #{i}",
                                        "Fake Channel" if i % 2 == 0 else "Another Channel", 180 + 7 * i))
        return [r for r in out[:n] if r is not None]


# ---------------------------------------------------------------------------------------------------------------
# Service: cache, rate limit, backoff
# ---------------------------------------------------------------------------------------------------------------

STATUSES = ("ok", "no_key", "error", "quota", "rate_limited", "empty")


def youtube_search_url(query: str) -> str:
    return "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(query or "")


def _norm_lang(lang: Any) -> str:
    return "zh" if isinstance(lang, str) and lang.lower().startswith(("zh", "nan")) else "en"


@dataclass
class SearchOutcome:
    status: str
    query: str
    lang: str
    results: list[MusicResult] = field(default_factory=list)
    cached: bool = False
    mode: str = "single"  # "single" | "list"

    @property
    def search_url(self) -> str:
        return youtube_search_url(self.query)

    def to_event(self) -> dict:
        return {
            "type": "music", "status": self.status, "query": self.query, "lang": self.lang, "mode": self.mode,
            "search_url": self.search_url,
            "results": [r.to_dict() for r in self.results] if self.status == "ok" else [],
        }


MAX_RESULTS = {"single": 3, "list": 10}


class MusicService:
    def __init__(self, provider: Any | None, cfg=CONFIG, clock: Callable[[], float] = time.monotonic):
        self.provider = provider
        self.cfg = cfg
        self.clock = clock
        self._cache: OrderedDict[tuple[str, str, str], tuple[float, list[MusicResult]]] = OrderedDict()
        self._rate: dict[str, deque] = {}
        self._backoff_until = 0.0
        self._backoff_status = "error"
        self._lock = asyncio.Lock()

    @property
    def enabled(self) -> bool:
        return self.provider is not None

    @staticmethod
    def cache_key(query: str, lang: str, mode: str = "single") -> tuple[str, str, str]:
        return (re.sub(r"\s+", " ", query.lower()).strip(), lang, mode)

    def _log(self, status: str, cache: str, n: int, t0: float) -> None:
        log.info("music search: status=%s cache=%s results=%d ms=%d", status, cache, n,
                 int((time.perf_counter() - t0) * 1000))

    async def search(self, query: str, lang: str, user: str, mode: str = "single") -> SearchOutcome:
        """Up to MAX_RESULTS[mode] results (3 single, 10 list). A list search counts once against the rate limit."""
        t0 = time.perf_counter()
        q = clean_query(query if isinstance(query, str) else "")
        lang = _norm_lang(lang)
        mode = "list" if mode == "list" else "single"

        def out(status: str, res: list[MusicResult] | None = None, cached: bool = False) -> SearchOutcome:
            return SearchOutcome(status, q, lang, res or [], cached=cached, mode=mode)

        if self.provider is None:
            return out("no_key")
        if not q:
            return out("empty")
        key = self.cache_key(q, lang, mode)
        async with self._lock:
            now = self.clock()
            hit = self._cache.get(key)
            if hit is not None and hit[0] > now:
                self._cache.move_to_end(key)
                res = list(hit[1])
                status = "ok" if res else "empty"
                self._log(status, "hit", len(res), t0)
                return out(status, res, cached=True)
            if hit is not None:
                del self._cache[key]
            if now < self._backoff_until:
                self._log(self._backoff_status, "miss", 0, t0)
                return out(self._backoff_status)
            dq = self._rate.setdefault(str(user), deque())
            while dq and dq[0] <= now - 3600:
                dq.popleft()
            if len(dq) >= self.cfg.music_rate_per_hour:
                self._log("rate_limited", "miss", 0, t0)
                return out("rate_limited")
            dq.append(now)
        # The HTTP call runs outside the lock.
        n = MAX_RESULTS[mode]
        try:
            res = list(await self.provider.search(q, lang, max_results=n))[:n]
        except QuotaError:
            return self._fail("quota", out, t0)
        except ProviderError:
            return self._fail("error", out, t0)
        except Exception as e:  # unexpected: same handling, log the type only
            log.warning("music search: unexpected %s", type(e).__name__)
            return self._fail("error", out, t0)
        async with self._lock:
            self._cache[key] = (self.clock() + self.cfg.music_cache_s, res)
            self._cache.move_to_end(key)
            while len(self._cache) > max(1, self.cfg.music_cache_max):
                self._cache.popitem(last=False)
        status = "ok" if res else "empty"
        self._log(status, "miss", len(res), t0)
        return out(status, res)

    def _fail(self, status: str, out: Callable[[str], SearchOutcome], t0: float) -> SearchOutcome:
        self._backoff_until = self.clock() + self.cfg.music_quota_backoff_s
        self._backoff_status = status
        self._log(status, "miss", 0, t0)
        return out(status)


# ---------------------------------------------------------------------------------------------------------------
# Spoken reply
# ---------------------------------------------------------------------------------------------------------------

TITLE_SAY_MAX = 60


def short_title(title: str) -> str:
    t = title or ""
    for sep in (" (", " [", " |", " ｜", "（", "【", " - Official", " (Official"):
        i = t.find(sep)
        if i > 0:
            t = t[:i]
    t = t.strip()
    if len(t) > TITLE_SAY_MAX:
        t = t[:TITLE_SAY_MAX].rstrip() + "…"
    return t


def spoken_line(outcome: SearchOutcome, lang: str) -> str:
    zh = _norm_lang(lang) == "zh"
    q = outcome.query
    s = outcome.status
    if s == "ok" and outcome.results:
        t = short_title(outcome.results[0].title) or q
        n = len(outcome.results)
        if outcome.mode == "list" and n > 1:
            return f"為你播放 {n} 首歌，先播〈{t}〉。" if zh else f"Playing {n} songs, starting with {t}."
        return f"為你播放〈{t}〉。" if zh else f"Playing {t} on YouTube."
    if s == "rate_limited":
        return (f"搜尋次數太多了，請稍後再試，或點「在 YouTube 搜尋」找{q}。" if zh
                else f"Too many searches right now. Try again later, or tap Search on YouTube to find {q}.")
    if s in ("empty", "ok"):
        return f"在 YouTube 找不到{q}。" if zh else f"I couldn't find {q} on YouTube."
    return (f"現在無法搜尋 YouTube，請點「在 YouTube 搜尋」找{q}。" if zh
            else f"I can't search YouTube right now. Tap Search on YouTube to find {q}.")


CONTROL_LINES = {
    "none": ("Nothing is playing right now.", "目前沒有播放音樂。"),
    "next": ("Next song.", "下一首。"),
    "previous": ("Previous song.", "上一首。"),
    "stop": ("Stopping the music.", "停止播放音樂。"),
    "pause": ("Music paused.", "音樂已暫停。"),
    "resume": ("Resuming the music.", "繼續播放音樂。"),
}


def spoken_control(action: str, lang: str, active: bool) -> str:
    """The short spoken reply to a player command; "nothing is playing" when no song is active."""
    key = action if active and action in CONTROL_LINES else "none"
    en, zh = CONTROL_LINES[key]
    return zh if _norm_lang(lang) == "zh" else en


# ---------------------------------------------------------------------------------------------------------------
# API key and factory
# ---------------------------------------------------------------------------------------------------------------


def _parse_key_text(text: str) -> str | None:
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" in line:
            line = line.split("=", 1)[1].strip()
        line = line.strip("'\"").strip()
        return line or None
    return None


def load_api_key(cfg=CONFIG) -> str | None:
    """The YouTube API key from $VV_YOUTUBE_API_KEY, else from cfg.youtube_api_key_file. Never logged."""
    key = (os.environ.get("VV_YOUTUBE_API_KEY") or "").strip()
    if key:
        log.info("music search: enabled (key from env)")
        return key
    path = getattr(cfg, "youtube_api_key_file", None)
    key = None
    try:
        if path is not None and os.path.isfile(path):
            mode = os.stat(path).st_mode
            if mode & (stat.S_IRWXG | stat.S_IRWXO):
                log.warning("music search: the API key file is readable by group/others (chmod 600 it)")
            with open(path, encoding="utf-8") as f:
                key = _parse_key_text(f.read(4096))
    except Exception:
        key = None
    if key:
        log.info("music search: enabled (key from file)")
        return key
    log.info("music search: no API key (fallback: Search on YouTube links)")
    return None


def make_music_service(cfg=CONFIG, http_client: httpx.AsyncClient | None = None) -> MusicService:
    if not cfg.music_enabled:
        log.info("music search: disabled (VV_MUSIC=0)")
        return MusicService(None, cfg)
    key = load_api_key(cfg)
    provider = (YouTubeProvider(key, http_client, region=cfg.music_region, timeout=cfg.music_timeout_s)
                if key else None)
    return MusicService(provider, cfg)
