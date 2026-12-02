from __future__ import annotations

from dataclasses import dataclass
from typing import Any
import json

from config import LabConfig, load_config
from memory_store import PROFILE_FIELDS, CompactMemoryManager, UserProfileStore, estimate_tokens, extract_profile_updates
from agent_baseline import offline_answer
from model_provider import build_chat_model


@dataclass
class AgentContext:
    user_id: str
    memory_path: str


class AdvancedAgent:
    """TODO CP3: implement Agent B / Advanced Agent.

    Required memory layers:
    1. within-session memory
    2. persistent `User.md`
    3. compact memory for long threads
    """

    def __init__(self, config: LabConfig | None = None, force_offline: bool = False) -> None:
        self.config = config or load_config()
        self.force_offline = force_offline
        self.profile_store = UserProfileStore(self.config.state_dir / "profiles")
        self.compact_memory = CompactMemoryManager(
            threshold_tokens=self.config.compact_threshold_tokens,
            keep_messages=self.config.compact_keep_messages,
        )
        self.thread_tokens: dict[str, int] = {}
        self.thread_prompt_tokens: dict[str, int] = {}
        self._thread_keys: dict[str, set[str]] = {}

        # (Tuỳ chọn, bonus) bật live mode khi config cho phép, ví dụ:
        # if not force_offline and self.config.live_mode:
        #     self.langchain_agent = self._maybe_build_langchain_agent()
        self.langchain_agent = None

    def reply(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        # User-scoped history even if callers reuse the same thread ID.
        key = json.dumps([user_id, thread_id], ensure_ascii=False)
        self._thread_keys.setdefault(thread_id, set()).add(key)
        return self._reply_offline(user_id, key, message)

    def token_usage(self, thread_id: str) -> int:
        return sum(self.thread_tokens.get(key, 0)
                   for key in self._thread_keys.get(thread_id, ()))

    def prompt_token_usage(self, thread_id: str) -> int:
        return sum(self.thread_prompt_tokens.get(key, 0)
                   for key in self._thread_keys.get(thread_id, ()))

    def memory_file_size(self, user_id: str) -> int:
        return self.profile_store.file_size(user_id)

    def compaction_count(self, thread_id: str) -> int:
        return sum(self.compact_memory.compaction_count(key)
                   for key in self._thread_keys.get(thread_id, ()))

    @staticmethod
    def _profile_facts(profile: str) -> dict[str, str]:
        facts: dict[str, str] = {}
        for line in profile.splitlines():
            key, sep, value = line.removeprefix("- ").partition(": ")
            if sep and key in PROFILE_FIELDS and value.strip():
                facts[key] = value.strip()
        return facts

    def _update_profile(self, user_id: str, updates: dict[str, str]) -> None:
        if not updates:
            return
        old = self.profile_store.read_text(user_id)
        facts = self._profile_facts(old)
        facts.update(updates)
        # Preserve any unmanaged markdown notes, but replace managed facts.
        notes = []
        for line in old.splitlines():
            key, sep, _ = line.removeprefix("- ").partition(": ")
            if line == "# User profile" or (sep and key in PROFILE_FIELDS):
                continue
            notes.append(line)
        sections = ["# User profile", ""]
        sections.extend(f"- {key}: {facts[key]}" for key in PROFILE_FIELDS if key in facts)
        if any(line.strip() for line in notes):
            sections.extend(["", "\n".join(notes).strip()])
        new = "\n".join(sections).rstrip() + "\n"
        if new != old:
            self.profile_store.write_text(user_id, new)

    def _reply_offline(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        self._update_profile(user_id, extract_profile_updates(message))
        self.compact_memory.append(thread_id, "user", message)
        prompt_tokens = self._estimate_prompt_context_tokens(user_id, thread_id)
        response = self._offline_response(user_id, thread_id, message)
        self.compact_memory.append(thread_id, "assistant", response)
        self.thread_tokens[thread_id] = (
            self.thread_tokens.get(thread_id, 0)
            + estimate_tokens(message) + estimate_tokens(response)
        )
        self.thread_prompt_tokens[thread_id] = (
            self.thread_prompt_tokens.get(thread_id, 0) + prompt_tokens
        )
        return {"response": response, "prompt_tokens": prompt_tokens, "mode": "offline"}

    def _estimate_prompt_context_tokens(self, user_id: str, thread_id: str) -> int:
        ctx = self.compact_memory.context(thread_id)
        return (estimate_tokens(self.profile_store.read_text(user_id))
                + estimate_tokens(ctx["summary"])
                + sum(estimate_tokens(m["content"]) for m in ctx["messages"]))

    def _offline_response(self, user_id: str, thread_id: str, message: str) -> str:
        ctx = self.compact_memory.context(thread_id)
        facts: dict[str, str] = {}
        for line in ctx["summary"].splitlines():
            if line.startswith("Fact "):
                key, sep, value = line[5:].partition(": ")
                if sep and key in PROFILE_FIELDS:
                    facts[key] = value
        for item in ctx["messages"]:
            if item["role"] == "user":
                facts.update(extract_profile_updates(item["content"]))
        # The durable profile is the latest source of truth across threads.
        facts.update(self._profile_facts(self.profile_store.read_text(user_id)))
        return offline_answer(message, facts)

    def _maybe_build_langchain_agent(self):
        """TUỲ CHỌN (bonus live mode) — bỏ qua được nếu chỉ làm offline.

        Wire a live agent with tools and compact middleware.

        High-level design:
        - `build_chat_model(self.config.model)` for the selected provider
        - `InMemorySaver` for short-term thread state
        - tool to read `User.md`
        - tool to write/edit `User.md`
        - dynamic prompt that injects profile memory
        - summarization middleware for long threads
        """

        raise NotImplementedError
