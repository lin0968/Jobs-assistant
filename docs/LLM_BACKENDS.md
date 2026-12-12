# LLM backends

The app can answer with the built-in Qwen3.5-2B (default) or with any OpenAI-compatible server, for example a
large Qwen3.5 model on a rented GPU. This page covers the switch, a test setup with Qwen3.5-122B-A10B, how to
compare the two blind, and what it costs. Items marked **to verify** must be checked before use.

## 1. Backends overview

| Backend | `VV_LLM_BACKEND` | Where the model runs |
|---|---|---|
| local (default) | `local` or unset | Qwen3.5-2B in-process via vLLM on the app's GPU. Behaviour unchanged. |
| openai | `openai` | Remote OpenAI-compatible `/v1/chat/completions` endpoint (e.g. vLLM `serve`). |

Environment variables (in `runpod.env` or the shell; never in git):

| Variable | Meaning |
|---|---|
| `VV_LLM_BACKEND` | `local` (default) or `openai` |
| `VV_LLM_BASE_URL` | Base URL incl. `/v1`, e.g. `https://<POD_ID>-8000.proxy.runpod.net/v1` |
| `VV_LLM_API_KEY_FILE` | Path of a file holding the API key on one line, e.g. `/path/outside/repo/llm_api_key` (placeholder). The user creates it outside the repo, `chmod 600`. Optional (empty = no key; only acceptable for a server on localhost). |
| `VV_LLM_MODEL` | Model name sent to the server (`--served-model-name`); empty = first model the server lists |
| `VV_LLM_TIMEOUT_S` | Request timeout, default 120 |

Behaviour with `VV_LLM_BACKEND=openai`:
- The local Qwen3.5-2B is **not loaded**: about 6 GB GPU memory is freed on the serving pod (ASR, TTS and wake
  word still run locally).
- Images (current frame/photo, resized to `VV_IMAGE_MAX_SIDE`) are sent inline as base64 `data:image/...` URLs.
- Replies are streamed over SSE (`"stream": true`), so first-token latency and spoken output work as before.
- Thinking is disabled per request via `"chat_template_kwargs": {"enable_thinking": false}`.
- The same system prompt, language hint and history are used as for the local model.

## 2. Qwen3.5-122B-A10B (GPTQ-Int4) with vLLM on a rented GPU

**Ask before download:** the weights are roughly 65–70 GB (CLAUDE.md: ask before any download over 1 GB and
before long GPU runs).

GPU options (one of):
- 1x H100 80GB, 1x H200 141GB, or 1x RTX PRO 6000 96GB;
- 2x L40S 48GB or 2x RTX A6000 48GB with `--tensor-parallel-size 2`.

Use a network volume (or a large volume disk) so the download survives a pod restart. Put the HF cache on it.

Model repo: `Qwen/Qwen3.5-122B-A10B-GPTQ-Int4` (**to verify**: exact repo name and that vLLM supports this
quantisation for this architecture in the installed version).

API key: generate it on the GPU pod into a file outside any repo, e.g.
`umask 077; head -c 32 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' > /path/outside/repo/llm_api_key`. Copy the
same key to the app side into the file named by `VV_LLM_API_KEY_FILE`. Never paste it into git, docs or logs.

Example (flag syntax depends on the vLLM version, **to verify** – especially `--limit-mm-per-prompt`, which
older versions take as `image=1`):

```bash
export HF_HOME=/workspace/hf-cache
export VLLM_API_KEY="$(cat /path/outside/repo/llm_api_key)"   # vLLM reads the key from this env var
vllm serve Qwen/Qwen3.5-122B-A10B-GPTQ-Int4 \
  --served-model-name qwen3.5-122b \
  --max-model-len 16384 \
  --gpu-memory-utilization 0.92 \
  --limit-mm-per-prompt '{"image":1}' \
  --host 0.0.0.0 --port 8000
#  add --tensor-parallel-size 2 on 2x 48 GB GPUs
#  request logging: keep it off (the default in recent versions; older ones: --disable-log-requests)
```

Expose only HTTP port 8000 on the pod. The RunPod HTTPS proxy URL is then
`https://<POD_ID>-8000.proxy.runpod.net/v1` (this is `VV_LLM_BASE_URL`).

Smoke test (key read from the file, not typed):

```bash
curl -s https://<POD_ID>-8000.proxy.runpod.net/v1/models \
  -H "Authorization: Bearer $(cat /path/outside/repo/llm_api_key)"
curl -s https://<POD_ID>-8000.proxy.runpod.net/v1/chat/completions \
  -H "Authorization: Bearer $(cat /path/outside/repo/llm_api_key)" -H 'Content-Type: application/json' \
  -d '{"model":"qwen3.5-122b","messages":[{"role":"user","content":"Say hi in Traditional Chinese."}],
       "max_tokens":32,"chat_template_kwargs":{"enable_thinking":false}}'
```

