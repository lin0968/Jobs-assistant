# Handoff from K3-voice (voiceprint for Kids mode, optional, off by default)

Code: `vv/kids/voiceprint.py`, `tests/test_kids_voiceprint.py`, entry `voiceprint` in `scripts/download_models.py` (not in the
default set). Without the model file the feature is simply not offered (`available` is False, `match()` returns None).

## For THIRD_PARTY_LICENSES.md (please merge this section)

## 3D-Speaker CAM++ zh+en (optional, Kids mode): 3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx

- Use: voiceprint that can switch into Kids mode (`vv/kids/voiceprint.py`), CPU; not in the default download
  (`download_models.py voiceprint`).
- License: Apache-2.0 (checked 2026-12-16: model card `iic/speech_campplus_sv_zh_en_16k-common_advanced` on ModelScope, licence field
  "Apache License 2.0", and the LICENSE file of https://github.com/modelscope/3D-Speaker). By Alibaba / 3D-Speaker, trained on Chinese and English speakers.
- Source: https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx
  (ONNX export by sherpa-onnx; the tag is spelled like this).
- sha256 `53cab20ba8f2eb2f6e2d89ecc18e88ef3222169b61b4419cbc13666744a4574b`, 28281165 bytes (same value in the release's checksum.txt).

## Install
`VV_MODELS_DIR=<models> python scripts/download_models.py voiceprint` writes `<models>/voiceprint/<file>`. Done so far only for
`/workspace/vv-kids-data/models`; nothing was written to the live models folder. The running app sees a new file without a restart.

## Use
```python
vp = VoicePrints(CONFIG.models_dir)          # one per process; loads on first use (0.2-0.3 s), thread-safe
vp.available                                 # file check only
vp.enroll([pcm, pcm, pcm])                   # 16 kHz mono float32 or int16 -> unit vector (192,), or EnrollError (a ValueError):
                                             #   str(e) bilingual, e.code clips|short|different|unavailable, e.clip = clip to repeat
vp.match(pcm, {profile_id: vector})          # (profile_id, score) or None; lists or arrays; about 40 ms for 3 s of speech, 1 thread
```
Suggestions for the wiring:
- **Pause after leaving.** When a parent leaves with the PIN while the child keeps talking, the child's next sentence locks the tablet
  again. Skip `match()` for about 10 minutes after `on_leave` in that session.
- Record the three clips on the tablet the child uses, in the usual room (see "other microphone" below).

## How the limits were chosen (2026-12-16)
Real voices: speechocean762 (OpenSLR 101, CC BY 4.0; English sentences by Mandarin speakers, 16 kHz). 79 children aged 6-10 enrolled with
3 clips each, 660 other clips of the same children, 128 adults with 1000 clips = 79,000 adult-against-child trials. "Tablet" = the same
clips with a small room, noise at 15 dB and a random microphone colour. The corpus was used for this measurement only and is not in the repo.

| threshold | child missed, clean | adult accepted, clean | child missed, tablet | adult accepted, tablet |
|---|---|---|---|---|
| 0.50 | 0.6 % | 0.071 % | 2.6 % | 0.590 % |
| 0.55 | 0.9 % | 0.018 % | 5.2 % | 0.186 % |
| 0.60 | 3.6 % | 0.004 % | 14.8 % | 0.024 % |
| **0.62** | **6.7 %** | **0.001 % (1)** | **19.8 %** | **0.010 % (8)** |
| 0.65 | 14.1 % | 0 | 27.6 % | 0.001 % (1) |

- Chosen: 0.62. Being locked in Kids mode by mistake is worse for an adult than a child having to say it again. In the tablet condition
  7 of 10,112 adult-child pairs were ever confused. Expect this per family, not per sentence: most families never see it, an unlucky
  adult sees it again and again (then delete the voiceprint). Two sentences in a row are missed in 2 % (clean) to 6 % (tablet).
- **Other microphone**: enrolled with clean clips but spoken in the tablet condition, 59 % of the child's sentences are missed.
- Short sentences: from 1.0 s of loud speech (about 1.2 s in all; "We call it bear"). Between 1.0 and 1.4 s the child is missed in 22 %
  (clean), and none of 14,615 adult trials was accepted. 「畫一隻貓」 alone is usually too short, then nothing happens.
- Another child who is not enrolled is taken for the enrolled one in 0.8 % (clean) to 1.5 % (tablet) of the sentences.
- Margin 0.08 between two enrolled children of the same sex and similar age: the wrong child in 0.04 % (clean) and 0.02 % (tablet) of
  the sentences, instead of 0.16 % and 0.30 % without a margin. It costs at most 1 point of recognition.
- Clips must agree by 0.40: refuses 2 % (clean) to 8 % (tablet) of honest recordings and over 99 % of sets with one adult clip in them,
  but 10-12 % of sets with one clip of a similar child pass. The parent must make sure that only this child speaks.

Synthetic voices (Kokoro v1.1, for Chinese): 16 child-like voices (women's voices, pitch and formants up by 20-40 %) enrolled with three
Chinese clips, 41 adult voices. At 0.62 none of the 64 own sentences (Chinese and English) was missed. Adults were accepted in 3 of 2,624
trials (0.11 %), all three from one woman's voice against one child voice that was raised by only 20 %. The unshifted voice of the same
speaker (a stand-in for a parent with the same timbre): 0 of 64, highest score 0.56.

Enrolment goes through `static/wake-worklet.js` (simple downsampling), turns through another path: cosine 0.97-0.98 between the two, harmless.

## What this does not show
- No child under 6 was measured, and no Chinese sentence by a real child. The synthetic children are shifted adult voices, not children.
- Own clips of one child come from one recording session. Another day, a cold, shouting, whispering or singing will be missed more often.
- Mother and daughter or siblings are more alike than strangers; real families were not measured.
- So: **test with the real child on the real tablet** before relying on it. The parent can always start Kids mode by hand.

## Tests
`pytest tests/test_kids_voiceprint.py`: a fake embedding, no model needed. The real-model test runs when `VV_MODELS_DIR` holds both
`voiceprint/` and `tts/kokoro-multi-lang-v1_1/`, else it is skipped.
