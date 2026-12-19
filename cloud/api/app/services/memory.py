"""Long-term memory policy.

Retrieval is keyword/rank based (no embeddings yet). Writes are selective and
validated deterministically - the LLM may *propose* a memory, but this service
decides whether it is stored. Extraction output is untrusted structured data:
it is re-validated here and written through the repository, never directly.
"""

import re
from uuid import UUID

import asyncpg

from app.agents.chief import MemoryCandidate
from app.config import Settings
from app.contracts import (
    MemoryCreate,
    MemoryPreferencesResponse,
    MemoryResponse,
    MemoryUpdate,
)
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

# Automatic extraction additionally refuses highly sensitive personal data.
_SSN_PATTERN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_CARD_PATTERN = re.compile(r"\b(?:\d[ -]?){13,19}\b")
_SENSITIVE_TERMS = re.compile(
    r"(?i)\b("
    r"hiv|hepatitis|cancer|diagnos\w*|depress\w*|anxiety\w*|"
    r"medication|prescription|therapy|"
    r"sexual orientation|gay|lesbian|bisexual|transgender|"
    r"religion|religious|christian|muslim|jewish|hindu|atheist|"
    r"ethnicity|political affiliation|biometric|"
    r"passport number|social security|bank account|routing number"
    r")\b"
)

_AUTO_KINDS = {"preference", "fact", "instruction", "goal", "project"}
_MIN_AUTO_IMPORTANCE = 3


class MemoryRejected(ValueError):
    """A memory write was refused by policy (never echoes the content)."""


def contains_secret(content: str) -> bool:
    return any(pattern.search(content) for pattern in _SECRET_PATTERNS)


def _luhn_valid(digits: str) -> bool:
    total = 0
    for index, char in enumerate(reversed(digits)):
        value = int(char)
        if index % 2 == 1:
            value *= 2
            if value > 9:
                value -= 9
        total += value
    return total % 10 == 0


def contains_highly_sensitive(content: str) -> bool:
    """Conservative automatic-extraction filter (never used to block manual)."""
    if _SSN_PATTERN.search(content):
        return True
    for match in _CARD_PATTERN.finditer(content):
        digits = re.sub(r"\D", "", match.group(0))
        if 13 <= len(digits) <= 19 and _luhn_valid(digits):
            return True
    return bool(_SENSITIVE_TERMS.search(content))


def _normalize(content: str) -> str:
    return " ".join(content.lower().split())


def _tokens(content: str) -> set[str]:
    return {token for token in re.findall(r"[a-z0-9]+", content.lower()) if len(token) > 2}


def _jaccard(left: set[str], right: set[str]) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


