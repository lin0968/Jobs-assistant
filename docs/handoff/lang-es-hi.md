# Handoff: lang-es-hi (S6, Spanish and Hindi)

Patches for files owned by other sessions. Without 1 and 2, the server rejects or mis-voices es/hi turns.

1. **vv/server.py, voice/text turn `lang` check (around line 377)**: accept the new languages.
   ```python
   # Speech language chosen on the page: 國語 "zh", 台語 "nan", English "en", Spanish "es", Hindi "hi"; empty = auto.
   if lang not in ("", "zh", "en", "nan", "es", "hi"):
   ```
2. **vv/pipeline.py**: pass the language to the voice and skip speech when no voice exists (text-only fallback).
   - `reply()` (line ~65): after `english = {...}.get(language or "")` add
     `voice_ok = self.tts.can_speak(language)` and in `speak_sentence` return early if `not voice_ok`;
     change the synth call to `asyncio.to_thread(self.tts.synth, sent, english, language)`.
     For typed input with language None, tts.synth already routes Devanagari to Hindi (text only if no voice).
   - `say()` (line ~119): `if speak and self.tts.can_speak(language):` and call `self.tts.synth(sent, english, language)`.
   - docstring of `reply_audio` (line ~129): language may also be "es" | "hi".
   Why: otherwise Spanish text goes to the Kokoro English voice (English pronunciation) and Hindi to MeloTTS.
3. **static/login.js line 14** and **static/clock.js line 62**: `["zh","es","hi"].includes(s.uiLang) ? s.uiLang : "en"`
   instead of `s.uiLang === "zh" ? "zh" : "en"`. clock.js line 39: format dates with
   `toLocaleDateString(lang === "hi" ? "hi-IN" : "es-ES", ...)` for es/hi (currently only zh is special).
4. **static/app.js lines 85–86**: the wake status line pairs en/zh: for es/hi use `part(lang)` then `part("en")`.
5. **static/sections.js** (lines 56, 61, 127, 145, 147, 155, 159, 196, 234, 239) pairs only en/zh: for es/hi use
   `s[l] || s.en` first and English second; `langAttr` should set `e.lang = l` for es/hi.
6. **static/panel.js line 294**: works as is (`I.HTML_LANG[other]`), check that `other` is "en" for es/hi.
7. **tests/conftest.py / tests/ui_fake_server.py** fake ASR: accept "es"/"hi" as `language` if browser e2e should
   cover them (optional).
