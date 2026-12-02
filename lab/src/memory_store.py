from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re

from vi_text import normalize_text, split_sentences

# Schema gợi ý (CHO SẴN): các field mà câu hỏi recall trong `lab/raw-data/` cần tới.
# Không bắt buộc lưu đúng dạng key-value này (lưu câu khẳng định nguyên văn rồi truy xuất
# theo từ khoá cũng được); tách fact thành field có cấu trúc là hướng bonus "Entity extraction".
PROFILE_FIELDS = {
    "name": "Tên",
    "location": "Nơi ở hiện tại",
    "profession": "Nghề nghiệp hiện tại",
    "response_style": "Style trả lời mong muốn",
    "interests": "Mối quan tâm kỹ thuật",
    "favorite_drink": "Đồ uống yêu thích",
    "favorite_food": "Món ăn yêu thích",
    "pet": "Thú cưng",
}


def estimate_tokens(text: str) -> int:
    """TODO CP1: implement a simple token estimator.

    Example idea:
    - Strip whitespace
    - Return 0 for empty text
    - Approximate tokens from character count, e.g. len(text) / 4
    """

    return (len(text.strip()) + 3) // 4


@dataclass
class UserProfileStore:
    """Persistent storage for `User.md`.

    TODO CP1:
    - Map each user id to one markdown file
    - Support read / write / edit operations
    - Optionally expose helpers like `facts()` or `upsert_fact()`
    """

    root_dir: Path

    def path_for(self, user_id: str) -> Path:
        # Encode IDs without collisions on case-insensitive filesystems.
        if not user_id or user_id in {".", ".."} or any(c in user_id for c in ("/", chr(92), ":")):
            raise ValueError("Unsafe user ID")
        root = self.root_dir.resolve()
        folder = user_id.encode("utf-8").hex()
        path = (root / folder / "User.md").resolve()
        if not path.is_relative_to(root):
            raise ValueError("Profile path escapes root")
        return path

    def read_text(self, user_id: str) -> str:
        path = self.path_for(user_id)
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def write_text(self, user_id: str, content: str) -> Path:
        path = self.path_for(user_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="")
        return path

    def edit_text(self, user_id: str, search_text: str, replacement: str) -> bool:
        content = self.read_text(user_id)
        if not search_text or search_text not in content:
            return False
        self.write_text(user_id, content.replace(search_text, replacement, 1))
        return True

    def file_size(self, user_id: str) -> int:
        path = self.path_for(user_id)
        return path.stat().st_size if path.exists() else 0


# Conservative, language-oriented rules; do not depend on benchmark answers.
_SELF = r"(?:mình|tôi|em|tớ|anh|chị)"
_FACT_PATTERNS = (
    ("name", rf"\b{_SELF}\s+(?:tên(?:\s+là)?|được gọi là)\s+(.+)"),
    ("location", rf"\b{_SELF}\s+(?:(?:vẫn|hiện|đang|giờ|mới)\s+)*(?:chuyển\s+(?:sang\s+)?(?:sống\s+)?(?:ở|đến|về)|sinh sống ở|sống ở|ở)\s+(.+)"),
    ("profession", rf"\b{_SELF}\s+(?:(?:vẫn|hiện|đang|giờ|mới)\s+)*(?:làm(?:\s+việc)?(?:\s+nghề|\s+vị trí)?|là)\s+(.+)"),
    ("profession", r"\b(?:nghề(?: nghiệp)?|công việc)(?:\s+(?:hiện tại|mới|của mình|của tôi))*\s+(?:vẫn\s+)?là\s+(.+)"),
    ("favorite_drink", r"\b(?:đồ uống|thức uống)(?:\s+mà)?\s+(?:yêu thích|ưa thích)(?:\s+của\s+\w+)?\s+là\s+(.+)"),
    ("favorite_food", r"\b(?:món ăn|món)(?:\s+mà)?\s+(?:yêu thích|ưa thích)(?:\s+của\s+\w+)?\s+là\s+(.+)"),
    ("pet", rf"\b{_SELF}\s+(?:đang\s+)?(?:nuôi|có thú cưng là)\s+(.+)"),
    ("interests", rf"\b{_SELF}\s+(?:(?:vẫn|đang|rất|còn)\s+)*(?:quan tâm(?:\s+nhiều)?\s+đến|thích)\s+(.+)"),
    ("response_style", rf"\b{_SELF}\s+(?:vẫn\s+)?muốn\s+(?:bạn\s+)?(?:style trả lời|trả lời)\s+(.+)"),
    ("response_style", r"\bhãy\s+trả lời\s+(.+)"),
)


def _clean_value(value: str) -> str:
    # End a fact at a new clause, not at spaces inside a name or phrase.
    value = re.split(
        r"\s+(?:chứ không|thay vì|nhưng|vì|nữa nhé|để|và đang|và hiện|cho startup|cho công ty)\b|[,;]",
        value, maxsplit=1, flags=re.IGNORECASE,
    )[0]
    return value.strip(" .!?;,:	")


