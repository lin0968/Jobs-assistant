# In-browser wake word: feasibility (plan item B2)

Status: feasibility report, 2026-12-12 (session S9, branch `wake-browser`). Nothing is implemented yet.
Server-side wake word today: `docs/WAKE_WORD.md`, `vv/wake.py`, `static/wake.js`.

## Summary

- **Feasible, with the same model and the same thresholds as the server.** sherpa-onnx has a WebAssembly
  keyword-spotter target (`wasm/kws/`, `build-wasm-simd-kws.sh`) that wraps the same C API that `vv/wake.py`
  uses through Python.
- **No prebuilt KWS WebAssembly package exists.** No release asset matches `*wasm*kws*` in v2.0.4 or the 90
  releases before it. No CI workflow publishes a KWS Hugging Face Space (the `wasm-simd-hf-space-*` workflows cover
  only ASR, VAD, TTS, diarization and speech enhancement). The npm package `sherpa-onnx` is a Node-only build
  (`-sNODERAWFS=1`) and won't run in a browser. **So we have to build it with Emscripten (emsdk).**
- **The toolchain needs your OK (over 1 GB):** emsdk 4.0.23 (the version `build-wasm-simd-kws.sh` names) is a
  356 MB download (`wasm-binaries.tar.xz`) and about 1.2 to 1.5 GB unpacked (LLVM, binaryen, bundled Node). I did
  not install it. Alternatives are below.
- **Download size for the browser:** about 13 MB of WASM plus 5.4 MB of model, about 7.5 MB gzip in total,
  downloaded once and then cached.
- **Effort:** about 18 to 24 hours of development (2.5 to 3 days), plus a real-device check on an iPhone and an
  Android phone.
- **iOS Safari:** works only while the page is visible, exactly like today's server path. In-browser spotting
  does not add background listening, and the UI must say so.

## 1. How the sherpa-onnx WASM KWS build works

Upstream files (master, checked 2026-12-12):

- `build-wasm-simd-kws.sh` checks for `emcc` (and recommends emsdk 4.0.23), then runs CMake with
  `-DSHERPA_ONNX_ENABLE_WASM=ON -DSHERPA_ONNX_ENABLE_WASM_KWS=ON`, `BUILD_SHARED_LIBS=OFF`, TTS off, binaries off,
  then `make -j8`. onnxruntime is linked statically from a prebuilt WASM static library that CMake fetches.
- `wasm/kws/CMakeLists.txt` links `sherpa-onnx-c-api` into `sherpa-onnx-wasm-kws-main` and exports these C
  functions: `SherpaOnnxCreateKeywordSpotter`, `CreateKeywordStream`, `DecodeKeywordStream`, `GetKeywordResult`,
  `IsKeywordStreamReady`, `ResetKeywordStream`, `OnlineStreamAcceptWaveform`, `InputFinished`, the destroy
  functions, `CopyHeap`, `malloc` and `free`.
- **The model is baked in at build time.** `--preload-file wasm/kws/assets@.` packs `encoder-…onnx`,
  `decoder-…onnx`, `joiner-…onnx` and `tokens.txt` into `sherpa-onnx-wasm-kws-main.data`. The files are mounted in
  the Emscripten memory file system, so no separate model fetch code is needed.
- Output in `install/bin/wasm/`: `sherpa-onnx-wasm-kws-main.{js,wasm,data}`, plus `sherpa-onnx-kws.js` (a JS
  wrapper with `createKws(Module, config)`, `Kws.createStream()`, `acceptWaveform(sr, Float32Array)`, `isReady`,
  `decode`, `getResult`, `reset`) and a demo `app.js`/`index.html`.
- The build is single-threaded (no `-pthread`), so it needs no `SharedArrayBuffer`, COOP or COEP headers.

**Changes we need in our own build.** The build has to happen anyway, so these are small CMake and asset edits:

1. **Model files.** Use our model, not the wenetspeech example. Rename the int8 encoder and joiner of
   `sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20` (chunk 16) to the file names the CMake check expects, or edit
   the check. Leave out `en.phone` and `test_wavs/`.
2. **Per-stream keywords.** Add `SherpaOnnxCreateKeywordStreamWithKeywords` to `exported_functions`. It exists in
   `c-api.h`. The stock JS wrapper's `createStream()` has no keyword argument, but the server sets keywords,
   boost and threshold per stream (`"<tokens> :1 #0.3 @k0"`, `vv/wake.py` `_build`). With this export the browser
   builds exactly the same keyword string.
