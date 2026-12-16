# Third-party licenses (wake word)

Models are downloaded by `scripts/download_models.py` into `models/` (not in git). Python packages are pinned in
`requirements.lock.txt` and carry their own licenses.

## sherpa-onnx KWS model: sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20

- Use: server-side wake-word spotting (`vv/wake.py`), CPU.
- License: Apache-2.0 (k2-fsa / Next-gen Kaldi).
- Source: https://github.com/k2-fsa/sherpa-onnx/releases/download/kws-models/sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20.tar.bz2
- Revision: release tag `kws-models`, model dated 2025-12-20 (epoch-13-avg-2, chunk-16/chunk-8, left-64).
- sha256 `68447f4fbc67e70eee3a93961f36e81e98f47aef73ce7e7ca00885c6cd3616a6`, 32885699 bytes.
- Includes `tokens.txt` and `en.phone` (English phone lexicon), used by `vv/wake.tokenize`.

## sherpa-onnx (Python package `sherpa_onnx`)

- Use: keyword spotting, speech synthesis (MeloTTS, Kokoro).
- License: Apache-2.0. Source: https://github.com/k2-fsa/sherpa-onnx

## MeloTTS zh_en lexicon (already a project model)

- `models/tts/vits-melo-tts-zh_en/lexicon.txt` (MIT, MeloTTS by MyShell.ai, sherpa-onnx export) is also read
  by `vv/wake.tokenize` to look up the pinyin of Chinese characters for wake phrases.

## Kokoro v1.0 multi-lang (optional, Spanish/Hindi speakers): kokoro-multi-lang-v1_0

- Use: optional es/hi reply voices (`vv/tts.py`, CPU); not in the default download (`download_models.py tts-ml`)
  and not active by default (VV_TTS_ES_VOICE / VV_TTS_HI_VOICE = -1, see docs/LANGUAGES_ES_HI.md).
- License: Apache-2.0 for the model weights and the voice embeddings (hexgrad/Kokoro-82M, HF licence field
  `apache-2.0`; the voices are part of that repo); the sherpa-onnx export ships the Apache-2.0 LICENSE file.
- Source: https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/kokoro-multi-lang-v1_0.tar.bz2
- Revision: release tag `tts-models`; Kokoro-82M v1.0, 54 speakers (id 53 em_santa added by the export).
- sha256 `60703707bc05ccd48d60e1eb723f38b07d6e474795a0b6a588d7220400e0f7a4`, 349886476 bytes.

## Collabora Online Development Edition (optional, office feature)
- License: MPL-2.0 (Collabora Online and the LibreOffice-based core; bundled parts have their own licences, see
  `/usr/share/coolwsd/collabora-online-sbom.spdx.json` after installation). Not in this repository.
- Source: https://pkgs.collaboraoffice.com/repos/CollaboraOnline/CODE-deb (signed apt repository), version 26.04.6, installed by
  `scripts/install_collabora.sh`.

## 3D-Speaker CAM++ zh+en (optional, Kids mode): 3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx

- Use: voiceprint that can switch into Kids mode (`vv/kids/voiceprint.py`), CPU; not in the default download
  (`download_models.py voiceprint`).
- License: Apache-2.0 (checked 2026-12-16: model card `iic/speech_campplus_sv_zh_en_16k-common_advanced` on ModelScope, licence field
  "Apache License 2.0", and the LICENSE file of https://github.com/modelscope/3D-Speaker). By Alibaba / 3D-Speaker, trained on Chinese and English speakers.
- Source: https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx
  (ONNX export by sherpa-onnx; the tag is spelled like this).
- sha256 `53cab20ba8f2eb2f6e2d89ecc18e88ef3222169b61b4419cbc13666744a4574b`, 28281165 bytes (same value in the release's checksum.txt).

## Quick, Draw! Dataset (drawings of the drawing pad)
- Attribution: "The Quick, Draw! Dataset" by Google, https://github.com/googlecreativelab/quickdraw-dataset
- License: CC BY 4.0, https://creativecommons.org/licenses/by/4.0/ (README and LICENSE checked 2026-12-16).
- Changes: a hand-checked selection of about 20 drawings in each of 318 categories; the simplified strokes are repacked, not redrawn.