def extract_profile_updates(message: str) -> dict[str, str]:
    """Extract explicit stable facts, prioritizing positive correction clauses."""
    facts: dict[str, str] = {}
    for sentence in split_sentences(message):
        lower = sentence.casefold()
        if sentence.endswith("?") or re.search(r"\b(?:phải không|đúng không|là gì|ở đâu|tên gì|có biết|nhớ lại xem|hỏi lại)\b", lower):
            continue
        # A temporary activity or joke is not a durable identity fact.
        if re.search(r"\b(?:chỉ là|nói đùa|giả sử|ví dụ cũ|đi họp|đi công tác|đi du lịch)\b", lower):
            # Keep an explicit reaffirmation after a noise clause, if any.
            parts = re.split(r"[,;]\s*", sentence)
            sentence = " ".join(part for part in parts if re.search(r"\b(?:nghề|nơi ở)\b.*\bvẫn là\b", part, re.I))
            if not sentence:
                continue
        sentence = re.sub(r"^(?:bạn\s+)?nhớ\s+(?:giúp\s+)?(?:là\s+)?", "", sentence, flags=re.I)
        # A positive new statement after a negative correction takes precedence.
        clauses = re.split(r"[,;]\s*(?=(?:giờ|hiện tại|bây giờ|nay|mình|tôi|em|tớ)\b)|\s+(?=và\s+(?:đang|hiện|mình|tôi)\b)", sentence, flags=re.I)
        for clause in clauses:
            clause = re.sub(r"^(?:giờ|hiện tại|bây giờ|nay|và)\s+", "", clause.strip(), flags=re.I)
            # Carry the first-person subject into an elliptical correction.
            if re.match(r"^(?:đang\s+|vẫn\s+)?(?:chuyển sang|chuyển đến|làm|sống ở|ở)\b", clause, re.I):
                if re.match(r"^chuyển sang\s+(?!sống ở|ở|đến|về)", clause, re.I):
                    clause = re.sub(r"^chuyển sang\s+", "mình làm ", clause, flags=re.I)
                else:
                    clause = "mình " + clause
            if re.search(r"\b(?:không còn|không sống|không làm|không phải|chưa từng)\b", clause, re.I):
                clause = re.split(r"\s+chứ không\b", clause, maxsplit=1, flags=re.I)[0]
                if re.search(r"\b(?:không còn|không sống|không làm|không phải|chưa từng)\b", clause, re.I):
                    continue
            for key, pattern in _FACT_PATTERNS:
                match = re.search(pattern, clause, flags=re.I)
                if not match:
                    continue
                value = _clean_value(match.group(1))
                if not value or len(value) > 180:
                    continue
                if key == "profession" and re.match(r"(?:việc|code|bài|sạch|benchmark|từ xa|ở |trong |thêm)", value, re.I):
                    continue
                if key == "location" and re.match(r"(?:đó|đâu|đây|nhà|quán|văn phòng|công ty|trong |tại )", value, re.I):
                    continue
                if key == "interests" and re.search(r"\b(?:trả lời|cách giải thích|cách trình bày)\b", value, re.I):
                    key = "response_style"
                facts[key] = value
    return facts


def summarize_messages(messages: list[dict[str, str]], max_items: int = 6) -> str:
    """Merge durable facts with a bounded set of short, recent topic notes.

    An earlier generated summary can be passed as a message with role 'summary'.
    Its structured facts survive compaction; newer facts replace old values.
    """
    facts: dict[str, str] = {}
    notes: list[str] = []
    for msg in messages:
        role = msg.get("role", "")
        content = msg.get("content", "")
        if role == "summary":
            for line in content.splitlines():
                if line.startswith("Fact "):
                    key, sep, value = line[5:].partition(": ")
                    if sep and key in PROFILE_FIELDS:
                        facts[key] = value
                elif line.startswith("Note: "):
                    notes.append(line[6:])
            continue
        if role == "user":
            extracted = extract_profile_updates(content)
            facts.update(extracted)
            if extracted:
                continue
        # Bound generic history and remove repetitive text within each note.
        normalized = normalize_text(content)
        if not normalized:
            continue
        words = normalized.split()
        sample = " ".join(words[:18])
        if len(sample) > 100:
            sample = sample[:97].rstrip() + "..."
        if sample in notes:
            notes.remove(sample)
        notes.append(sample)
    # Stable facts have priority over non-profile notes.
    recent_notes = notes[-max_items:] if max_items > 0 else []
    return "\n".join(
        [f"Fact {key}: {value}" for key, value in facts.items()]
        + [f"Note: {note}" for note in recent_notes]
    )


@dataclass
class CompactMemoryManager:
    """Per-thread memory with a rolling summary and verbatim recent messages."""

    threshold_tokens: int
    keep_messages: int
    state: dict[str, dict[str, object]] = field(default_factory=dict)

    def append(self, thread_id: str, role: str, content: str) -> None:
        ctx = self.state.setdefault(thread_id, {"messages": [], "summary": "", "compactions": 0})
        messages = ctx["messages"]
        messages.append({"role": role, "content": content})
        load = estimate_tokens(ctx["summary"]) + sum(estimate_tokens(m["content"]) for m in messages)
        keep = max(1, self.keep_messages)
        if load > self.threshold_tokens and len(messages) > keep:
            old = messages[:-keep]
            previous = [{"role": "summary", "content": ctx["summary"]}] if ctx["summary"] else []
            # Shorter note budget for low thresholds, but never drop known facts.
            note_limit = max(1, min(6, self.threshold_tokens // 80))
            ctx["summary"] = summarize_messages(previous + old, max_items=note_limit)
            ctx["messages"] = messages[-keep:]
            ctx["compactions"] += 1

    def context(self, thread_id: str) -> dict[str, object]:
        ctx = self.state.get(thread_id, {"messages": [], "summary": "", "compactions": 0})
        return {"messages": [dict(m) for m in ctx["messages"]],
                "summary": ctx["summary"], "compactions": ctx["compactions"]}

    def compaction_count(self, thread_id: str) -> int:
        return self.context(thread_id)["compactions"]
