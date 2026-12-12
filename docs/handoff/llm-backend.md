# Handoff: llm-backend (S8)

## 1. vv/pipeline.py (applied on this branch, 2 lines; not an S8-owned file)
What: `Assistant.__init__` builds the LLM through the backend factory instead of `VisionLLM` directly.
Why: with `VV_LLM_BACKEND=openai` the local Qwen3.5-2B must not be loaded (saves ~6 GB GPU).
```diff
-from .llm import Turn, VisionLLM
+from .llm import Turn, make_llm
...
-        self.llm = VisionLLM(cfg)
+        self.llm = make_llm(cfg)  # local vLLM or a remote OpenAI-compatible server
```
If another branch touches these lines, keep `make_llm(cfg)`.

## 2. vv/llm.py: reply-language instruction for S6 (lang-es-hi)
The system prompt is now built in ONE function, `build_system(language)` in vv/llm.py, used by both the local
`VisionLLM.build_prompt` and `vv/llm_openai.py`. When merging S6: put S6's new language hints
(LANGUAGE_HINT entries / changed instruction text) into `build_system` / `LANGUAGE_HINT`, and resolve the
conflict in `VisionLLM.build_prompt` as `system = build_system(language)` (S6's expression moves into
`build_system`). tests/test_llm_openai.py checks that both backends use the same text.

## 3. Defaults
`VV_LLM_BACKEND` defaults to `local`; the default and small profiles are unchanged.
