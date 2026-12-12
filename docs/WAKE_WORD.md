# Wake word (server-side keyword spotting)

Hands-free interruption: while the assistant is busy (music playing or the reply being spoken), saying
**"Hey Jarvis"**, **「嘿 賈維斯」** or **「賈維斯」** stops it and starts listening. Code: `vv/wake.py`.

## Engine

- sherpa-onnx `KeywordSpotter` with the streaming zipformer transducer
  `sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20` (Apache-2.0, ~3 M parameters, English + Mandarin).
  Download: `scripts/download_models.py kws` (sha256-pinned, ~33 MB) into `models/kws/<name>/`.
- CPU only, 1 thread by default (`VV_KWS_THREADS`), int8 encoder/joiner (`VV_KWS_INT8=1`), chunk 16
  (`VV_KWS_CHUNK`, 8 = lower latency). One shared model (~30 MB RAM); one sherpa stream per WebSocket.
  Real-time factor ~0.03 on one core, see Measurements.
- Keywords are set per stream (`create_stream(keywords)`), so each client may use its own phrases.

## Privacy

- The page streams microphone audio **only while the assistant is busy** (music or reply speech) and only after
  the user enabled hands-free mode.
- Each binary frame is converted to float, fed to the spotter and dropped immediately. No audio, no transcript
  and no audio lengths per user are stored or logged; at most counters (number of detections).
- Per-session memory is bounded: one sherpa stream, no audio buffer; the stream is rebuilt after 300 s of audio
  without a detection (`STREAM_MAX_S`) and reset after every detection.

## Protocol (WebSocket, route added in `vv/server.py`)

Text frames (JSON), validated by `vv.wake.parse_control(text)`:

| message | meaning |
|---|---|
| `{"type":"start","phrases":["Hey Jarvis","賈維斯"],"busy":true}` | open a session; `phrases` optional (default `DEFAULT_WAKE_WORDS`), 1-5 phrases of at most 30 characters; `busy` optional (default true) |
| `{"type":"busy","busy":false}` | switch threshold (busy = stricter) |
| `{"type":"stop"}` | end the session |

Binary frames: 16 kHz mono int16 little-endian PCM, ~100 ms (3200 bytes) each, at most `MAX_FRAME_BYTES`
(32000 bytes = 1 s). Invalid messages raise `ValueError` with a short message that is safe to send back.

Server side (sketch):

```python
spotter = WakeSpotter()                      # one per process; spotter.available, spotter.load()
session = spotter.make_session(msg["phrases"], busy=msg["busy"])
hits = await asyncio.to_thread(session.accept, frame)   # CPU work: never call it on the event loop
# hits: list of original phrase texts, e.g. ["Hey Jarvis"]; session.set_busy(b), session.reset(), session.close()
```

Overlapping phrases (「嘿 賈維斯」 contains 「賈維斯」) may be reported under either name; treat any hit as the wake
word.

## Thresholds

`keywords_threshold` (0..1, higher = stricter) per stream:

| config field | env | default | used when |
|---|---|---|---|
| `wake_threshold` | `VV_WAKE_THRESHOLD` | 0.2 | idle / quiet |
| `wake_threshold_busy` | `VV_WAKE_THRESHOLD_BUSY` | 0.3 | music playing or reply being spoken |
| `wake_keywords_score` | `VV_WAKE_SCORE` | 1.0 | keyword boost (`:score`) |

The busy threshold is stricter because the microphone then also hears music and the assistant's own voice.
The defaults come from the measurements below.

## Tokenization

`vv.wake.tokenize(phrase)` turns a phrase into model tokens (`tokens.txt`):

- English words: `en.phone` (CMUdict-style ARPAbet with stress), e.g. `Hey Jarvis` -> `HH EY1 JH AA1 R V AH0 S`.
- Chinese characters (traditional and simplified): pinyin from the MeloTTS lexicon
  (`models/tts/vits-melo-tts-zh_en/lexicon.txt`, multi-character words first), converted to the model's
  initial + tonal final tokens: 「賈維斯」 -> `j iǎ w éi s ī`. y/w are initials (`y ǒu`), ü is written `u` after
  j/q/x/y and `ü` after n/l (`n ǚ`, `l üè`), neutral tone = untoned final (`d e`).
