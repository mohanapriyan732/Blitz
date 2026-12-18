"""Helpers to build signed internal dispatch requests in tests."""

import time
import uuid
from typing import Any

from app.security.hmac import body_digest, canonical_json, sign_request


def signed_headers(
    secret: str,
    *,
    path: str = "/internal/worker/tick",
    payload: dict[str, Any] | None = None,
    method: str = "POST",
    timestamp: int | None = None,
    nonce: str | None = None,
    digest: str | None = None,
    signature: str | None = None,
) -> dict[str, str]:
    body = b"" if method in ("GET", "DELETE") else canonical_json(payload or {})
    ts = timestamp if timestamp is not None else int(time.time())
    n = nonce or str(uuid.uuid4())
    d = digest if digest is not None else body_digest(body)
    sig = (
        signature
        if signature is not None
        else sign_request(secret=secret, method=method, path=path, timestamp=ts, nonce=n, body=body)
    )
    return {
        "X-Dispatch-Timestamp": str(ts),
        "X-Dispatch-Nonce": n,
        "X-Dispatch-Body-Digest": d,
        "X-Dispatch-Signature": sig,
        "Content-Type": "application/json",
    }
