# Spanish and Hindi

## What works (fake-model tests; real-model check pending)
- **ASR**: Whisper large-v3-turbo transcribes es and hi. Manual choices "es"/"hi"; automatic detection picks them
  only when Whisper's probability reaches `VV_LANG_EXTRA_MIN` (0.5) and beats English and Chinese. The zh/en rule
  is unchanged. `VV_LANG_AUTO_EXTRA=""` turns auto es/hi off (default "es,hi").
- **Reply**: `vv/llm.py reply_language_instruction()` (the single place for reply-language text) asks for Spanish,
  or Hindi in Devanagari.
- **Voice**: the installed `models/tts/kokoro-multi-lang-v1_1` is Kokoro **v1.1-zh** (README: hexgrad/Kokoro-82M-v1.1-zh).
  Its voices.bin is 53,790,720 bytes = 103 speakers × 510×256 float32: 3 English (af_maple, af_sol, bf_vale) and
  100 Chinese. It has **no Spanish or Hindi voice**. `vits-melo-tts-zh_en` is zh/en only. The espeak-ng-data folder
  has es_dict/hi_dict, but those are phonemizer dictionaries, not voices. So es/hi replies are **text-only**
  (tts.synth returns no samples, `can_speak()` is False).
  Option, not downloaded: sherpa-onnx `kokoro-multi-lang-v1_0` (Kokoro-82M v1.0, Apache-2.0, 53 speakers, including
  ef_dora/em_alex/em_santa (es) and hf_alpha/hf_beta/hm_omega/hm_psi (hi)). The archive is a few hundred MB, so it needs
  the user's OK. With it in `models/tts/kokoro-multi-lang-v1_0`, set `VV_TTS_ES_VOICE` / `VV_TTS_HI_VOICE` to the
  speaker ids. Verify the ids against the model's voice list, and check whether the Kokoro `lang` setting
  ("es"/"hi") must be set per language.
- **UI**: English / 繁體中文 / Español / हिन्दी. Every string in static/i18n.js has es and hi. The font stack includes
  Noto Sans Devanagari, Nirmala UI, Kohinoor Devanagari and Mangal.
- **Music**: Spanish "pon / ponme / reproduce / quiero escuchar X" and Hindi "X चलाओ / बजाओ / सुनाओ / लगाओ (with a
  music word) / चला दो / प्ले करो", plus "मुझे X सुनना है". Blocklists cover "pon la mesa", "ponme una alarma",
  "पंखा चलाओ", "ताली बजाओ" and "कहानी सुनाओ". Playback controls (next/stop) remain English/Chinese only.

## Wake word options for es/hi (not implemented)
The current KWS model (sherpa-onnx zipformer zh-en 3M) only knows Chinese and English tokens/phones, so Spanish or
Hindi wake phrases cannot be added as keywords. The English "Hey Jarvis" still works for Spanish and Hindi speakers.
Options:
- (a) Keep a language-neutral English wake word, which is the simplest.
- (b) Use a multilingual open-vocabulary KWS. sherpa-onnx has only zh/en/ja-type KWS models today, so a custom
  phrase such as "Oye asistente" or "सुनो जार्विस" would need a fine-tuned zipformer KWS, or the openWakeWord
  approach (synthetic-data training per phrase, Apache-2.0 code; check the model licence).
- (c) Server-side fallback: run Whisper on short VAD segments and match the phrase text. This is accurate but
  costs GPU time and latency.

## Real-model check list (for the user to approve; GPU lock, scratch instance on 7881, not run)
1. Say "¿Qué ves en la foto?" with Auto: the transcript language is es, and the reply is in Spanish and shown as text only.
2. Say "यह क्या है?" with Auto: the transcript language is hi, and the reply is in Hindi in Devanagari, not romanised.
3. Manual "es"/"hi" with short phrases (1–2 words), which is where auto-detection is weakest.
4. Regression: 3 Mandarin and 3 English clips with Auto still give zh/en (scripts/selftest.sh --quick).
5. Spanish phrases with Hindi selected, and the reverse: check that the transcript is still usable.
6. Watch for false es/hi detections on accented English. If they occur, raise VV_LANG_EXTRA_MIN to 0.7.
