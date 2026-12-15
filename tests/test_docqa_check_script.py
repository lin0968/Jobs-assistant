"""scripts/docs_qa_check.py runs end to end with a fake LLM in place of the real one (no GPU)."""
from __future__ import annotations

import sys

import vv.llm


class _FakeLLM:
    started = stopped = False

    def start(self):
        self.started = True

    def shutdown(self):
        self.stopped = True

    async def complete(self, system, user, max_tokens):
        return "Fake answer."


def test_check_script_with_fake_llm(monkeypatch, capsys):
    fake = _FakeLLM()
    monkeypatch.setattr(vv.llm, "make_llm", lambda cfg: fake)
    monkeypatch.setattr(sys, "argv", ["docs_qa_check.py"])
    from scripts import docs_qa_check
    assert docs_qa_check.main() == 0
    out = capsys.readouterr().out
    assert fake.started and fake.stopped
    assert out.count("[summary]") == 3 and out.count("[ask]") == 4 and "OK: 7 requests" in out
