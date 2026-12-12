# Assistant commands

Short, exact requests are answered by code, not by the language model: timers, the stopwatch, the time in other
cities, calculations and conversions, the weather, and the daily briefing. All arithmetic and all times are
computed by code. The model is not asked for numbers.

## How it works

1. `vv.commands.parse(text)` matches the utterance with rules (English and Mandarin, Traditional Chinese as written
   in Taiwan). Chinese numerals are turned into digits first (「兩百三十五」 → 235, 「一千五」 → 1500,
   「一個半小時」 → 1.5 h), and so are English number words up to ninety. If nothing matches, the result is
   `None` and the turn goes to the model as before.
2. `Executor.run(cmd, lang, user)` runs it and returns a `CommandResult`:
   - `say`: the line to speak (in `zh` or `en`);
   - `action`: for timers and the stopwatch, a structured action that the page carries out
     (`{"type": "timer", "op": "start", "seconds": 300}`);
   - `data`: computed values (for example `{"value": 12.5}`).
3. The turn stream sends `result.to_event()` (`{"type": "command", ...}`), then the spoken line through the normal
   text/audio events. The server patch is in `docs/handoff/cmd-assistant.md`.

The catalogue (`vv/commands/catalogue.py`) lists each command with its data and examples. An LLM chooser for
borderline phrasings could use it later. Today only the rules are used.

## Commands

| Kind | Examples | Runs on |
|---|---|---|
| timer_start | "set a timer for 5 minutes", 「倒數十分鐘」, 「一個半小時的計時器」 | per-user state + page |
| timer_add | "add 2 minutes to the timer", 「計時器再加五分鐘」 | per-user state + page |
| timer_left | "how much time is left", 「計時還剩多久」 | per-user state |
| timer_pause / timer_resume / timer_cancel | "pause the timer", 「繼續計時」, 「取消計時」 | per-user state + page |
| stopwatch_start / _stop / _reset | "start the stopwatch", 「碼錶停」, 「碼錶歸零」 | per-user state + page |
| world_clock | "what time is it in London", 「東京現在幾點」, "what time is it" (Taipei) | zoneinfo |
| calc | "what's 12 times 7", 「兩百乘以三等於多少」, "square root of 144" | safe evaluator |
| percent / percent_of | "15 percent of 80", 「八百的百分之十五」, "what percent is 30 of 120" | code |
| tip | "20% tip on 50 dollars", 「一千五小費百分之十」 | code |
| split | "split 1200 between 4 people", 「一千二百元四個人平分」 | code |
| convert | "10 miles in km", "70 F to C", 「三十坪是幾平方公尺」, 「華氏一百度是攝氏幾度」 | unit table |
| weather_today / _tomorrow / _hourly / _weekend | "what's the weather", 「明天會下雨嗎」, 「接下來幾個小時天氣」, 「週末天氣」 | Open-Meteo |
| sun | "when is sunset", 「明天幾點日出」 | Open-Meteo |
| uv | "what's the UV index", 「今天紫外線強嗎」 | Open-Meteo |
| reminder_add | "remind me to call mom", 「提醒我買牛奶」 | per-user file |
| list_add / list_remove / list_clear / list_show | "add milk to my shopping list", 「把雞蛋加到購物清單」, "what are my reminders", 「清空待辦清單」 | per-user file |
| briefing | "What's my update?", 「今天有什麼」 | date + weather (+ timer, + reminders when they exist) |

Units: km, m, cm, mm, miles, yards, feet, inches; kg, g, lb, oz, 台斤; m², 坪 (400/121 m²), sq ft, acres;
L, mL, gallons, cups; km/h, mph; °C, °F, K.

## Safety and privacy

- **No `eval`.** `numbers.safe_eval` walks the Python AST and allows only numbers, `+ - * / // % **`, brackets
  and `sqrt`. Exponents and inputs are size-limited, and division by zero is a spoken error.
- **Timers and the stopwatch** live in memory per user (`timers.TimerBook`). They are gone after a restart. The
  page runs the countdown and plays the alert: three beeps, plus a browser notification if the user has allowed
  notifications. **Nothing fires when no page is open.**
- **Weather** comes from Open-Meteo (free, no key). Decided 2026-12-12: Taipei is the default location. Only the fixed place (Taipei by default, `DEFAULT_PLACE`) is
  sent, never user data. Results are cached for 10 minutes. If the service is down, the user hears a short apology.
  The HTTP fetch can be injected, so the tests use canned JSON and never touch the network.
- **Reminders and lists** (shopping, to-do, reminders) are stored as text only, per user, in
  `<data dir>/lists/<user>.json` (mode 0600, file-locked), and only when the user asks. Reminders are read out in
  the briefing. They do not fire at a set time.
- `VV_COMMANDS=0` turns command matching off.

## Tests

- `tests/test_commands.py`: the blind phrasing set, the evaluator (including rejected inputs), timers with a fake
  clock, the world clock at a fixed time, weather from canned JSON, outages and the briefing.
- `tests/js/commands.test.js`: page timer and stopwatch state with a fake clock.
- `tests/commands_data/commands_blind.json`: 101 phrasings (49 en, 52 zh) written by a separate agent that
  never saw the rules. **First-attempt score: 93/101 (92 %) on the command kind.** After fixes: 101/101 on kinds,
  and all timer durations and numeric answers are correct. The 8 first-attempt misses were: "Timer for ten
  minutes" (English number words), "30 degrees Celsius in Fahrenheit" (taken as weather), 「碼錶歸零」 (零 was read
  as a digit), 「百分之…」 (百 was read as a number, which also broke two tip phrasings), and
  「華氏一百度是攝氏幾度」 (unit before the number). Because the set was then used for tuning, it is now a
  regression set.
- `tests/commands_data/commands_blind2.json`: a second, harder held-out set (70 phrasings, 35 en, 35 zh) from
  another separate agent, written after the first round of fixes. **First-attempt score: 56/70 (80 %) on kinds, and
  18/21 numeric values correct among the matched cases.** Misses were indirect timers ("remind me in 10 minutes",
  「一個半小時後叫我」), "an hour and a quarter", "seventeen times twenty three", 「一千八五個人分」,
  「外面會不會很曬」, 「今天的重點」 and false positives (「放一點下雨的聲音」, 「我好喜歡看日落」). After fixes: 69/70.
  The remaining miss, "give me a minute and a half", is left to the chat model on purpose (xfail).
- Next step: a third blind set to measure accuracy again, since both sets have now been used for tuning.