3. **Memory.** Lower `INITIAL_MEMORY=512MB` to about 64 MB and keep `ALLOW_MEMORY_GROWTH`. A 512 MB reservation
   is risky on phones, iOS in particular. The model needs about 30 MB of RAM on the server.

### Build options (pick one; each needs your OK)

| option | where | cost | notes |
|---|---|---|---|
| A. emsdk on the dev pod | `/workspace/emsdk` (network volume, survives restarts) | 356 MB download, ~1.2–1.5 GB on disk, ~15–25 min build (onnxruntime static lib fetched by CMake) | simplest; over the 1 GB limit in CLAUDE.md, so ask first |
| B. GitHub Actions in the private repo | runner with `mymindstorm/setup-emsdk` | no local disk; Actions minutes | build artifact committed to `static/kws/`; reproducible |
| C. Docker `emscripten/emsdk:4.0.23` | needs Docker | ~1.5 GB image | no Docker in the RunPod pod, so not an option here |

In every case the build output (`.js`, `.wasm`, `.data`) is vendored into `static/kws/` with a `LICENSES.md`
entry (sherpa-onnx is Apache-2.0, onnxruntime is MIT, the model is Apache-2.0), like `static/vendor/`. Users never
need the toolchain.

**Fallback (option 2 in B2), not recommended.** Use the already vendored onnxruntime-web
(`static/vendor/ort-wasm-simd-threaded.wasm`, 15 MB). That needs a port of kaldi-native-fbank and of the
transducer keyword search with its context graph, boost and threshold logic into JS. That is about 3 to 5 more
days, and the behaviour would drift from the server measurements.

## 2. Sizes

Model files measured read-only in `/workspace/vision-voice/models/kws/sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20/`:

| file | raw | gzip -9 |
|---|---|---|
| `encoder-epoch-13-avg-2-chunk-16-left-64.int8.onnx` | 4.60 MB | 3.35 MB |
| `decoder-epoch-13-avg-2-chunk-16-left-64.onnx` (no int8 variant) | 0.76 MB | 0.71 MB |
| `joiner-epoch-13-avg-2-chunk-16-left-64.int8.onnx` | 0.09 MB | 0.07 MB |
| `tokens.txt` | 0.002 MB | 0.001 MB |
| **model total (int8, as on the server)** | **5.45 MB** | **4.12 MB** |
| for comparison, the fp32 encoder + joiner | 12.0 + 0.34 MB | |
| `en.phone` (tokenizer lexicon, **not** shipped: tokenizing stays on the server) | 3.33 MB | 0.85 MB |

**WASM size.** This is an estimate, because no KWS build is published. As a proxy I took the prebuilt
`sherpa-onnx-wasm-simd-v2.0.4-vad` package (3.6 MB download, unpacked only to measure it):
`sherpa-onnx-wasm-main-vad.wasm` is **12.95 MB raw and 3.52 MB gzip**, with an 83 KB JS glue file. The KWS build
links the same onnxruntime static library plus the online transducer and keyword search code, so expect **about
13 to 14 MB raw and about 3.5 to 4 MB gzip.**

**Download for the page:** about 19 MB raw, or about 7.5 to 8 MB with gzip, once per version.
- Today the server sends `FileResponse` without compression, with `Cache-Control: no-cache`, so it revalidates
  through ETag and 304. Serve `static/kws/*` precompressed (`.gz` next to the file, with `Content-Encoding: gzip`)
  or add compression for these routes; otherwise the first load transfers about 19 MB.
- Download the files only after the user turns on "Wake word on this device", never on the login page.
- A service worker (B5a) can later make this work offline.
- For comparison, `static/vendor/` (VAD) already ships 17 MB.

**Does `static/vendor/` already contain anything usable?** Only indirectly. It holds onnxruntime-web 1.x
(`ort-wasm-simd-threaded.{mjs,wasm}`, `ort.wasm.min.js`), the Silero VAD model and the vad-web bundles. These
are useful only for the not-recommended fallback above. The sherpa KWS WASM links its own onnxruntime, so the two
runtimes would sit side by side (about 13 + 15 MB) unless the VAD is ever moved to sherpa too. There is no fbank or
keyword-search code in `static/`.

## 3. CPU expectations

These are estimates and must be measured during implementation.

- **Server today (native x86, 1 thread, int8):** real-time factor 0.027, so a 100 ms frame takes about 3 ms.
- **WASM SIMD, single thread** typically runs 1.5 to 3 times slower than native for these small conv and attention
  models. onnxruntime's int8 kernels are less tuned in WASM, so the fp32 encoder may be as fast or faster there.
  Measure both.
