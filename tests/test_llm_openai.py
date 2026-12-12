"""OpenAI-compatible LLM backend against a fake server (stdlib http.server on port 7885, S8 range)."""
from __future__ import annotations

import asyncio
import base64
import dataclasses
import io
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from vv import llm as vv_llm  # noqa: E402
from vv.config import CONFIG, Config  # noqa: E402
from vv.llm import Turn, VisionLLM, build_system, make_llm  # noqa: E402
from vv.llm_openai import LLMBackendError, OpenAICompatLLM  # noqa: E402

PORT = 7885
KEY = "test-key-not-a-secret"


class FakeOpenAI(BaseHTTPRequestHandler):
    requests: list[dict] = []
    reply_pieces = ["Hello", " there", "。"]
    status = 200

    def log_message(self, *a):  # keep test output quiet
        pass

    def _auth_ok(self) -> bool:
        return self.headers.get("Authorization") == f"Bearer {KEY}"

    def do_GET(self):
        if self.path != "/v1/models" or not self._auth_ok():
            self.send_response(401 if self.path == "/v1/models" else 404)
            self.end_headers()
            return
        body = json.dumps({"object": "list", "data": [{"id": "fake-122b", "object": "model"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        n = int(self.headers.get("Content-Length", "0"))
        req = json.loads(self.rfile.read(n))
        FakeOpenAI.requests.append({"path": self.path, "auth": self.headers.get("Authorization"), "body": req})
        if not self._auth_ok():
            self.send_response(401)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if FakeOpenAI.status != 200:
            self.send_response(FakeOpenAI.status)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        assert req["stream"] is True
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        # a role-only first chunk and a reasoning chunk, as vLLM may send; both carry no content
        events = [{"choices": [{"index": 0, "delta": {"role": "assistant"}}]},
                  {"choices": [{"index": 0, "delta": {"reasoning_content": "hmm"}}]}]
        events += [{"choices": [{"index": 0, "delta": {"content": p}}]} for p in FakeOpenAI.reply_pieces]
        events.append({"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]})
        for ev in events:
            self.wfile.write(f"data: {json.dumps(ev, ensure_ascii=False)}\n\n".encode())
            self.wfile.flush()
        self.wfile.write(b"data: [DONE]\n\n")


@pytest.fixture(scope="module")
def server():
    try:
        httpd = ThreadingHTTPServer(("127.0.0.1", PORT), FakeOpenAI)
    except OSError:  # S8 range is 7885-7886; the other one if a parallel run holds the first
        httpd = ThreadingHTTPServer(("127.0.0.1", PORT + 1), FakeOpenAI)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}/v1"
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture
def key_file(tmp_path):
    p = tmp_path / "llm_key"
    p.write_text(KEY + "\n")
    return str(p)


@pytest.fixture(autouse=True)
def reset_fake():
    FakeOpenAI.requests = []
    FakeOpenAI.reply_pieces = ["Hello", " there", "。"]
    FakeOpenAI.status = 200


def cfg_for(server, key_file, **kw) -> Config:
    return dataclasses.replace(CONFIG, llm_backend="openai", llm_base_url=server, llm_api_key_file=key_file, **kw)


def run(coro):
    return asyncio.run(coro)


def test_default_backend_is_local_and_unchanged():
    assert isinstance(make_llm(dataclasses.replace(CONFIG, llm_backend="local")), VisionLLM)
    with pytest.raises(ValueError):
        make_llm(dataclasses.replace(CONFIG, llm_backend="bogus"))


def test_openai_backend_does_not_load_local_model(monkeypatch, server, key_file):
    def boom(self):
        raise AssertionError("local model must not load")
    monkeypatch.setattr(VisionLLM, "start", boom)
    from vv.pipeline import Assistant
    a = Assistant(cfg_for(server, key_file))
    assert isinstance(a.llm, OpenAICompatLLM)
    a.llm.start()  # no vLLM import, no GPU: only the model list over HTTP
    assert a.llm.model == "fake-122b"


def test_explicit_model_needs_no_network_at_start(key_file):
    m = OpenAICompatLLM(dataclasses.replace(CONFIG, llm_base_url="http://127.0.0.1:9/v1",
                                            llm_api_key_file=key_file, llm_model="m1"))
    m.start()
    assert m.model == "m1"


def test_missing_base_url():
    with pytest.raises(LLMBackendError):
        OpenAICompatLLM(dataclasses.replace(CONFIG, llm_base_url="")).start()


def test_stream_answer_text_only(server, key_file):
    m = make_llm(cfg_for(server, key_file))
    m.start()
    hist = [Turn("user", "hi"), Turn("assistant", "hello")]
    text, timings = run(m.answer("How are you?", None, hist, "en"))
    assert text == "Hello there。"
    assert timings["first_token_s"] is not None and timings["total_s"] >= timings["first_token_s"]
    req = FakeOpenAI.requests[-1]
    assert req["path"] == "/v1/chat/completions" and req["auth"] == f"Bearer {KEY}"
    body = req["body"]
    assert body["model"] == "fake-122b" and body["stream"] is True
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    assert body["max_tokens"] == CONFIG.llm_max_new_tokens and body["temperature"] == CONFIG.llm_temperature
    msgs = body["messages"]
    assert msgs[0]["role"] == "system"
    # the same system prompt (incl. the reply-language instruction) as the local backend
    assert msgs[0]["content"].split(" Current date")[0] == build_system("en").split(" Current date")[0]
    assert "Current date and time in Taiwan" in msgs[0]["content"]
    assert vv_llm.LANGUAGE_HINT["en"] in msgs[0]["content"]
    assert [x["role"] for x in msgs[1:]] == ["user", "assistant", "user"]
    assert msgs[-1]["content"] == "How are you?"


def test_stream_converts_to_taiwan_traditional(server, key_file):
    FakeOpenAI.reply_pieces = ["这是", "一个", "测试。"]
    m = make_llm(cfg_for(server, key_file))
    m.start()
    deltas = run(_collect(m.stream("說中文", None, [], "zh")))
    assert "".join(deltas) == "這是一個測試。"


async def _collect(agen):
    return [d async for d in agen]


def test_image_sent_as_base64_data_url(server, key_file):
    m = make_llm(cfg_for(server, key_file, image_max_side=64))
    m.start()
    img = Image.new("RGB", (300, 150), (255, 0, 0))
    run(m.answer("What colour is this?", img, [], "en"))
    content = FakeOpenAI.requests[-1]["body"]["messages"][-1]["content"]
    assert content[0]["type"] == "image_url" and content[1] == {"type": "text", "text": "What colour is this?"}
    url = content[0]["image_url"]["url"]
    assert url.startswith("data:image/jpeg;base64,")
    sent = Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1])))
    assert max(sent.size) == 64  # resized like the local backend
    r, g, b = sent.convert("RGB").getpixel((10, 10))
    assert r > 200 and g < 50 and b < 50


def test_complete_is_greedy_and_short(server, key_file):
    FakeOpenAI.reply_pieces = [' {"music": true,', ' "query": "晴天"} ']
    m = make_llm(cfg_for(server, key_file))
    m.start()
    out = run(m.complete("classify", "play 晴天", max_tokens=24))
    assert out == '{"music": true, "query": "晴天"}'  # raw, stripped, not converted
    body = FakeOpenAI.requests[-1]["body"]
    assert body["temperature"] == 0.0 and body["max_tokens"] == 24
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    assert body["messages"] == [{"role": "system", "content": "classify"}, {"role": "user", "content": "play 晴天"}]


def test_http_error_and_bad_key(server, key_file, tmp_path):
    FakeOpenAI.status = 500
    m = make_llm(cfg_for(server, key_file, llm_model="fake-122b"))
    m.start()
    with pytest.raises(LLMBackendError, match="HTTP 500"):
        run(m.answer("hi"))
    FakeOpenAI.status = 200
    bad = tmp_path / "bad"
    bad.write_text("wrong")
    m2 = make_llm(cfg_for(server, str(bad)))
    with pytest.raises(LLMBackendError, match="HTTP 401") as e:
        m2.start()
    assert "wrong" not in str(e.value)


def test_unreachable_server(key_file):
    m = make_llm(dataclasses.replace(CONFIG, llm_backend="openai", llm_base_url="http://127.0.0.1:9/v1",
                                     llm_api_key_file=key_file, llm_model="x", llm_timeout_s=2))
    m.start()
    with pytest.raises(LLMBackendError, match="request failed"):
        run(m.answer("hi"))


def test_env_settings():
    import os
    import subprocess
    root = Path(__file__).resolve().parent.parent
    code = ("from vv.config import Config, PROFILES; c = Config(); "
            "print(c.llm_backend, c.llm_base_url, c.llm_api_key_file, c.llm_model)")
    clean = {k: v for k, v in os.environ.items() if not k.startswith("VV_")}
    r = subprocess.run([sys.executable, "-c", code], cwd=root, env=clean, capture_output=True, text=True)
    assert r.stdout.split() == ["local"], r.stderr  # default: local, no URL, no key file
    env = dict(clean, VV_LLM_BACKEND="openai", VV_LLM_BASE_URL="https://example.invalid/v1",
               VV_LLM_API_KEY_FILE="/nonexistent/key", VV_LLM_MODEL="m")
    r = subprocess.run([sys.executable, "-c", code], cwd=root, env=env, capture_output=True, text=True)
    assert r.stdout.split() == ["openai", "https://example.invalid/v1", "/nonexistent/key", "m"], r.stderr
