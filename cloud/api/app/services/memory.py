"""Long-term memory policy.

Retrieval is keyword/rank based (no embeddings yet). Writes are selective and
validated deterministically - the LLM may *propose* a memory, but this service
decides whether it is stored.
"""

import re
from uuid import UUID

import asyncpg

from app.agents.chief import MemoryCandidate
from app.config import Settings
from app.contracts import MemoryCreate, MemoryResponse
from app.repositories import memories

# Never persist credentials, even if the user or model asks. These are
# conservative patterns, not a full secret scanner.
_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(?i)\b(password|passwd|pwd|secret|api[_ -]?key|access[_ -]?token|"
        r"refresh[_ -]?token|client[_ -]?secret|private[_ -]?key)\b\s*[:=]\s*\S+"
    ),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"),
    re.compile(r"\bgsk_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._-]{20,}\b"),
)

_AUTO_KINDS = {"preference", "fact", "instruction"}
_MIN_AUTO_IMPORTANCE = 3


class MemoryRejected(ValueError):
    """A memory write was refused by policy (never echoes the content)."""


def contains_secret(content: str) -> bool:
    return any(pattern.search(content) for pattern in _SECRET_PATTERNS)


class MemoryService:
    def __init__(self, settings: Settings) -> None:
        self._max_auto_chars = settings.memory_auto_max_chars

    async def retrieve(
        self,
        conn: asyncpg.Connection,
        user_id: UUID,
        query: str,
        *,
        limit: int,
    ) -> list[MemoryResponse]:
        """Keyword-ranked memories of one user; deleted rows never surface."""
        return await memories.search(conn, user_id, query=query, limit=limit)

    def validate_candidate(self, candidate: MemoryCandidate) -> MemoryCandidate | None:
        content = candidate.content.strip()
        if candidate.kind not in _AUTO_KINDS:
            return None
        if candidate.importance < _MIN_AUTO_IMPORTANCE:
            return None
        if not (3 <= len(content) <= self._max_auto_chars):
            return None
        if contains_secret(content):
            return None
        return candidate.model_copy(update={"content": content})

    async def remember_from_conversation(
        self,
        conn: asyncpg.Connection,
        user_id: UUID,
        source_message_id: UUID,
        candidate: MemoryCandidate,
    ) -> MemoryResponse | None:
        """Store a durable fact proposed by the Chief, if it passes policy."""
        validated = self.validate_candidate(candidate)
        if validated is None:
            return None
        if await memories.content_exists(conn, user_id, validated.content):
            return None
        return await memories.create_from_conversation(
            conn,
            user_id,
            kind=validated.kind,
            content=validated.content,
            importance=validated.importance,
            source_message_id=source_message_id,
        )

    async def create_manual(
        self, conn: asyncpg.Connection, user_id: UUID, payload: MemoryCreate
    ) -> MemoryResponse:
        """User-requested memory write through the API."""
        content = payload.content.strip()
        if contains_secret(content):
            raise MemoryRejected("Memory content appears to contain a secret")
        return await memories.create(conn, user_id, payload.model_copy(update={"content": content}))