- **Desktop (recent x86 or Apple M):** expect a real-time factor of 0.04 to 0.08, which is 4 to 8% of one core
  while the spotter runs (only while the assistant is busy).
- **Mid-range Android (Cortex-A76/A78 class):** expect 0.1 to 0.25, which is 10 to 25% of one core. With
  `chunk 8` the work per frame stays the same but latency is lower.
- **Recent iPhone (A15 and later):** roughly the same as a desktop.
- Battery cost on phones comes mostly from keeping the microphone and the page awake, not from the model.
- **How to measure:** a Playwright Chromium run with `--use-file-for-fake-audio-capture` (synthesized clips),
  timing `decode` in the worker. Phone emulation uses CDP `Emulation.setCPUThrottlingRate` at 4x and 6x. A real
  Android and iPhone check is done by the user.

## 4. iOS Safari and background limits

Today's server path has the same limits.

- On iOS, a page that is hidden (another app, another tab, screen locked) has its JS timers frozen and its
  `AudioContext` suspended. The microphone track is muted or ended. **No wake word is possible in the background,
  either in the browser or through the server path,** because both need the page to capture the microphone.
- After the page comes back, the `AudioContext` has to be resumed, often only after a user gesture, and
  `getUserMedia` may need to be called again. `wake-browser.js` must detect `ctx.state !== "running"` or a track
  `ended` and show the existing "tap to resume" state.
- YouTube playback in mobile Safari also stops in the background, so the main use case (interrupting music) is
  foreground-only on iOS anyway.
- **Android Chrome** keeps an audio-capturing tab running in the background more reliably, but not with the
  screen off on every device. The Electron desktop app (0.2.x) is not throttled.
- **UX text (honest):** "Listens for the wake word only while this page is open and visible. On iPhone, keep the
  screen on."

## 5. Privacy

- While the local spotter is active, **no audio leaves the device.** The `/api/wake` WebSocket is not opened and
  `static/wake.js` (the server path) is not started.
- Only text goes to the server:
  - the phrase list, for tokenizing (a new small endpoint, see below);
  - optionally a content-free counter on detection (A4: "wake detected, local"), with no audio, no timings per
    utterance and no transcript.
- Audio is processed in memory in 100 ms frames and dropped, and the Emscripten heap holds only the stream state.
  This is the same rule as the server (`STREAM_MAX_S`, rebuild after 300 s).
- **Attack surface:** this removes the L2 item in plan 02 (an audio WebSocket) for users who choose the local
  spotter. The tokenize endpoint is text-only, authenticated and length-limited (5 phrases of 30 characters, as
  `validate_phrases` allows).

## 6. Integration design

```
mic (existing getUserMedia stream, echoCancellation on)
  -> AudioWorklet (reuse static/wake-worklet.js: 16 kHz mono int16 frames, ~100 ms)
  -> postMessage(Int16Array -> Float32 /32768) -> Web Worker static/kws/kws-worker.js
       loads sherpa-onnx-wasm-kws-main.{js,wasm,data} + sherpa-onnx-kws.js
       stream = CreateKeywordStreamWithKeywords(spotter, keywordString)
       acceptWaveform / while isReady: decode; getResult -> reset on hit
  -> postMessage({type:"wake", id:"k0"}) -> wake-browser.js -> onWake(phrase)
```

- **`static/wake-browser.js` (new):** exposes the same interface as `VVWake.create({getStream, onWake, onError,
  onReady})` with `start(phrases)`, `stop()` and `active` (plus an optional `setBusy(b)`; the server path currently always starts with `busy: true`). `app.js` then picks one of the two with a
  single line. The Emscripten module runs in a dedicated Worker, not inside the AudioWorklet: that scope has no
  `fetch`, and a big WASM there would risk audio glitches. Worker scripts are `'self'` under the current CSP
  (`worker-src` falls back to `script-src 'self' 'wasm-unsafe-eval'`), and the `.data` fetch is covered by
  `connect-src 'self'`.
- **Tokenizing stays on the server**, so `en.phone` and the Melo lexicon are not shipped. New route
  `POST /api/wake/keywords {phrases, busy}` returns `{"keywords":"HH EY1 JH AA1 R V AH0 S :1 #0.3 @k0/…","names":[…]}`.
  It is built by the same code as `WakeSession._build` (refactor it into a pure `vv.wake.keyword_string(phrases,
  busy)`), so the thresholds (`wake_threshold` 0.2, `wake_threshold_busy` 0.3, `wake_keywords_score` 1.0) and the
  "Hey ..." without "Hey" lines are identical by construction. The response is cacheable per phrase list. A busy
  change rebuilds the stream, as on the server.
