"""Run a parsed command: every number and time here is computed by code. Returns the line to speak and, for timers
and the stopwatch, a structured action the page carries out (static/commands.js)."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

from .catalogue import CITIES, DEFAULT_PLACE, DEFAULT_ZONE
from .numbers import fmt_num
from .rules import Command
from .timers import TimerBook
from .units import NAMES, convert
from .weather import WeatherService, describe


@dataclass
class CommandResult:
    kind: str
    say: str
    action: dict | None = None
    data: dict = field(default_factory=dict)

    def to_event(self) -> dict:
        return {"type": "command", "kind": self.kind, "action": self.action, "data": self.data, "say": self.say}


def fmt_duration(sec: float, lang: str) -> str:
    sec = int(round(sec))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if lang == "zh":
        return "".join(p for p in (f"{h}小時" if h else "", f"{m}分鐘" if m else "", f"{s}秒" if s or not (h or m) else ""))
    parts = [f"{v} {u}{'' if v == 1 else 's'}" for v, u in ((h, "hour"), (m, "minute"), (s, "second")) if v]
    return " and ".join(parts) if parts else "0 seconds"


_WD_ZH = "一二三四五六日"


def fmt_date(d: dt.date, lang: str) -> str:
    return f"{d.month}月{d.day}日星期{_WD_ZH[d.weekday()]}" if lang == "zh" else d.strftime("%A, %B ") + str(d.day)


def fmt_time(t: dt.datetime, lang: str) -> str:
    if lang == "zh":
        part = "凌晨" if t.hour < 5 else "上午" if t.hour < 12 else "下午" if t.hour < 18 else "晚上"
        h = t.hour % 12 or 12
        return f"{part}{h}點{t.minute:02d}分" if t.minute else f"{part}{h}點"
    return f"{t.hour % 12 or 12}:{t.minute:02d} {'AM' if t.hour < 12 else 'PM'}"


class Executor:
    def __init__(self, weather: WeatherService | None = None, timers: TimerBook | None = None,
                 now=None, place: dict | None = None, reminders=None, lists=None):
        self.weather = weather or WeatherService()
        self.timers = timers or TimerBook()
        self.now = now or (lambda: dt.datetime.now(dt.timezone.utc))
        self.place = place or DEFAULT_PLACE
        self.lists = lists           # ListStore or None (then list commands answer that lists are off)
        if reminders is None and lists is not None:
            reminders = lambda user: lists.items(user, "reminders")  # noqa: E731
        self.reminders = reminders   # callable(user) -> list[str], read out in the briefing

    async def run(self, cmd: Command, lang: str, user: str = "") -> CommandResult:
        lang = "zh" if lang != "en" else "en"
        fn = getattr(self, "_" + cmd.kind)
        try:
            return await fn(cmd, lang, user)
        except LookupError:
            return CommandResult(cmd.kind, self._z(lang, "這台伺服器沒有開啟清單功能。", "Lists are not enabled on this server."))
        except Exception:  # noqa: BLE001 - weather outages etc.: a short spoken apology, never a crash
            if cmd.kind.startswith(("weather", "sun", "uv", "briefing")):
                say = "抱歉，目前查不到天氣資料。" if lang == "zh" else "Sorry, I can't get the weather right now."
                return CommandResult(cmd.kind, say)
            raise

    def _z(self, lang, zh, en):
        return zh if lang == "zh" else en

    # --- timers ---
    async def _timer_start(self, cmd, lang, user):
        s = cmd.args["seconds"]
        self.timers.start(user, s)
        return CommandResult("timer_start", self._z(lang, f"好的，計時{fmt_duration(s, lang)}，開始。",
                                                    f"Timer set for {fmt_duration(s, lang)}."),
                             {"type": "timer", "op": "start", "seconds": s})

    async def _timer_add(self, cmd, lang, user):
        t = self.timers.add(user, cmd.args["seconds"])
        left = t.left(self.timers.clock())
        return CommandResult("timer_add", self._z(lang, f"好的，計時器還剩{fmt_duration(left, lang)}。",
                                                  f"Done. {fmt_duration(left, lang)} left on the timer."),
                             {"type": "timer", "op": "set", "seconds": round(left), "paused": t.paused})

    def _no_timer(self, kind, lang):
        return CommandResult(kind, self._z(lang, "目前沒有計時器。", "There's no timer running."),
                             {"type": "timer", "op": "none"})

    async def _timer_left(self, cmd, lang, user):
        t = self.timers.timer(user)
        if t is None:
            return self._no_timer("timer_left", lang)
        left = t.left(self.timers.clock())
        extra = self._z(lang, "（已暫停）", " (paused)") if t.paused else ""
        return CommandResult("timer_left", self._z(lang, f"還剩{fmt_duration(left, lang)}{extra}。",
                                                   f"{fmt_duration(left, lang)} left{extra}."),
                             {"type": "timer", "op": "set", "seconds": round(left), "paused": t.paused})

    async def _timer_pause(self, cmd, lang, user):
        t = self.timers.pause(user)
        if t is None:
            return self._no_timer("timer_pause", lang)
        left = t.left(self.timers.clock())
        return CommandResult("timer_pause", self._z(lang, f"計時器已暫停，還剩{fmt_duration(left, lang)}。",
                                                    f"Timer paused with {fmt_duration(left, lang)} left."),
                             {"type": "timer", "op": "pause", "seconds": round(left)})

    async def _timer_resume(self, cmd, lang, user):
        t = self.timers.resume(user)
        if t is None:
            return self._no_timer("timer_resume", lang)
        left = t.left(self.timers.clock())
        return CommandResult("timer_resume", self._z(lang, "計時繼續。", "Timer resumed."),
                             {"type": "timer", "op": "resume", "seconds": round(left)})

    async def _timer_cancel(self, cmd, lang, user):
        if not self.timers.cancel(user):
            return self._no_timer("timer_cancel", lang)
        return CommandResult("timer_cancel", self._z(lang, "計時器已取消。", "Timer cancelled."),
                             {"type": "timer", "op": "cancel"})

    async def _stopwatch_start(self, cmd, lang, user):
        self.timers.sw_start(user)
        return CommandResult("stopwatch_start", self._z(lang, "碼錶開始。", "Stopwatch started."),
                             {"type": "stopwatch", "op": "start"})

    async def _stopwatch_stop(self, cmd, lang, user):
        v = self.timers.sw_stop(user)
        if v is None:
            return CommandResult("stopwatch_stop", self._z(lang, "碼錶還沒開始。", "The stopwatch isn't running."),
                                 {"type": "stopwatch", "op": "none"})
        return CommandResult("stopwatch_stop", self._z(lang, f"碼錶停止：{fmt_duration(v, lang)}。",
                                                       f"Stopwatch stopped at {fmt_duration(v, lang)}."),
                             {"type": "stopwatch", "op": "stop", "seconds": round(v, 1)})

    async def _stopwatch_reset(self, cmd, lang, user):
        self.timers.sw_reset(user)
        return CommandResult("stopwatch_reset", self._z(lang, "碼錶歸零。", "Stopwatch reset."),
                             {"type": "stopwatch", "op": "reset"})

    # --- reminders and lists ---
    _LNAMES = {"reminders": ("提醒事項", "reminders"), "shopping": ("購物清單", "shopping list"), "todo": ("待辦清單", "to-do list")}

    def _store(self, lang):
        if self.lists is None:
            raise LookupError("lists are not enabled")
        return self.lists

    async def _reminder_add(self, cmd, lang, user):
        self._store(lang).add(user, "reminders", cmd.args["item"])
        return CommandResult("reminder_add", self._z(lang, f"好的，我記下了：{cmd.args['item']}。", f"OK, I'll remind you to {cmd.args['item']}."),
                             data={"note": "shown in the briefing; nothing fires on its own"})

    async def _list_add(self, cmd, lang, user):
        zh, en = self._LNAMES[cmd.args["list"]]
        self._store(lang).add(user, cmd.args["list"], cmd.args["item"])
        return CommandResult("list_add", self._z(lang, f"已把{cmd.args['item']}加到{zh}。", f"Added {cmd.args['item']} to your {en}."))

    async def _list_remove(self, cmd, lang, user):
        zh, en = self._LNAMES[cmd.args["list"]]
        ok = self._store(lang).remove(user, cmd.args["list"], cmd.args["item"])
        if not ok:
            return CommandResult("list_remove", self._z(lang, f"{zh}裡沒有{cmd.args['item']}。", f"{cmd.args['item']} isn't on your {en}."))
        return CommandResult("list_remove", self._z(lang, f"已從{zh}刪除{cmd.args['item']}。", f"Removed {cmd.args['item']} from your {en}."))

    async def _list_clear(self, cmd, lang, user):
        zh, en = self._LNAMES[cmd.args["list"]]
        self._store(lang).clear(user, cmd.args["list"])
        return CommandResult("list_clear", self._z(lang, f"{zh}已清空。", f"Your {en} is now empty."))

    async def _list_show(self, cmd, lang, user):
        zh, en = self._LNAMES[cmd.args["list"]]
        items = self._store(lang).items(user, cmd.args["list"])
        if not items:
            return CommandResult("list_show", self._z(lang, f"{zh}是空的。", f"Your {en} is empty."), data={"items": []})
        return CommandResult("list_show", self._z(lang, f"{zh}：" + "、".join(items) + "。", f"Your {en}: " + ", ".join(items) + "."),
                             data={"items": items})

    # --- clock ---
    async def _world_clock(self, cmd, lang, user):
        city = cmd.args.get("city") or ""
        zone, en, zh = CITIES.get(city, (DEFAULT_ZONE, "", ""))
        t = self.now().astimezone(ZoneInfo(zone))
        here = self.now().astimezone(ZoneInfo(DEFAULT_ZONE))
        day = ""
        if city and t.date() != here.date():
            day = self._z(lang, "明天" if t.date() > here.date() else "昨天",
                          " tomorrow" if t.date() > here.date() else " yesterday")
        if not city:
            say = self._z(lang, f"現在是{fmt_time(t, lang)}。", f"It's {fmt_time(t, lang)}.")
        else:
            say = self._z(lang, f"{zh}現在是{day}{fmt_time(t, lang)}。", f"In {en} it's {fmt_time(t, lang)}{day}.")
        return CommandResult("world_clock", say, data={"zone": zone, "time": t.strftime("%H:%M")})

    # --- calculations ---
    async def _calc(self, cmd, lang, user):
        v = cmd.args["value"]
        if v is None:
            return CommandResult("calc", self._z(lang, "不能除以零。", "You can't divide by zero."), data={"value": None})
        return CommandResult("calc", self._z(lang, f"答案是{fmt_num(v)}。", f"That's {fmt_num(v)}."), data={"value": v})

    async def _percent(self, cmd, lang, user):
        v = cmd.args["percent"] / 100 * cmd.args["of"]
        p, o = fmt_num(cmd.args["percent"]), fmt_num(cmd.args["of"])
        return CommandResult("percent", self._z(lang, f"{o}的百分之{p}是{fmt_num(v)}。", f"{p}% of {o} is {fmt_num(v)}."),
                             data={"value": v})

    async def _percent_of(self, cmd, lang, user):
        if not cmd.args["whole"]:
            return CommandResult("percent_of", self._z(lang, "不能除以零。", "I can't divide by zero."))
        v = cmd.args["part"] / cmd.args["whole"] * 100
        return CommandResult("percent_of", self._z(lang, f"是百分之{fmt_num(v)}。", f"That's {fmt_num(v)}%."), data={"value": v})

    async def _tip(self, cmd, lang, user):
        bill, p, n = cmd.args["bill"], cmd.args["percent"], cmd.args.get("people")
        tip = bill * p / 100
        total = bill + tip
        say = self._z(lang, f"百分之{fmt_num(p)}的小費是{fmt_num(tip)}，總共{fmt_num(total)}。",
                      f"A {fmt_num(p)}% tip is {fmt_num(tip)}, for a total of {fmt_num(total)}.")
        data = {"value": tip, "total": total}
        if n and n > 0:
            data["per_person"] = total / n
            say += self._z(lang, f"{fmt_num(n)}個人分，每人{fmt_num(total / n)}。", f" Split {fmt_num(n)} ways, that's {fmt_num(total / n)} each.")
        return CommandResult("tip", say, data=data)

    async def _split(self, cmd, lang, user):
        total, n = cmd.args["total"], cmd.args["people"]
        if n <= 0:
            return CommandResult("split", self._z(lang, "人數要大於零。", "The number of people must be more than zero."))
        v = total / n
        return CommandResult("split", self._z(lang, f"{fmt_num(total)}由{fmt_num(n)}個人平分，每人{fmt_num(v)}。",
                                              f"{fmt_num(total)} split {fmt_num(n)} ways is {fmt_num(v)} each."),
                             data={"value": v})

    async def _convert(self, cmd, lang, user):
        a = cmd.args
        v = convert(a["value"], a["from"], a["to"])
        names = NAMES[lang]
        sep = "" if lang == "zh" else " "
        say = self._z(lang, f"{fmt_num(a['value'])}{names[a['from']]}等於{fmt_num(v)}{names[a['to']]}。",
                      f"{fmt_num(a['value'])} {names[a['from']]} is {fmt_num(v)}{sep}{names[a['to']]}.")
        return CommandResult("convert", say, data={"value": v})

    # --- weather ---
    async def _fc(self):
        p = self.place
        return await self.weather.forecast(p["lat"], p["lon"], p["tz"])

    def _local_now(self):
        return self.now().astimezone(ZoneInfo(self.place["tz"]))

    def _day_index(self, fc, date: dt.date) -> int | None:
        days = fc.get("daily", {}).get("time", [])
        return days.index(date.isoformat()) if date.isoformat() in days else None

    def _day_line(self, fc, i, lang, label) -> str:
        d = fc["daily"]
        w = describe(d["weather_code"][i], lang)
        hi, lo = round(d["temperature_2m_max"][i]), round(d["temperature_2m_min"][i])
        rain = d.get("precipitation_probability_max", [None] * (i + 1))[i]
        r = "" if rain is None else self._z(lang, f"，降雨機率{rain}%", f", {rain}% chance of rain")
        return self._z(lang, f"{label}{w}，{lo}到{hi}度{r}", f"{label} {w}, {lo} to {hi} degrees{r}")

    async def _weather_day(self, kind, offset, lang):
        fc = await self._fc()
        day = self._local_now().date() + dt.timedelta(days=offset)
        i = self._day_index(fc, day)
        if i is None:
            raise ValueError("no forecast for the day")
        place = self.place["name_zh" if lang == "zh" else "name_en"]
        if offset == 0:
            label = self._z(lang, f"{place}今天", f"{place} today:")
            cur = fc.get("current", {})
            now = ""
            if "temperature_2m" in cur:
                now = self._z(lang, f"現在{round(cur['temperature_2m'])}度，", f"It's {round(cur['temperature_2m'])} degrees now. ")
            line = now + self._day_line(fc, i, lang, label)
        else:
            line = self._day_line(fc, i, lang, self._z(lang, f"{place}明天", f"{place} tomorrow:"))
        return CommandResult(kind, line + self._z(lang, "。", "."), data={"date": day.isoformat()})

    async def _weather_today(self, cmd, lang, user):
        return await self._weather_day("weather_today", 0, lang)

    async def _weather_tomorrow(self, cmd, lang, user):
        return await self._weather_day("weather_tomorrow", 1, lang)

    async def _weather_hourly(self, cmd, lang, user):
        fc = await self._fc()
        h = fc["hourly"]
        now = self._local_now().replace(minute=0, second=0, microsecond=0, tzinfo=None)
        times = [dt.datetime.fromisoformat(x) for x in h["time"]]
        idx = [k for k, t in enumerate(times) if now <= t][:12:3]   # every 3 hours over the next 12
        parts = []
        for k in idx:
            t = times[k]
            hour = self._z(lang, f"{t.hour}點", f"{t.hour % 12 or 12} {'AM' if t.hour < 12 else 'PM'}")
            rain = h["precipitation_probability"][k]
            parts.append(self._z(lang, f"{hour}{round(h['temperature_2m'][k])}度、{describe(h['weather_code'][k], lang)}、降雨{rain}%",
                                 f"{hour}: {round(h['temperature_2m'][k])} degrees, {describe(h['weather_code'][k], lang)}, {rain}% rain"))
        if not parts:
            raise ValueError("no hourly data")
        say = self._z(lang, "接下來幾小時：" + "；".join(parts) + "。", "Next few hours: " + "; ".join(parts) + ".")
        return CommandResult("weather_hourly", say)

    async def _weather_weekend(self, cmd, lang, user):
        fc = await self._fc()
        today = self._local_now().date()
        sat = today + dt.timedelta(days=(5 - today.weekday()) % 7) if today.weekday() != 6 else today - dt.timedelta(days=1)
        lines = []
        for d in (sat, sat + dt.timedelta(days=1)):
            i = self._day_index(fc, d)
            if i is None:
                continue
            label = self._z(lang, "星期六" if d.weekday() == 5 else "星期日", "Saturday:" if d.weekday() == 5 else "Sunday:")
            lines.append(self._day_line(fc, i, lang, label))
        if not lines:
            raise ValueError("no weekend data")
        return CommandResult("weather_weekend", self._z(lang, "；".join(lines) + "。", ". ".join(lines) + "."))

    async def _sun(self, cmd, lang, user):
        fc = await self._fc()
        day = self._local_now().date() + dt.timedelta(days=1 if cmd.args.get("day") == "tomorrow" else 0)
        i = self._day_index(fc, day)
        rise = dt.datetime.fromisoformat(fc["daily"]["sunrise"][i])
        sset = dt.datetime.fromisoformat(fc["daily"]["sunset"][i])
        label = self._z(lang, "明天" if cmd.args.get("day") == "tomorrow" else "今天", "Tomorrow" if cmd.args.get("day") == "tomorrow" else "Today")
        return CommandResult("sun", self._z(lang, f"{label}日出{fmt_time(rise, lang)}，日落{fmt_time(sset, lang)}。",
                                            f"{label}, sunrise is at {fmt_time(rise, lang)} and sunset at {fmt_time(sset, lang)}."))

    async def _uv(self, cmd, lang, user):
        fc = await self._fc()
        day = self._local_now().date() + dt.timedelta(days=1 if cmd.args.get("day") == "tomorrow" else 0)
        i = self._day_index(fc, day)
        uv = fc["daily"]["uv_index_max"][i]
        level = uv_level(uv, lang)
        advice = self._z(lang, "，記得防曬" if uv >= 6 else "", ". Wear sunscreen" if uv >= 6 else "")
        return CommandResult("uv", self._z(lang, f"紫外線指數最高{fmt_num(uv)}，{level}{advice}。",
                                           f"The UV index peaks at {fmt_num(uv)}, {level}{advice}."), data={"uv": uv})

    async def _briefing(self, cmd, lang, user):
        now = self._local_now()
        parts = [self._z(lang, f"今天是{fmt_date(now.date(), lang)}，現在{fmt_time(now, lang)}。",
                         f"It's {fmt_date(now.date(), lang)}, {fmt_time(now, lang)}.")]
        try:
            parts.append((await self._weather_today(cmd, lang, user)).say)
        except Exception:  # noqa: BLE001
            parts.append(self._z(lang, "目前查不到天氣。", "The weather isn't available right now."))
        if self.reminders is not None:
            items = list(self.reminders(user) or [])
            if items:
                parts.append(self._z(lang, "提醒事項：" + "、".join(items) + "。", "Reminders: " + "; ".join(items) + "."))
            else:
                parts.append(self._z(lang, "今天沒有提醒事項。", "No reminders for today."))
        t = self.timers.timer(user)
        if t is not None:
            parts.append(self._z(lang, f"計時器還剩{fmt_duration(t.left(self.timers.clock()), lang)}。",
                                 f"Your timer has {fmt_duration(t.left(self.timers.clock()), lang)} left."))
        return CommandResult("briefing", ("" if lang == "zh" else " ").join(parts))


def uv_level(uv: float, lang: str) -> str:
    levels = [(3, "low", "低量級"), (6, "moderate", "中量級"), (8, "high", "高量級"), (11, "very high", "過量級"),
              (99, "extreme", "危險級")]
    for lim, en, zh in levels:
        if uv < lim:
            return zh if lang == "zh" else en
    return "危險級" if lang == "zh" else "extreme"