A request without the key must return 401.

### Point a scratch instance at it

Per the CLAUDE.md testing rule, never switch the live service for a test. Run a scratch instance on port 7871
with reduced memory settings and a temporary users file:

```bash
TMP=$(mktemp -d)
printf '%s' '<test-password>' | VV_USERS_FILE="$TMP/users.json" .venv/bin/python -I scripts/users_cli.py set tester
VV_USERS_FILE="$TMP/users.json" VV_BIND=127.0.0.1 VV_PORT=7871 VV_TRUST_PROXY=0 \
VV_PROFILE=small \
VV_LLM_BACKEND=openai VV_LLM_BASE_URL=https://<POD_ID>-8000.proxy.runpod.net/v1 \
VV_LLM_API_KEY_FILE=/path/outside/repo/llm_api_key VV_LLM_MODEL=qwen3.5-122b \
  .venv/bin/python -m vv.server
```

(With `VV_LLM_BACKEND=openai` no local LLM memory is needed; keep the other reduced-memory variables from
`scripts/selftest.sh` / the `small` profile.) Delete `$TMP` afterwards.

## 3. Comparing backends: scripts/eval_llm.py

Prompt set: `eval/prompts_v1.jsonl` (50 items: 國語, English, 台語 transcripts, synthetic images, music intents
including two non-music lookalikes). Images are drawn by the script; nothing personal is used.

```bash
# local 2B (stop the app or use a scratch GPU budget first)
VV_LLM_BACKEND=local .venv/bin/python scripts/eval_llm.py --out eval/runs/local_2b
# remote 122B
VV_LLM_BACKEND=openai VV_LLM_BASE_URL=https://<POD_ID>-8000.proxy.runpod.net/v1 \
VV_LLM_API_KEY_FILE=/path/outside/repo/llm_api_key VV_LLM_MODEL=qwen3.5-122b \
  .venv/bin/python scripts/eval_llm.py --out eval/runs/remote_122b
# one blind sheet with both runs mixed
.venv/bin/python scripts/eval_llm.py --merge-blind eval/runs/local_2b eval/runs/remote_122b \
  --out eval/runs/blind_2b_vs_122b --seed 42
```

Each run dir has `answers.jsonl`, `summary.json` (backend, base URL, model, counts, median/p90 first-token and
total time), `images/`, `blind.csv` and `key_map.json`. Options: `--limit N`, `--ids zh-01 img-03`, `--seed`.

The rater fills `rating` (e.g. 1–5) and `comment` in `blind.csv` without seeing `key_map.json`; un-blind
afterwards by joining on `key`.

What to measure:
- **Quality**: blind ratings per category (zh, en, 台語, image, music intent accuracy as JSON correctness).
- **Latency**: first-token time over the network (median/p90 from `summary.json`) vs local; the spoken reply
  starts at the first sentence, so first-token time matters most.
- **Cost**: GPU price per hour (below) vs the quality gain.

## 4. Cost estimate

All prices **to verify (Dec 2026)**; RunPod on-demand, per GPU-hour, plus storage.

| Option | GPU | ~ $/h |
|---|---|---|
| A | 1x H100 80GB | 2–3 |
| B | 1x H200 141GB | 3.5–4 |
| C | 1x RTX PRO 6000 96GB | 1.8–2.5 |
| D | 2x L40S 48GB (TP 2) | 1.7–2 |

- **One-day test**: ~4–8 h including the download (~30–60 min) → about **$10–30**, plus network volume storage
  for the ~70 GB weights while kept (delete the volume afterwards if not needed).
- **Always-on**: ~730 h/month x rate → about **$1,500–2,000+ per month** for options C/D, more for A/B.
- **Middle ground**: a mid-size Qwen3.5 dense model on a 24–48 GB GPU through the same switch
  (`VV_LLM_BACKEND=openai`); same eval script, much lower hourly cost (model choice **to verify**).

## 5. Security and privacy

- The endpoint must require an API key (`VLLM_API_KEY` / `--api-key`), and be reached over HTTPS only (RunPod
  proxy URL). Never expose a vLLM port without a key, not even briefly.
- The key lives only in a file outside the repo (0600) and in the server's environment; never in git, docs,
  shell history or logs. Use placeholders in examples.
- With the openai backend, prompts, conversation history and camera images **leave the serving pod** and go to
  the remote GPU pod. Our app still stores no images or audio by default; the remote vLLM must run with request
  logging disabled (default in recent vLLM; older: `--disable-log-requests`) and nothing else stored there.
- Tell users which backend is in use if real users' data goes to the remote pod.
- **Stop or terminate the GPU pod after the test** (and remove the network volume if no longer needed) – an
  idle H100 still bills by the hour.
