from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
import json
import re

from config import LabConfig, load_config
from memory_store import PROFILE_FIELDS, estimate_tokens, extract_profile_updates
from vi_text import normalize_text
from model_provider import build_chat_model


# Shared deterministic response policy: the caller supplies only the facts
# available in its own memory. No dataset or expected answers are used.
_RECALL_FIELDS = {
    "name": r"\b(?:tên|danh tính|gọi mình|gọi tôi)\b",
    "location": r"\b(?:nơi ở|ở đâu|sống ở|địa chỉ|thành phố|địa phương|nơi sống|nơi mình đang sống|nơi tôi đang sống|đang sống|sinh sống)\b",
    "profession": r"\b(?:nghề|nghề nghiệp|công việc|làm gì|làm nghề|vị trí|chức danh)\b",
    "response_style": r"\b(?:style|phong cách|cách trả lời|cách giải thích|cách trình bày|trả lời như thế nào)\b",
    "interests": r"\b(?:sở thích|quan tâm|thích gì|thích học|mối quan tâm|kỹ thuật)\b",
    "favorite_drink": r"\b(?:đồ uống|thức uống|uống gì|thích uống)\b",
    "favorite_food": r"\b(?:món ăn|món gì|ăn gì|thích ăn)\b",
    "pet": r"\b(?:thú cưng|nuôi con|nuôi gì|chó|mèo)\b",
}

def offline_answer(message: str, facts: dict[str, str]) -> str:
    text = normalize_text(message).casefold()
    requested = [key for key, pattern in _RECALL_FIELDS.items()
                 if re.search(pattern, text)]
    recall = "?" in text or bool(re.search(
        r"\b(?:nhắc lại|nhớ lại|hỏi|là gì|ở đâu|gì|ai|mô tả|tóm tắt|kể lại)\b", text
    ))
    if recall:
        if not requested and re.search(r"\b(?:tóm tắt|mô tả|về mình|về tôi|những gì|thông tin)\b", text):
            requested = list(PROFILE_FIELDS)
        known = [f"{PROFILE_FIELDS[key]}: {facts[key]}" for key in requested if facts.get(key)]
        if known:
            return "; ".join(known) + "."
        if requested:
            return "Mình chưa có thông tin đó trong bộ nhớ hiện tại."
        return "Mình chưa có đủ thông tin để trả lời câu hỏi này."
    if extract_profile_updates(message):
        return "Mình đã ghi nhận thông tin bạn vừa chia sẻ."
    return "Mình đã tiếp nhận nội dung của bạn."


@dataclass
class SessionState:
    messages: list[dict[str, str]] = field(default_factory=list)
    token_usage: int = 0
    prompt_tokens_processed: int = 0


class BaselineAgent:
    """TODO CP2: implement Agent A.

    Requirements:
    - Within-session memory only
    - No persistent `User.md`
    - Should forget long-term facts across new threads
    """

    def __init__(self, config: LabConfig | None = None, force_offline: bool = False) -> None:
        self.config = config or load_config()
        self.force_offline = force_offline
        self.sessions: dict[str, SessionState] = {}
        self._thread_keys: dict[str, set[str]] = {}

        # (Tuỳ chọn, bonus) bật live mode khi config cho phép, ví dụ:
        # if not force_offline and self.config.live_mode:
        #     self.langchain_agent = self._maybe_build_langchain_agent()
        self.langchain_agent = None

    def reply(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        # Namespace the thread by user, preventing a reused thread ID from
        # exposing another user's history.
        key = json.dumps([user_id, thread_id], ensure_ascii=False)
        self._thread_keys.setdefault(thread_id, set()).add(key)
        return self._reply_offline(key, message)

    def token_usage(self, thread_id: str) -> int:
        return sum(self.sessions[key].token_usage
                   for key in self._thread_keys.get(thread_id, ()))

    def prompt_token_usage(self, thread_id: str) -> int:
        return sum(self.sessions[key].prompt_tokens_processed
                   for key in self._thread_keys.get(thread_id, ()))

    def compaction_count(self, thread_id: str) -> int:
        # Baseline has no compact memory.
        return 0

    def memory_file_size(self, user_id: str) -> int:
        # Baseline has no persistent memory file, so memory growth is always 0.
        return 0

    def _reply_offline(self, thread_id: str, message: str) -> dict[str, Any]:
        session = self.sessions.setdefault(thread_id, SessionState())
        session.messages.append({"role": "user", "content": message})
        # Only actual context consumed this turn; the current message appears once.
        prompt_tokens = sum(estimate_tokens(m["content"]) for m in session.messages)
        facts: dict[str, str] = {}
        for item in session.messages:
            if item["role"] == "user":
                facts.update(extract_profile_updates(item["content"]))
        response = offline_answer(message, facts)
        session.messages.append({"role": "assistant", "content": response})
        session.token_usage += estimate_tokens(message) + estimate_tokens(response)
        session.prompt_tokens_processed += prompt_tokens
        return {"response": response, "prompt_tokens": prompt_tokens, "mode": "offline"}

    def _maybe_build_langchain_agent(self):
        """TUỲ CHỌN (bonus live mode) — bỏ qua được nếu chỉ làm offline.

        Optionally wire `create_agent` + `InMemorySaver` here.

        Use `build_chat_model(self.config.model)` so the baseline can run with any supported provider.
        """

        raise NotImplementedError
