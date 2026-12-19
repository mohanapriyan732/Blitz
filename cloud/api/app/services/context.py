"""Conversation context assembly with an explicit token budget.

Pure functions over repository data: no database access here, which makes
trimming and ordering independently testable.

Token counts are an estimate (characters / chars-per-token), not a provider
tokenizer - the real model enforces its own hard limit, and we only need a
conservative bound to avoid sending unbounded history.
"""

import math
from dataclasses import dataclass
from uuid import UUID

from app.contracts import MemoryResponse, MessageResponse
from app.llm import ChatMessage

_SENTINELS = (
    "<user_memory",
    "</user_memory",
    "<current_message",
    "</current_message",
)


def sanitize_untrusted(text: str) -> str:
    """Prevent untrusted text from closing our context delimiters."""
    for sentinel in _SENTINELS:
        text = text.replace(sentinel, sentinel.replace("<", "‹").replace(">", "›"))
    return text


class ContextTooLarge(Exception):
    """The fixed parts of the prompt already exceed the token budget."""


@dataclass(frozen=True)
class BuiltContext:
    system_prompt: str
    messages: list[ChatMessage]
    estimated_tokens: int
    included_history: int
    memory_ids: list[UUID]
    trimmed: bool


class ContextBuilder:
    def __init__(
        self,
        *,
        max_messages: int = 20,
        token_budget: int = 6_000,
        chars_per_token: int = 4,
        memory_max_chars: int = 2_000,
    ) -> None:
        self._max_messages = max(1, max_messages)
        self._token_budget = max(1, token_budget)
        self._chars_per_token = max(1, chars_per_token)
        self._memory_max_chars = max(0, memory_max_chars)

    def estimate_tokens(self, text: str) -> int:
        if not text:
            return 0
        return math.ceil(len(text) / self._chars_per_token)

    def _select_memories(self, memories: list[MemoryResponse]) -> list[MemoryResponse]:
        """Deduplicate and keep only what fits the memory character budget."""
        selected: list[MemoryResponse] = []
        seen: set[str] = set()
        used = 0
        for item in memories:
            key = " ".join(item.content.lower().split())
            if key in seen:
                continue
            line = f"- [{item.kind}] {sanitize_untrusted(item.content)}"
            if used + len(line) > self._memory_max_chars:
                break
            seen.add(key)
            selected.append(item)
            used += len(line)
        return selected

    def _memory_block(self, memories: list[MemoryResponse]) -> str:
        if not memories:
            return ""
        lines = [f"- [{item.kind}] {sanitize_untrusted(item.content)}" for item in memories]
        return "<user_memory>\n" + "\n".join(lines) + "\n</user_memory>"

    def build(
        self,
        *,
        system_prompt: str,
        history: list[MessageResponse],
        memories: list[MemoryResponse],
        current_message: str,
    ) -> BuiltContext:
        ordered = sorted(
            (message for message in history if message.role in ("user", "assistant")),
            key=lambda message: (message.created_at, str(message.id)),
        )
        window = ordered[-self._max_messages :]

        included_memories = self._select_memories(memories)
        memory_block = self._memory_block(included_memories)
        current_block = (
            f"<current_message>\n{sanitize_untrusted(current_message)}\n</current_message>"
        )
        user_content = f"{memory_block}\n\n{current_block}" if memory_block else current_block

        fixed_tokens = self.estimate_tokens(system_prompt) + self.estimate_tokens(user_content) + 8
        if fixed_tokens > self._token_budget:
            raise ContextTooLarge(
                f"prompt needs at least {fixed_tokens} tokens, budget is {self._token_budget}"
            )
        remaining = self._token_budget - fixed_tokens

        selected: list[MessageResponse] = []
        used = 0
        for message in reversed(window):
            cost = self.estimate_tokens(message.content) + 4
            if used + cost > remaining:
                break
            selected.append(message)
            used += cost
        selected.reverse()

        # A truncated history must not start with an assistant reply whose
        # question was cut off.
        while selected and selected[0].role == "assistant":
            selected.pop(0)

        messages = [
            ChatMessage(role=message.role, content=message.content)  # type: ignore[arg-type]
            for message in selected
        ]
        messages.append(ChatMessage(role="user", content=user_content))

        return BuiltContext(
            system_prompt=system_prompt,
            messages=messages,
            estimated_tokens=fixed_tokens + used,
            included_history=len(selected),
            memory_ids=[memory.id for memory in included_memories],
            trimmed=len(selected) < len(window),
        )
