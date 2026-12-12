"""Rule-based command matching (English and Mandarin, Traditional Chinese as written in Taiwan).

parse(text) -> Command | None. Clear phrasings only: anything not matched goes to the normal chat turn.
Numbers are computed later by code (executors), never by the LLM.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .numbers import CalcError, normalize_numbers, safe_eval
from .units import find_conversion


@dataclass
class Command:
    kind: str
    args: dict = field(default_factory=dict)


NUM = r"(\d+(?:\.\d+)?)"

# --- durations ------------------------------------------------------------------------------------------------
_EN_UNITS = [(r"h(?:ours?|rs?)?", 3600), (r"m(?:inutes?|ins?)?", 60), (r"s(?:econds?|ecs?)?", 1)]


def parse_duration(t: str) -> int | None:
    """Seconds in "5 minutes", "1 hour and 30 minutes", "an hour and a half", "90 seconds", 「1個半小時」,
    「5分鐘」「半小時」「1小時20分」「30秒」. None if no duration."""
    total, found = 0.0, False
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*(?:個)?(半)?\s*(小時|鐘頭|分鐘|分|秒鐘|秒)(半)?", t):
        n = float(m.group(1))
        unit = {"小時": 3600, "鐘頭": 3600, "分鐘": 60, "分": 60, "秒鐘": 1, "秒": 1}[m.group(3)]
        if m.group(2) or m.group(4):
            n += 0.5
        total += n * unit
        found = True
    if re.search(r"(?<![\d個])半(?:個)?(?:小時|鐘頭)", t):
        total += 1800
        found = True
    tl = t.lower()
    for m in re.finditer(r"(?:(\d+(?:\.\d+)?)\s*(?:-\s*)?|\b(an?|one)\s+)(hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)\b"
                         r"(\s+and\s+a\s+half)?", tl):
        n = float(m.group(1)) if m.group(1) else 1.0
        if m.group(4):
            n += 0.5
        u = m.group(3)
        total += n * (3600 if u.startswith("h") else 60 if u.startswith("m") else 1)
        found = True
    if re.search(r"hours?\s+and\s+a\s+quarter", tl):
        total += 900
    if re.search(r"half\s+an?\s+hour", tl):
        total += 1800
        found = True
    return int(round(total)) if found and total > 0 else None


# --- helpers --------------------------------------------------------------------------------------------------
def _has(t: str, pat: str) -> bool:
    return re.search(pat, t) is not None


_TIMER_EN = r"\btimers?\b|\bcount ?down\b|\balarm\b"
_TIMER_ZH = r"計時|倒數|定時|鬧鐘|提醒我"


def _timer(t: str, tl: str) -> Command | None:
    stopwatch = _has(tl, r"stop ?watch|^start timing(?: me)?(?: now)?$") or _has(t, r"碼錶|馬錶|秒錶|碼表|馬表")
    timer = _has(tl, _TIMER_EN) or _has(t, _TIMER_ZH)
    if not timer and _has(tl, r"\b(?:remind|wake|ping|call) me (?:up )?in\b|\bcounting down\b") or _has(t, r"\d+(?:個)?(?:半)?(?:小時|分鐘|分|秒)後(?:叫|提醒|通知)"):
        timer = True
    if stopwatch:
        if _has(tl, r"\breset\b|\bclear\b|\b0 out\b") or _has(t, r"歸零|歸0|重置|重設|清除"):
            return Command("stopwatch_reset")
        if _has(tl, r"\bstop\b|\bpause\b|\bend\b|how (?:long|much time)|\bcheck\b") or _has(t, r"停|暫停|結束|多久|幾秒|按停"):
            return Command("stopwatch_stop")
        return Command("stopwatch_start")
    if _has(tl, r"\b\d+(?::\d\d)?\s*(?:am|pm|a\.m\.|p\.m\.|o'?clock)\b") or _has(t, r"(?:早上|上午|下午|晚上|凌晨)?\d+點(?!\d*分鐘)"):
        return None   # an alarm at a clock time: not supported (only countdown timers)
    if not timer and not _has(t, r"還剩|還有多久|剩下?多久|剩幾") and not _has(tl, r"time (?:is )?left|how (?:long|much time) (?:is )?left|remaining"):
        return None
    if _has(tl, r"\bcancel\b|get rid of|never ?mind|\bdelete\b|\bremove\b|\bstop\b|\bturn off\b|\bclear\b|\bkill\b|\bend\b") or _has(t, r"取消|關掉|關閉|刪除|停止|不要|停掉|結束"):
        return Command("timer_cancel") if timer else None
    if _has(tl, r"\bresume\b|\bkeep (?:counting|going)\b|\bcontinue\b|\bunpause\b|\brestart\b|\bstart .* again\b") or _has(t, r"繼續|恢復|重新開始"):
        return Command("timer_resume")
    if _has(tl, r"\bpause\b|\bhold\b") or _has(t, r"暫停|停一下"):
        return Command("timer_pause")
    secs = parse_duration(t)
    if secs:
        if _has(tl, r"\badd\b|\bmore\b|\bextend\b") or _has(t, r"多加|再加|加\d|延長"):
            return Command("timer_add", {"seconds": secs})
        return Command("timer_start", {"seconds": secs})
    if _has(tl, r"left|remaining|how (?:long|much)|status|check") or _has(t, r"剩|多久|還有|幾分|幾秒|看一下|查"):
        return Command("timer_left")
    if _has(t, r"^(?:幫我|請)?(?:開始)?計時(?:開始)?$") or _has(tl, r"^start (?:the )?timing(?: me)?(?: now)?$"):
        return Command("stopwatch_start")
    return None


# --- world clock ----------------------------------------------------------------------------------------------
from .catalogue import CITIES  # noqa: E402

_CITY_RE_EN = "|".join(sorted((re.escape(k) for k in CITIES if k.isascii()), key=len, reverse=True))
_CITY_RE_ZH = "|".join(sorted((re.escape(k) for k in CITIES if not k.isascii()), key=len, reverse=True))


def _world_clock(t: str, tl: str) -> Command | None:
    m = re.search(rf"\b({_CITY_RE_EN})\b", tl)
    if m and _has(tl, r"\btime\b|\bclock\b|o'?clock|what hour"):
        if not _has(tl, r"weather|forecast|\bflight\b|time zone difference"):
            return Command("world_clock", {"city": m.group(1)})
    m = re.search(rf"({_CITY_RE_ZH})", t)
    if m and _has(t, r"幾點|時間|幾時|時刻"):
        return Command("world_clock", {"city": m.group(1)})
    if _has(tl, r"^(?:what(?:'s| is) the )?time(?: is it)?(?: now)?\??$|^what time is it(?: now)?\??$") \
            or _has(t, r"^(?:現在)?(?:是)?幾點(?:了|鐘)?(?:呢|啊)?[？?]?$|^現在時間"):
        return Command("world_clock", {"city": ""})
    return None


# --- weather --------------------------------------------------------------------------------------------------
def _weather(t: str, tl: str) -> Command | None:
    if _has(tl, r"\bsounds?\b|\bplay\b") or _has(t, r"聲音|播放|放.*歌"):
        return None
    ask = _has(tl, r"\bwhen\b|what time|\btime\b|how (?:long|late|early)|\?") or _has(t, r"幾點|什麼時候|時間|多久|嗎|呢|看一下|查")
    sun = ask and (_has(tl, r"sun ?rise|sun ?set|sun (?:come up|go down|rise|set)|dawn|dusk") or _has(t, r"日出|日落|太陽.*(?:出來|下山|升起)|天亮|天黑"))
    uv = _has(tl, r"\buv\b|ultraviolet|sunscreen|sun ?burn") or _has(t, r"紫外線|防曬|曬傷|UV|很曬|曬不曬|太陽很大|太陽大不大")
    wx = _has(tl, r"weather|forecast|\brain|\bsnow|temperature|\bhot\b|\bcold\b|umbrella|\bsunny\b|degrees|\bwindy\b|humid|nice out|weekend.*\bnice\b") \
        or _has(t, r"天氣|下雨|會雨|氣溫|溫度|幾度|帶傘|雨傘|冷不冷|熱不熱|很冷|很熱|降雨|颱風|晴天|天氣預報")
    if sun:
        return Command("sun", {"day": "tomorrow" if _has(tl, r"tomorrow") or "明天" in t else "today"})
    if uv:
        return Command("uv", {"day": "tomorrow" if _has(tl, r"tomorrow") or "明天" in t else "today"})
    if not wx or find_conversion(t, tl):
        return None
    if _has(tl, r"\bplay\b|\bsong\b") or _has(t, r"播放|放.*歌"):
        return None
    if _has(tl, r"weekend|saturday|sunday") or _has(t, r"週末|周末|禮拜六|禮拜天|星期六|星期日|星期天|週六|週日"):
        return Command("weather_weekend")
    if _has(tl, r"tomorrow") or _has(t, r"明天|明日"):
        return Command("weather_tomorrow")
    if _has(tl, r"hourly|next (?:few |\d+ )?hours?|this (?:afternoon|evening)|tonight|later today|hour by hour") \
            or _has(t, r"每小時|接下來|等一下|等等|待會|下午|晚上|今晚|幾個小時|逐時"):
        return Command("weather_hourly")
    return Command("weather_today")


# --- briefing -------------------------------------------------------------------------------------------------
def _briefing(t: str, tl: str) -> Command | None:
    if _has(tl, r"what'?s my update|what is my update|my (?:daily )?(?:update|briefing|brief|summary)|daily (?:briefing|brief|update)"
                r"|morning (?:briefing|brief|update)|brief me|what'?s (?:on |happening )?(?:for )?today\??$|what do i have today"
                r"|catch me up|give me (?:my|the|a) (?:rundown|update)"):
        return Command("briefing")
    if _has(t, r"今天有什麼|今天有啥|今日簡報|每日簡報|早安簡報|今天的簡報|我的簡報|我的更新|今天的更新|今天.*行程|今天的摘要|今天的重點|今日重點|今天概況|今日概況|今天要做什麼|晨間簡報"):
        if not _has(t, r"新聞|好吃|好玩|電影|節目"):
            return Command("briefing")
    return None


# --- calculations ---------------------------------------------------------------------------------------------
_MONEY = r"(?:\$|NT\$|dollars?|bucks|元|塊錢?|塊|美元|台幣|新台幣)?"


def _calc(t: str, tl: str) -> Command | None:
    # tip
    if _has(tl, r"\btip\b|gratuity") or "小費" in t:
        pct = re.search(NUM + r"\s*(?:%|percent|per cent)", tl) or re.search(r"百分之\s*" + NUM, t) or re.search(NUM + r"\s*趴", t)
        nums = [float(x) for x in re.findall(NUM, tl)]
        if pct:
            p = float(pct.group(1))
            rest = [n for n in nums if n != p] or nums
            bill = max(rest) if rest else None
            if bill is not None:
                people = re.search(NUM + r"\s*(?:people|persons|ways|of us|個人|人)", tl)
                return Command("tip", {"bill": bill, "percent": p, "people": float(people.group(1)) if people else None})
        elif len(nums) == 1:
            return Command("tip", {"bill": nums[0], "percent": 15.0, "people": None})
    # split
    if _has(tl, r"\bsplit\b|\bdivide\b.*\b(?:between|among)\b|\bshare\b|per person|each person|each pay|each owe|each of us") \
            or _has(t, r"平分|均分|分攤|攤|每個人|每人|個人分|人分|AA"):
        people = re.search(NUM + r"\s*(?:people|persons|ways|of us|friends|guys)", tl) or re.search(r"(?:between|among|by)\s+" + NUM, tl) \
            or re.search(NUM + r"\s*(?:個人|位|人)", t)
        if people:
            n = float(people.group(1))
            amounts = [float(x) for x in re.findall(NUM, tl)]
            amounts.remove(n) if n in amounts else None
            if amounts:
                return Command("split", {"total": max(amounts), "people": n})
    # percent of
    m = re.search(NUM + r"\s*(?:%|percent|per cent)\s+of\s+" + _MONEY.replace("?:", "?:") + r"\s*\$?" + NUM, tl)
    if m:
        return Command("percent", {"percent": float(m.group(1)), "of": float(m.group(2))})
    m = re.search(NUM + r"\s*(?:" + _MONEY[3:-2] + r")?\s*的\s*(?:百分之\s*" + NUM + r"|" + NUM + r"\s*(?:%|趴))", t)
    if m:
        p = float(m.group(2) or m.group(3))
        return Command("percent", {"percent": p, "of": float(m.group(1))})
    m = re.search(r"百分之\s*" + NUM + r"\s*(?:的)?\s*" + NUM, t)
    if m and _has(t, r"多少|是|等於|算"):
        return Command("percent", {"percent": float(m.group(1)), "of": float(m.group(2))})
    m = re.search(r"(?:what|how much) (?:is|percent|percentage) (?:is )?" + NUM + r" (?:of|out of) " + NUM, tl) \
        or re.search(NUM + r"\s*(?:is|是)\s*" + NUM + r"\s*的百分之(?:幾|多少)", t)
    if m and (_has(tl, r"percent|percentage") or "百分之" in t):
        return Command("percent_of", {"part": float(m.group(1)), "whole": float(m.group(2))})
    # unit conversion
    conv = find_conversion(t, tl)
    if conv:
        return Command("convert", conv)
    # arithmetic
    expr = to_expression(t, tl)
    if expr:
        try:
            value = safe_eval(expr)
        except CalcError as e:
            if str(e) == "division by zero":
                return Command("calc", {"expression": expr, "value": None, "error": "division by zero"})
            return None
        return Command("calc", {"expression": expr, "value": value})
    return None


_EN_OPS = [(r"multiplied by|times|\bx\b|×|\*", "*"), (r"divided by|over|÷|/", "/"), (r"plus|\+|and", "+"),
           (r"minus|less|−|-", "-"), (r"to the power of|raised to", "**"), (r"squared", "**2"), (r"cubed", "**3")]
_ZH_OPS = [(r"乘以|乘上|乘|×|\*|x|X", "*"), (r"除以|÷|/", "/"), (r"加上|加|\+", "+"), (r"減掉|減去|減|−|-", "-"),
           (r"的平方", "**2"), (r"的立方", "**3"), (r"的\s*" + NUM + r"\s*次方", r"**\1")]


def to_expression(t: str, tl: str) -> str | None:
    """"what's 12 times 7" -> "12*7"; 「兩百乘以三等於多少」 -> "200*3". None unless the whole text is a sum."""
    s = tl.strip()
    s = re.sub(r"^(?:hey |ok |okay )?(?:please |can you |could you )?(?:calculate|compute|work out|what(?:'s| is)|how much is|"
               r"what do you get (?:for|if you)|tell me)\s+", "", s)
    s = re.sub(r"\s*(?:please|equals?|is what|=|\?|。|？)+\s*$", "", s)
    m = re.match(r"(?:the )?square root of\s+" + NUM + "$", s)
    if m:
        return f"sqrt({m.group(1)})"
    zh = re.sub(r"^(?:請|幫我|麻煩)?(?:算一下|算算|計算一下|計算|算)?\s*", "", t.strip())
    zh = re.sub(r"\s*(?:等於|是|會是)?\s*(?:多少|幾|什麼)?\s*(?:呢|啊|呀)?[?？。]?$", "", zh)
    m = re.match(NUM + r"\s*(?:的)?平方根$", zh) or re.match(r"根號\s*" + NUM + "$", zh)
    if m:
        return f"sqrt({m.group(1)})"
    for src, ops in ((s, _EN_OPS), (zh, _ZH_OPS)):
        e = src
        for pat, rep in ops:
            e = re.sub(pat, " " + rep + " " if not rep.startswith("**") or "\\" in rep else rep, e)
        e = e.replace("(", " ( ").replace(")", " ) ")
        e = re.sub(r"\s+", "", e)
        if re.fullmatch(r"[\d.()+\-*/%]+(?:\*\*[\d.]+)?[\d.()+\-*/%*]*", e) and re.search(r"\d[)]*(?:\*\*|[+\-*/%])[(]*-?\d|\*\*\d", e):
            return e
    return None


# --- reminders and lists (per user) ----------------------------------------------------------------------------
_LIST_EN = r"(shopping|grocery|groceries|to-?do|todo|packing)\s+list|\blist\b"
_LIST_ZH = r"(購物|買菜|待辦|代辦|行李)?(?:清單|列表)"


def _list_name(m_en, m_zh) -> str:
    word = (m_en.group(1) if m_en and m_en.group(1) else "") or (m_zh.group(1) if m_zh and m_zh.group(1) else "")
    return "todo" if word and re.match(r"to-?do|todo|待辦|代辦", word) else "shopping" if word else "shopping"


def _lists(t: str, tl: str) -> Command | None:
    m = re.match(r"(?:please |can you |could you )?remind me to (.+?)[.?!]?$", tl)
    if m and not parse_duration(t):
        return Command("reminder_add", {"item": m.group(1)})
    m = re.match(r"(?:請|幫我)?提醒我(?!\d)(.+?)[。？！]?$", t)
    if m and not parse_duration(t):
        return Command("reminder_add", {"item": m.group(1)})
    if _has(tl, r"(?:what are|read|list|show|tell me) (?:all )?my reminders|any reminders|my reminders\??$") \
            or _has(t, r"(?:我的|有什麼|有哪些|有沒有)提醒|提醒事項"):
        if _has(tl, r"\bclear|delete all") or _has(t, r"清空|全部刪除"):
            return Command("list_clear", {"list": "reminders"})
        return Command("list_show", {"list": "reminders"})
    m_en, m_zh = re.search(_LIST_EN, tl), re.search(_LIST_ZH, t)
    if not (m_en or m_zh):
        return None
    name = _list_name(m_en, m_zh)
    m = re.match(r"(?:please )?(?:add|put) (.+?) (?:to|on|in) (?:my |the )?(?:\w+(?:-\w+)? )?list", tl)
    if m:
        return Command("list_add", {"list": name, "item": m.group(1)})
    m = re.search(r"(?:把|將)(.+?)(?:加到|加入|放到|放進|記到)(?:我的)?" + _LIST_ZH, t) or re.search(_LIST_ZH + r"(?:裡)?(?:加上?|新增)(.+?)[。]?$", t)
    if m:
        return Command("list_add", {"list": name, "item": m.group(1) if m.re.pattern.startswith("(?:把") else m.group(2)})
    m = re.match(r"(?:please )?(?:remove|delete|take) (.+?) (?:from|off) (?:my |the )?(?:\w+(?:-\w+)? )?list", tl)
    if m:
        return Command("list_remove", {"list": name, "item": m.group(1)})
    m = re.search(r"(?:把|將)?(.+?)從(?:我的)?" + _LIST_ZH + r"(?:裡)?(?:刪除|刪掉|拿掉|移除)", t)
    if m:
        return Command("list_remove", {"list": name, "item": m.group(1)})
    if _has(tl, r"\bclear\b|\bempty\b|delete (?:my|the) .*list") or _has(t, r"清空|全部刪除|清掉"):
        return Command("list_clear", {"list": name})
    if _has(tl, r"what'?s on|what is on|read|show|what do i need|\?$") or _has(t, r"有什麼|有哪些|唸|念|看一下|是什麼"):
        return Command("list_show", {"list": name})
    return None


# --- entry ----------------------------------------------------------------------------------------------------
def parse(text: str) -> Command | None:
    """The command for a user utterance, or None (then the turn goes to the LLM as usual)."""
    if not text or len(text) > 200:
        return None
    t = normalize_numbers(text.strip())
    tl = t.lower()
    tl = re.sub(r"[’`]", "'", tl)
    for f in (_briefing, _timer, _lists, _weather, _world_clock, _calc):
        cmd = f(t, tl)
        if cmd is not None:
            return cmd
    return None