- **Setting "Wake word on this device"** (`wakeLocal` in `core.js` settings, a checkbox in the panel's hands-free
  group, applied through a handoff to the settings-panel owner):
  - Default: **off (opt-in)**, decided 2026-12-12; when switched on, used only if `WebAssembly` and `AudioWorklet`
    are present and the files load.
  - **Fallback to the server path,** automatically and with one system line: when the WASM or `.data` fails to
    load, the worker throws, or init takes more than 10 s. A failure is remembered for the session.
  - When the setting is off, today's server path is used unchanged.
- **Same trigger as today:** the local spotter runs only while `wakeShouldListen` is true (busy state). The same
  `onWake` handles ducking and stopping speech. A later option could keep it running while idle, which is
  possible locally because no audio leaves the device, but that is a separate product decision.
- **Files (S9 ownership):**
  - `static/kws/` (vendored build, `kws-worker.js`, `LICENSES.md`)
  - `static/wake-browser.js`
  - the server route and `VENDOR_STATIC`-style allow-list entries for `static/kws/*` with `application/wasm`, via
    handoff if `vv/server.py` belongs to another session
  - tests

### Tests planned

- **Python:** `keyword_string()` gives the same output as the current `_build`, plus endpoint auth and validation.
- **JS** (`node --test`):
  - the state switching in `wake-browser.js`
  - the fallback decision
  - a worker message protocol test with a fake WASM module
- **Playwright:** Chromium with fake audio capture from synthesized clips (EN and ZH wake words, normal speech,
  music; the same generator as `scripts/wake_measure.py`). Expected results:
  - detection on wake clips;
  - none on non-wake clips;
  - no `/api/wake` WebSocket opened while the local spotter is active (asserted through the network log).
- **CPU:** worker `decode` timing at 1x, 4x and 6x CPU throttling, written to `docs/wake_word_measurements.json`.

## 7. Effort estimate

| step | hours |
|---|---|
| emsdk setup (option A) or CI workflow (B), CMake patch (export, memory, our model), first build | 2–4 |
| `kws-worker.js` + `wake-browser.js` + fallback + busy switching | 5–6 |
| `/api/wake/keywords` + `keyword_string()` refactor + static routes, gzip | 2–3 |
| setting + panel handoff + UX text (iOS limits) | 1–2 |
| tests (Python, node, Playwright with fake audio) | 4–5 |
| CPU measurements (desktop, throttled phone emulation), docs | 2–3 |
| **total** | **~18–24 h (2.5–3 days)** |
| real-device iPhone + Android check, threshold re-check (user + 1–2 h) | extra |

The B2 estimate of 4 to 6 days includes that device check and the tuning round, so it still holds as an upper
bound.

## 8. Open questions for you

1. **The toolchain.** May I install emsdk 4.0.23 on the dev pod's `/workspace` (option A: about 356 MB download,
   about 1.2 to 1.5 GB on disk)? Or should the build run in GitHub Actions (option B)?
2. **The default.** Decided 2026-12-12: "Wake word on this device" is opt-in (off by default).
3. **Idle listening.** Should the local spotter also listen while idle (true hands-free without the VAD), or only
   while busy, as the server path does today?

## Sources

- sherpa-onnx repository, `build-wasm-simd-kws.sh`, `wasm/kws/{CMakeLists.txt,sherpa-onnx-kws.js,assets/README.md}`,
  `wasm/nodejs/CMakeLists.txt`, `sherpa-onnx/c-api/c-api.h` (master, 2026-12-12): https://github.com/k2-fsa/sherpa-onnx
- Release asset metadata (GitHub API, releases v1.10.36–v2.0.4, `js-vad`, `kws-models`):
  https://api.github.com/repos/k2-fsa/sherpa-onnx/releases. The `kws-models` tag lists
  `sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20.tar.bz2` at 32.89 MB.
- WASM docs index (no KWS Space listed): https://k2-fsa.github.io/sherpa/onnx/wasm/index.html
- emsdk 4.0.23 Linux binaries: `emscripten-releases-tags.json` hash `aaa43392…`, HEAD of `wasm-binaries.tar.xz`
  returned `content-length: 356114228`.
