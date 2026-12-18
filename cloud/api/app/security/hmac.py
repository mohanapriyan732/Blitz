"""Signed internal dispatch protocol (HMAC-SHA256).

Canonical request: the JSON body with sorted keys, compact separators and no
whitespace. The signature covers method, path, timestamp, nonce and the SHA-256
digest of that canonical body. Secrets are server-only; nothing is logged.
"""

import hashlib
import hmac
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import Depends, Request

from app.config import Settings, get_settings
from app.db import Database
from app.repositories import dispatch_replays


@dataclass(frozen=True)
class SignedDispatch:
    nonce: str
    timestamp: int
    body: bytes
    payload: dict[str, Any]


class DispatchAuthError(Exception):
    def __init__(self, code: str, message: str, status: int = 401) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def canonical_json(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")


def body_digest(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def signature_base(*, method: str, path: str, timestamp: int, nonce: str, digest: str) -> bytes:
    return f"{method.upper()}\n{path}\n{timestamp}\n{nonce}\n{digest}".encode()


def sign_request(
    *,
    secret: str,
    method: str,
    path: str,
    timestamp: int,
    nonce: str,
    body: bytes,
) -> str:
    return hmac.new(
        secret.encode("utf-8"),
        signature_base(
            method=method,
            path=path,
            timestamp=timestamp,
            nonce=nonce,
            digest=body_digest(body),
        ),
        hashlib.sha256,
    ).hexdigest()


def verify_signature(
    *,
    secret: str,
    method: str,
    path: str,
    timestamp: int,
    nonce: str,
    body: bytes,
    provided_signature: str,
    declared_digest: str,
    tolerance_seconds: int,
    now: datetime | None = None,
) -> None:
    """Raise DispatchAuthError on any failure; constant-time comparisons."""
    if not secret:
        raise DispatchAuthError("SIGNING_SECRET_MISSING", "Signing secret is not configured")
    current = int((now or datetime.now(UTC)).timestamp())
    if abs(current - timestamp) > tolerance_seconds:
        raise DispatchAuthError("STALE_REQUEST", "Request timestamp is outside tolerance")
    if not hmac.compare_digest(declared_digest, body_digest(body)):
        raise DispatchAuthError("BODY_DIGEST_MISMATCH", "Request body digest is invalid")
    expected = sign_request(
        secret=secret,
        method=method,
        path=path,
        timestamp=timestamp,
        nonce=nonce,
        body=body,
    )
    if not hmac.compare_digest(expected, provided_signature):
        raise DispatchAuthError("INVALID_SIGNATURE", "Request signature is invalid")


def _header(request: Request, name: str) -> str:
    value = request.headers.get(name)
    if not value or len(value) > 512:
        raise DispatchAuthError("MALFORMED_REQUEST", "Missing or invalid dispatch header")
    return value


async def verify_dispatch_request(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> SignedDispatch:
    """FastAPI dependency: verify headers, body digest, signature and replay."""
    timestamp_raw = _header(request, "X-Dispatch-Timestamp")
    nonce = _header(request, "X-Dispatch-Nonce")
    signature = _header(request, "X-Dispatch-Signature")
    digest = _header(request, "X-Dispatch-Body-Digest")
    if not nonce.replace("-", "").replace("_", "").isalnum() or len(nonce) > 100:
        raise DispatchAuthError("MALFORMED_REQUEST", "Invalid nonce")

    try:
        timestamp = int(timestamp_raw)
    except ValueError as exc:
        raise DispatchAuthError("MALFORMED_REQUEST", "Invalid timestamp") from exc

    body = await request.body()
    if len(body) > 64 * 1024:
        raise DispatchAuthError("MALFORMED_REQUEST", "Request body too large")

    verify_signature(
        secret=settings.dispatch_hmac_secret,
        method=request.method,
        path=request.url.path,
        timestamp=timestamp,
        nonce=nonce,
        body=body,
        provided_signature=signature,
        declared_digest=digest,
        tolerance_seconds=settings.dispatch_timestamp_tolerance_seconds,
    )

    try:
        if not body and request.method in ("GET", "DELETE"):
            payload = {}
        else:
            payload = json.loads(body)
    except (ValueError, UnicodeDecodeError) as exc:
        raise DispatchAuthError("MALFORMED_REQUEST", "Request body is not JSON") from exc
    if not isinstance(payload, dict):
        raise DispatchAuthError("MALFORMED_REQUEST", "Request body must be an object")

    db: Database = request.app.state.database
    async with db.transaction() as conn:
        claimed = await dispatch_replays.claim_nonce(
            conn,
            nonce,
            ttl_seconds=settings.dispatch_replay_ttl_seconds,
        )
    if not claimed:
        raise DispatchAuthError("REPLAYED_NONCE", "Nonce has already been used", status=409)

    return SignedDispatch(nonce=nonce, timestamp=timestamp, body=body, payload=payload)
