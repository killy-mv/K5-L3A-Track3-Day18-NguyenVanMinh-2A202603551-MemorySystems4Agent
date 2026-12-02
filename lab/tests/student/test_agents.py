from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from agent_advanced import AdvancedAgent
from agent_baseline import BaselineAgent
from config import load_config
from memory_store import CompactMemoryManager, UserProfileStore, estimate_tokens


def make_config(tmp_path: Path):
    """Isolate every test from runtime state and force deterministic offline mode."""
    return replace(
        load_config(),
        state_dir=tmp_path / "state",
        compact_threshold_tokens=100,
        compact_keep_messages=4,
        live_mode=False,
    )


def test_user_markdown_read_write_edit(tmp_path: Path) -> None:
    store = UserProfileStore(tmp_path / "profiles")
    assert store.read_text("reader_a") == ""
    path = store.write_text("reader_a", "Đà Lạt; Đà Lạt")
    store.write_text("reader_b", "Hải Phòng")
    assert path.name == "User.md"
    assert store.edit_text("reader_a", "Đà Lạt", "Vinh") is True
    assert store.edit_text("reader_a", "không có", "x") is False
    reopened = UserProfileStore(tmp_path / "profiles")
    assert reopened.read_text("reader_a") == "Vinh; Đà Lạt"
    assert reopened.read_text("reader_b") == "Hải Phòng"
    assert reopened.file_size("reader_a") == len("Vinh; Đà Lạt".encode("utf-8"))


def test_compact_trigger(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    manager = CompactMemoryManager(config.compact_threshold_tokens, 2)
    first = "Mình tên là Bảo Trâm."
    manager.append("long", "user", first)
    tail = []
    for i in range(12):
        text = ("Bản ghi kiểm tra hệ thống phân tán và giám sát. " * 12) + str(i)
        manager.append("long", "user", text)
        tail.append({"role": "user", "content": text})
    ctx = manager.context("long")
    assert ctx["compactions"] >= 2
    assert "Bảo Trâm" in ctx["summary"]
    assert ctx["messages"] == tail[-2:]
    full = estimate_tokens(first) + sum(estimate_tokens(m["content"]) for m in tail)
    compressed = estimate_tokens(ctx["summary"]) + sum(estimate_tokens(m["content"]) for m in ctx["messages"])
    assert 0 < compressed < full
    assert manager.context("other") == {"messages": [], "summary": "", "compactions": 0}


def test_cross_session_recall(tmp_path: Path) -> None:
    cfg = make_config(tmp_path)
    baseline = BaselineAgent(cfg, force_offline=True)
    advanced = AdvancedAgent(cfg, force_offline=True)
    message = "Mình tên là Bảo Trâm. Mình đang sống ở Hải Phòng."
    question = "Mình tên gì và ở đâu?"
    for agent in (baseline, advanced):
        agent.reply("a", "old", message)
        assert "Bảo Trâm" in agent.reply("a", "old", question)["response"]
    assert "Bảo Trâm" not in baseline.reply("a", "fresh", question)["response"]
    restarted = AdvancedAgent(cfg, force_offline=True)
    restarted.reply("a", "fresh", "Mình không còn ở Hải Phòng, giờ mình chuyển sang sống ở Vinh.")
    answer = restarted.reply("a", "another", question)["response"]
    assert "Bảo Trâm" in answer and "Vinh" in answer and "Hải Phòng" not in answer
    other = restarted.reply("b", "another", question)["response"]
    assert "Bảo Trâm" not in other and "Vinh" not in other
    assert baseline.memory_file_size("a") == 0
    assert restarted.memory_file_size("a") > 0


def test_compact_reduces_prompt_load_on_long_thread(tmp_path: Path) -> None:
    cfg = make_config(tmp_path)
    baseline = BaselineAgent(cfg, force_offline=True)
    advanced = AdvancedAgent(cfg, force_offline=True)
    expected = { "base": 0, "advanced": 0 }
    for i in range(24):
        text = ("Thông tin kỹ thuật về kiểm thử tích hợp và nhật ký. " * 10) + str(i)
        for key, agent in (("base", baseline), ("advanced", advanced)):
            result = agent.reply("reader", "long", text)
            expected[key] += estimate_tokens(text) + estimate_tokens(result["response"])
            assert agent.token_usage("long") == expected[key]
    assert baseline.compaction_count("long") == 0
    assert advanced.compaction_count("long") > 0
    assert 0 < advanced.prompt_token_usage("long") < baseline.prompt_token_usage("long")
    assert advanced.prompt_token_usage("unused") == 0
