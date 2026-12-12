"""vv/memory.py: explicit commands (zh/en), limits, prompt cap."""
from __future__ import annotations

import pytest

from vv import memory as M


@pytest.mark.parametrize("text,kind,body,lang", [
    ("記住我女兒叫美美", "add", "我女兒叫美美", "zh"),
    ("请记住，我喜欢喝茶。", "add", "我喜欢喝茶", "zh"),
    ("幫我記得明天要買牛奶", "add", "明天要買牛奶", "zh"),
    ("你要記得我住在台北", "add", "我住在台北", "zh"),
    ("忘記我住在台北", "forget", "我住在台北", "zh"),
    ("你記得我什麼？", "list", "", "zh"),
    ("Remember that my daughter's name is Mei.", "add", "my daughter's name is Mei", "en"),
    ("please remember I like jazz", "add", "I like jazz", "en"),
    ("forget that I like jazz", "forget", "I like jazz", "en"),
    ("What do you remember about me?", "list", "", "en"),
])
def test_parse_commands(text, kind, body, lang):
    c = M.parse_command(text)
    assert c is not None and (c.kind, c.text, c.lang) == (kind, body, lang)


@pytest.mark.parametrize("text", ["", "do you remember the song", "I remember when", "今天天氣如何",
                                  "forget it", "你記得嗎"])
def test_non_commands(text):
    assert M.parse_command(text) is None


def test_store_limits_and_crud(tmp_path, monkeypatch):
    st = M.MemoryStore(tmp_path)
    assert st.get("alice") == {"version": 1, "enabled": False, "items": []}
    it = st.add("alice", "x" * 500)
    assert len(it["text"]) == M.MAX_CHARS
    assert st.add("alice", "X" * 500)["id"] == it["id"]  # duplicate (case-insensitive)
    assert st.edit("alice", it["id"], "likes tea")["text"] == "likes tea"
    assert st.edit("alice", "nothex!", "a") is None
    assert st.delete("alice", it["id"]) and not st.delete("alice", it["id"])
    for i in range(M.MAX_ITEMS):
        st.add("alice", f"item {i}")
    with pytest.raises(OverflowError):
        st.add("alice", "one too many")
    assert st.delete_all("alice") == M.MAX_ITEMS
    assert (tmp_path / "memory" / "alice.json").stat().st_mode & 0o777 == 0o600
    assert st.get("bob")["items"] == []
    with pytest.raises(ValueError):
        st.get("../alice")


def test_prompt_block_off_empty_and_cap(tmp_path):
    st = M.MemoryStore(tmp_path)
    st.add("alice", "likes tea")
    assert st.prompt_block("alice") == ""          # memory switched off
    st.set_enabled("alice", True)
    assert st.prompt_block("alice") == "Things the user asked you to remember:\n- likes tea"
    st.delete_all("alice")
    assert st.prompt_block("alice") == ""
    for i in range(M.MAX_ITEMS):
        st.add("alice", f"{i:02d} " + "長" * 190)
    block = st.prompt_block("alice")
    assert M.estimate_tokens(block) <= M.PROMPT_TOKENS
    lines = block.splitlines()[1:]
    assert lines and lines[0].startswith("- 49 ")     # newest first
    assert len(lines) < M.MAX_ITEMS


def test_run_command_flow(tmp_path):
    st = M.MemoryStore(tmp_path)
    add = M.parse_command("remember that I like jazz")
    assert "off" in M.run_command(st, "alice", add)
    assert st.get("alice")["items"] == []
    st.set_enabled("alice", True)
    assert M.run_command(st, "alice", add) == "OK, I'll remember: I like jazz"
    assert st.get("alice")["items"][0]["source"] == "command"
    assert "I like jazz" in M.run_command(st, "alice", M.parse_command("what do you remember"))
    assert M.run_command(st, "alice", M.parse_command("記住我住在台北")).startswith("好的")
    assert M.run_command(st, "alice", M.parse_command("forget jazz")) == "OK, I forgot: I like jazz"
    assert "couldn't" in M.run_command(st, "alice", M.parse_command("forget the moon landing"))
    assert M.run_command(st, "alice", M.parse_command("忘記台北")).startswith("好的，我忘記了")
    assert "還沒有" in M.run_command(st, "alice", M.parse_command("你記得我什麼"))