- Unknown words/characters or tokens missing from the model raise `ValueError`. (pypinyin is not needed.)

## Measurements

Date: 2026-12-08. Script: `scripts/wake_measure.py --write-docs` (CPU, ~2.5 min incl. clip synthesis; raw
numbers in `docs/wake_word_measurements.json`). Model int8, chunk 16, 1 thread, keyword boost 1.0, phrases =
`DEFAULT_WAKE_WORDS`, audio streamed in 100 ms frames like the page does.

Clips (Kokoro v1.1 voices, 16 kHz, 0.6 s silence padding each side): wake EN "Hey Jarvis" (12: 3 English
voices x 2 speeds x 2 texts), wake EN + command ("Hey Jarvis, next song.", 6), wake ZH
「嘿，贾维斯」「贾维斯」 (12: 6 Mandarin voices), wake ZH + command (3); non-wake EN (18: "service",
"Travis", "Davis and Marvin", "harvest", "Hey, can you play...") and ZH (24: 「假的」「維持」「維修」「拉斯維加斯」「嘿，你好」).
Each clip clean and with synthetic music (chords, bass, kick/snare/hi-hat) 10 dB and 5 dB below the speech.
Stream: 10 minutes of non-wake speech over continuous music (-5 dB).

Miss = wake clips not detected; false = non-wake clips with any detection (all clips of a kind pooled):

| threshold | miss clean | miss music-10dB | miss music-5dB | false clean | false music-10dB | false music-5dB | false/h 10-min music+speech |
|---|---|---|---|---|---|---|---|
| 0.15 | 12% | 18% | 27% | 0% | 0% | 0% | 0.0 |
| 0.2 | 12% | 18% | 27% | 0% | 0% | 0% | 0.0 |
| 0.25 | 12% | 18% | 27% | 0% | 0% | 0% | 0.0 |
| 0.3 | 12% | 18% | 30% | 0% | 0% | 0% | 0.0 |
| 0.35 | 15% | 30% | 36% | 0% | 0% | 0% | 0.0 |
| 0.4 | 21% | 30% | 36% | 0% | 0% | 0% | 0.0 |
| 0.5 | 58% | 48% | 58% | 0% | 0% | 0% | 0.0 |

Chosen defaults: **`wake_threshold` 0.2** (normal) and **`wake_threshold_busy` 0.3** (busy): busy misses 12% of
clean wake clips (18% at -10 dB music, 30% at -5 dB) with no false trigger on any non-wake clip or in the
10-minute stream. Above 0.3 the miss rate rises quickly; below 0.25 nothing changes on this data. Zero false
triggers at every threshold means the synthetic negatives are too easy to bound the false-alarm rate: re-measure
with real recordings. Per set at 0.3 (clean): EN 17%, EN + command 17%, ZH 0%, ZH + command 33% (1 of 3).
Most misses are one English voice (af_sol) that blends "hey" into "Jarvis"; each "Hey ..." / 「嘿 ...」 phrase
therefore also gets a keyword line without the leading word (mapped to the same phrase), which cut the clean
miss rate from 25% to 12%. Speed: real-time factor 0.0269 on one core (100 ms frame in ~3 ms) while 7 processes ran.

## Limitations

- Measured on synthetic clips only (Kokoro TTS voices, synthetic music). Real voices, rooms, far-field
  microphones and real music with vocals will be worse; re-measure with real recordings before relying on it.
- Echo: the page relies on the browser's acoustic echo cancellation (`echoCancellation: true`) to remove the
  assistant's own reply voice. YouTube plays in an iframe on the same device; browser AEC usually covers it,
  but not on every device/browser (headphones avoid the problem).
- Only phrases whose words are in `en.phone` / the Melo lexicon can be used.
- Network: audio goes to the server while busy (a few kB/s); the WebSocket must be authenticated like the rest
  of the app.

## Later

- In-browser keyword spotter (no audio leaves the device): see `docs/WAKE_BROWSER_FEASIBILITY.md`. The
  recommended route is a custom sherpa-onnx WASM KWS build with the same model and thresholds, with this server path
  as the fallback. No prebuilt KWS WASM exists, and the emsdk toolchain (~1.2–1.5 GB) needs the user's OK.
