from __future__ import annotations

from dataclasses import dataclass, replace
import json
import tempfile
import unicodedata
from tabulate import tabulate
from pathlib import Path
from typing import Any

from agent_advanced import AdvancedAgent
from agent_baseline import BaselineAgent
from config import load_config


@dataclass
class BenchmarkRow:
    agent_name: str
    agent_tokens_only: int
    prompt_tokens_processed: int
    recall_score: float
    response_quality: float
    memory_growth_bytes: int
    compactions: int


def load_conversations(path: Path) -> list[dict[str, Any]]:
    """Load the original JSON without changing the input."""
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    conversations = raw["conversations"] if isinstance(raw, dict) else raw
    if not isinstance(conversations, list):
        raise ValueError("Expected a list of conversations")
    return conversations


def _normalize(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


def _coverage(answer: str, expected: list[str]) -> float:
    if not expected:
        return 0.0
    normalized = _normalize(answer)
    return sum(bool(item.strip()) and _normalize(item) in normalized
               for item in expected) / len(expected)


def recall_points(answer: str, expected: list[str]) -> float:
    coverage = _coverage(answer, expected)
    return 1.0 if coverage == 1.0 else 0.5 if coverage > 0 else 0.0


def heuristic_quality(answer: str, expected: list[str]) -> float:
    """Offline proxy: 5 times the fraction of requested facts covered."""
    return 5.0 * _coverage(answer, expected)


def run_agent_benchmark(agent_name: str, agent, conversations: list[dict[str, Any]], config) -> BenchmarkRow:
    """Replay training and immediately evaluate each recall in a fresh thread."""
    users = {conversation["user_id"] for conversation in conversations}
    initial_size = sum(agent.memory_file_size(user) for user in users)
    threads: list[str] = []
    recalls: list[float] = []
    qualities: list[float] = []
    for index, conversation in enumerate(conversations):
        user = conversation["user_id"]
        thread = f"training-{index}"
        threads.append(thread)
        for message in conversation["turns"]:
            agent.reply(user, thread, message)
        for question_index, item in enumerate(conversation["recall_questions"]):
            recall_thread = f"recall-{index}-{question_index}"
            threads.append(recall_thread)
            answer = agent.reply(user, recall_thread, item["question"])["response"]
            # Expected answers are used only for scoring, never passed to the agent.
            expected = item["expected_contains"]
            recalls.append(recall_points(answer, expected))
            qualities.append(heuristic_quality(answer, expected))
    return BenchmarkRow(
        agent_name=agent_name,
        agent_tokens_only=sum(agent.token_usage(t) for t in threads),
        prompt_tokens_processed=sum(agent.prompt_token_usage(t) for t in threads),
        recall_score=sum(recalls) / len(recalls) if recalls else 0.0,
        response_quality=sum(qualities) / len(qualities) if qualities else 0.0,
        memory_growth_bytes=sum(agent.memory_file_size(u) for u in users) - initial_size,
        compactions=sum(agent.compaction_count(t) for t in threads),
    )


def format_rows(rows: list[BenchmarkRow]) -> str:
    headers = ["Agent", "Agent tokens only", "Prompt tokens processed",
               "Cross-session recall", "Response quality", "Memory growth (bytes)", "Compactions"]
    values = [[r.agent_name, r.agent_tokens_only, r.prompt_tokens_processed,
               f"{r.recall_score:.4f}", f"{r.response_quality:.4f}",
               r.memory_growth_bytes, r.compactions] for r in rows]
    return tabulate(values, headers=headers, tablefmt="github", disable_numparse=True)


def main() -> None:
    config = load_config(Path(__file__).resolve().parents[2])
    suites = [
        ("Standard", "conversations.json"),
        ("Long-Context Stress", "advanced_long_context.json"),
    ]
    for title, filename in suites:
        conversations = load_conversations(config.data_dir / filename)
        rows = []
        for agent_name, agent_cls in [("Baseline", BaselineAgent), ("Advanced", AdvancedAgent)]:
            with tempfile.TemporaryDirectory(prefix="memory-benchmark-") as tmp:
                suite_config = replace(config, state_dir=Path(tmp), live_mode=False)
                agent = agent_cls(suite_config, force_offline=True)
                rows.append(run_agent_benchmark(agent_name, agent, conversations, suite_config))
        print(f"\n## {title}")
        print(f"Conversations: {len(conversations)} | Training turns: "
              f"{sum(len(c['turns']) for c in conversations)} | Recall questions: "
              f"{sum(len(c['recall_questions']) for c in conversations)}")
        print(format_rows(rows))


if __name__ == "__main__":
    main()
