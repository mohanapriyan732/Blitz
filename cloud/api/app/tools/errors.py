"""Normalized tool errors.

The gateway never leaks provider/executor exception text to clients. Each code
maps to a fixed HTTP status and a safe message.
"""

from enum import StrEnum


class ToolErrorCode(StrEnum):
    UNKNOWN_TOOL = "UNKNOWN_TOOL"
    INVALID_ARGUMENTS = "INVALID_ARGUMENTS"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    APPROVAL_REQUIRED = "APPROVAL_REQUIRED"
    TOOL_DISABLED = "TOOL_DISABLED"
    TIMEOUT = "TIMEOUT"
    RATE_LIMITED = "RATE_LIMITED"
    TEMPORARY_FAILURE = "TEMPORARY_FAILURE"
    PERMANENT_FAILURE = "PERMANENT_FAILURE"
    AMBIGUOUS_OUTCOME = "AMBIGUOUS_OUTCOME"
    IDEMPOTENCY_KEY_REQUIRED = "IDEMPOTENCY_KEY_REQUIRED"
    IDEMPOTENCY_CONFLICT = "IDEMPOTENCY_CONFLICT"


_HTTP_STATUS: dict[ToolErrorCode, int] = {
    ToolErrorCode.UNKNOWN_TOOL: 404,
    ToolErrorCode.INVALID_ARGUMENTS: 422,
    ToolErrorCode.PERMISSION_DENIED: 403,
    ToolErrorCode.APPROVAL_REQUIRED: 409,
    ToolErrorCode.TOOL_DISABLED: 403,
    ToolErrorCode.TIMEOUT: 504,
    ToolErrorCode.RATE_LIMITED: 429,
    ToolErrorCode.TEMPORARY_FAILURE: 503,
    ToolErrorCode.PERMANENT_FAILURE: 502,
    ToolErrorCode.AMBIGUOUS_OUTCOME: 409,
    ToolErrorCode.IDEMPOTENCY_KEY_REQUIRED: 422,
    ToolErrorCode.IDEMPOTENCY_CONFLICT: 409,
}


class ToolExecutionError(Exception):
    def __init__(
        self,
        code: ToolErrorCode,
        message: str,
        *,
        details: list[dict] | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details
        self.retryable = retryable

    @property
    def http_status(self) -> int:
        return _HTTP_STATUS[self.code]