class MemoryService:
    def __init__(self, settings: Settings) -> None:
        self._max_auto_chars = settings.memory_auto_max_chars
        self._min_confidence = settings.memory_min_confidence
        self._inferred_confidence = 0.6
        self._near_duplicate_threshold = 0.85
        self._conflict_threshold = 0.5

    # -- retrieval ----------------------------------------------------------

    async def retrieve(
        self,
        conn: asyncpg.Connection,
        user_id: UUID,
        query: str,
        *,
        limit: int,
    ) -> list[MemoryResponse]:
        """Ranked, deduplicated, user-scoped memories; deleted/archived never surface."""
        found = await memories.search(conn, user_id, query=query, limit=max(limit * 2, limit))
        deduped: list[MemoryResponse] = []
        seen: set[str] = set()
        for memory in found:
            key = _normalize(memory.content)
            if key in seen:
                continue
            seen.add(key)
            deduped.append(memory)
            if len(deduped) >= limit:
                break
        await memories.touch_accessed(conn, user_id, [memory.id for memory in deduped])
        return deduped

    # -- extraction ---------------------------------------------------------

    def validate_candidate(self, candidate: MemoryCandidate) -> MemoryCandidate | None:
        content = candidate.content.strip()
        if candidate.kind not in _AUTO_KINDS:
            return None
        if candidate.importance < _MIN_AUTO_IMPORTANCE:
            return None
        if not (3 <= len(content) <= self._max_auto_chars):
            return None
        if contains_secret(content) or contains_highly_sensitive(content):
            return None
        if self._inferred_confidence < self._min_confidence:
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
        if not await memories.auto_extraction_enabled(conn, user_id):
            return None
        normalized = _normalize(validated.content)
        new_tokens = _tokens(validated.content)
        for row in await memories.recent_active(conn, user_id, limit=50):
            # A correction keeps its previous value in metadata so the model
            # cannot resurrect stale inferred information.
            existing_contents = [row["content"]]
            corrected_from = (row["metadata"] or {}).get("corrected_from")
            if row["origin"] == "user_corrected" and corrected_from:
                existing_contents.append(corrected_from)
            for existing_content in existing_contents:
                if _normalize(existing_content) == normalized:
                    return None
                similarity = _jaccard(new_tokens, _tokens(existing_content))
                if similarity >= self._near_duplicate_threshold:
                    return None
                # An inferred memory must never override or shadow an explicit one.
                if (
                    row["origin"] in ("explicit", "user_corrected")
                    and row["kind"] == validated.kind
                    and similarity >= self._conflict_threshold
                ):
                    return None
        try:
            return await memories.create_from_conversation(
                conn,
                user_id,
                kind=validated.kind,
                content=validated.content,
                importance=validated.importance,
                source_message_id=source_message_id,
                confidence=self._inferred_confidence,
            )
        except asyncpg.UniqueViolationError:
            # A concurrent extraction stored the same inference first.
            return None

    # -- explicit management ------------------------------------------------

    async def create_manual(
        self, conn: asyncpg.Connection, user_id: UUID, payload: MemoryCreate
    ) -> MemoryResponse:
        """User-requested memory write through the API."""
        content = payload.content.strip()
        if not content:
            raise MemoryRejected("Memory content cannot be empty")
        if contains_secret(content):
            raise MemoryRejected("Memory content appears to contain a secret")
        return await memories.create(
            conn,
            user_id,
            payload.model_copy(update={"content": content}),
            origin="explicit",
            confidence=1.0,
        )

    async def list(
        self,
        conn: asyncpg.Connection,
        user_id: UUID,
        *,
        limit: int,
        offset: int,
        kind: str | None = None,
        query: str | None = None,
        archived: bool = False,
    ) -> tuple[list[MemoryResponse], bool]:
        return await memories.list_page(
            conn,
            user_id,
            limit=limit,
            offset=offset,
            kind=kind,
            query=query,
            archived=archived,
        )

    async def get(
        self, conn: asyncpg.Connection, user_id: UUID, memory_id: UUID
    ) -> MemoryResponse | None:
        return await memories.get(conn, user_id, memory_id)

    async def update(
        self,
        conn: asyncpg.Connection,
        user_id: UUID,
        memory_id: UUID,
        payload: MemoryUpdate,
    ) -> MemoryResponse | None:
        for field in ("kind", "content", "importance"):
            if field in payload.model_fields_set and getattr(payload, field) is None:
                raise MemoryRejected(f"{field} cannot be null")
        changes = payload
        if payload.content is not None:
            content = payload.content.strip()
            if not content:
                raise MemoryRejected("Memory content cannot be empty")
            if contains_secret(content):
                raise MemoryRejected("Memory content appears to contain a secret")
            changes = payload.model_copy(update={"content": content})
        if not changes.model_fields_set:
            return await memories.get(conn, user_id, memory_id)
        return await memories.update(conn, user_id, memory_id, changes)

    async def archive(
        self, conn: asyncpg.Connection, user_id: UUID, memory_id: UUID
    ) -> MemoryResponse | None:
        return await memories.archive(conn, user_id, memory_id)

    async def delete(self, conn: asyncpg.Connection, user_id: UUID, memory_id: UUID) -> bool:
        return await memories.soft_delete(conn, user_id, memory_id)

    async def delete_permanent(
        self, conn: asyncpg.Connection, user_id: UUID, memory_id: UUID
    ) -> bool:
        return await memories.hard_delete(conn, user_id, memory_id)

    async def clear_all(self, conn: asyncpg.Connection, user_id: UUID) -> int:
        return await memories.soft_delete_all(conn, user_id)

    async def preferences(
        self, conn: asyncpg.Connection, user_id: UUID
    ) -> MemoryPreferencesResponse:
        return await memories.get_preferences(conn, user_id)

    async def update_preferences(
        self, conn: asyncpg.Connection, user_id: UUID, *, auto_extraction: bool
    ) -> MemoryPreferencesResponse:
        return await memories.update_preferences(conn, user_id, auto_extraction=auto_extraction)
