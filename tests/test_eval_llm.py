"""GPU-free tests for scripts/eval_llm.py (prompt set, synthetic images, run_eval with a fake LLM, blind sheets)."""
from __future__ import annotations

import csv
import importlib.util
import json
from pathlib import Path

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("eval_llm", ROOT / "scripts" / "eval_llm.py")
ev = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ev)

PROMPTS = ROOT / "eval" / "prompts_v1.jsonl"


class FakeLLM:
    def __init__(self, fail_id: str | None = None):
        self.fail_id = fail_id
        self.calls = []

    async def answer(self, text, image=None, history=None, language=None):
        self.calls.append(("answer", text, image is not None, language))
        if self.fail_id and text == self.fail_id:
            raise RuntimeError("boom")
        return f"reply to {text}", {"first_token_s": 0.1, "total_s": 0.5}

    async def complete(self, system, user, max_tokens=32):
        self.calls.append(("complete", user))
        assert "JSON" in system
        return json.dumps({"music": True, "query": user}, ensure_ascii=False)


def test_prompts_file():
    items = ev.load_prompts(PROMPTS)
    assert 45 <= len(items) <= 60
    ids = [it["id"] for it in items]
    assert len(ids) == len(set(ids))
    assert {it["category"] for it in items} == {"zh", "en", "taigi", "image", "music"}
    assert {it["language"] for it in items} <= {"zh", "en", "nan"}
    for it in items:
        assert it["text"] and it["notes"]
        if it["category"] == "music":
            assert it.get("kind") == "music_intent"
        if it["category"] == "image":
            assert it["image"]
    assert sum(1 for it in items if it["language"] == "nan") >= 8


def test_all_images_render():
    names = {it["image"] for it in ev.load_prompts(PROMPTS) if it.get("image")}
    assert names <= set(ev.IMAGES)
    for n in ev.IMAGES:
        a, b = ev.make_image(n), ev.make_image(n)
        assert isinstance(a, Image.Image) and a.size == (640, 440)
        assert a.tobytes() == b.tobytes()  # deterministic
        assert a.getextrema() != ((255, 255), (255, 255), (255, 255))  # not blank
    with pytest.raises(KeyError):
        ev.make_image("no_such_image")


def _read_csv(p):
    with open(p, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def test_run_eval_fake(tmp_path):
    items = ev.load_prompts(PROMPTS)
    fail_text = items[0]["text"]
    out = tmp_path / "openai-secret-backend"
    summary = ev.run_eval(FakeLLM(fail_id=fail_text), items, out, seed=3,
                          meta={"backend": "openai", "base_url": "http://x/v1", "model": "m"})
    rows = [json.loads(line) for line in (out / "answers.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(rows) == len(items)
    assert rows[0]["error"].startswith("RuntimeError")
    music = [r for r in rows if r["kind"] == "music_intent"]
    assert music and all(json.loads(r["answer"])["music"] is True for r in music)
    assert all(r["first_token_s"] == 0.1 for r in rows if r["kind"] != "music_intent" and not r["error"])
    assert summary["backend"] == "openai" and summary["counts"]["errors"] == 1
    assert summary["counts"]["total"] == len(items)
    assert summary["first_token_s"]["median"] == pytest.approx(0.1)
    assert json.loads((out / "summary.json").read_text())["model"] == "m"
    assert (out / "images" / "clock_3pm.png").exists()

    blind = _read_csv(out / "blind.csv")
    assert len(blind) == len(items)
    assert list(blind[0].keys()) == ["key", "prompt", "image", "answer", "rating", "comment"]
    raw = (out / "blind.csv").read_text(encoding="utf-8")
    assert "openai" not in raw and "secret-backend" not in raw
    assert [b["prompt"] for b in blind] != [it["text"] for it in items]  # shuffled
    km = json.loads((out / "key_map.json").read_text())
    assert set(km) == {b["key"] for b in blind}
    assert {v["id"] for v in km.values()} == {it["id"] for it in items}


def test_merge_blind(tmp_path):
    items = ev.load_prompts(PROMPTS)[:10]
    ev.run_eval(FakeLLM(), items, tmp_path / "runA_local", seed=1)
    ev.run_eval(FakeLLM(), items, tmp_path / "runB_openai", seed=1)
    out = tmp_path / "blind_AB"
    assert ev.main(["--merge-blind", str(tmp_path / "runA_local"), str(tmp_path / "runB_openai"),
                    "--out", str(out), "--seed", "7"]) == 0
    blind = _read_csv(out / "blind.csv")
    assert len(blind) == 20
    raw = (out / "blind.csv").read_text(encoding="utf-8")
    assert "runA" not in raw and "runB" not in raw and "local" not in raw and "openai" not in raw
    km = json.loads((out / "key_map.json").read_text())
    assert sorted(v["run"] for v in km.values()) == ["runA_local"] * 10 + ["runB_openai"] * 10
    assert len({b["key"] for b in blind}) == 20
