"""HMAC signing protocol unit tests."""

import time

import pytest

from app.security.hmac import (
    DispatchAuthError,
    body_digest,
    canonical_json,
    sign_request,
    verify_signature,
)

SECRET = "test-signing-secret"
PATH = "/internal/dispatch/tick"
BODY = canonical_json({"action": "dispatch", "limit": 1})


def sign(*, secret=SECRET, timestamp=None, nonce="nonce-1", body=BODY, path=PATH):
    ts = timestamp if timestamp is not None else int(time.time())
    return (
        ts,
        body_digest(body),
        sign_request(
            secret=secret,
            method="POST",
            path=path,
            timestamp=ts,
            nonce=nonce,
            body=body,
        ),
    )


def check(
    *,
    secret=SECRET,
    timestamp=None,
    nonce="nonce-1",
    body=BODY,
    path=PATH,
    digest=None,
    signature=None,
):
    ts, default_digest, default_sig = sign(
        secret=secret, timestamp=timestamp, nonce=nonce, body=body, path=path
    )
    verify_signature(
        secret=secret if secret else SECRET,
        method="POST",
        path=path,
        timestamp=ts if timestamp is not None else int(time.time()),
        nonce=nonce,
        body=body,
        provided_signature=signature or default_sig,
        declared_digest=digest or default_digest,
        tolerance_seconds=300,
    )


def test_valid_signature_passes():
    check()


def test_wrong_secret_rejected():
    # Sign with another secret but present our secret for verification.
    ts, digest, sig = sign(secret="other")
    with pytest.raises(DispatchAuthError) as exc:
        verify_signature(
            secret=SECRET,
            method="POST",
            path=PATH,
            timestamp=ts,
            nonce="nonce-1",
            body=BODY,
            provided_signature=sig,
            declared_digest=digest,
            tolerance_seconds=300,
        )
    assert exc.value.code == "INVALID_SIGNATURE"


def test_modified_body_rejected():
    ts, digest, sig = sign()
    with pytest.raises(DispatchAuthError) as exc:
        verify_signature(
            secret=SECRET,
            method="POST",
            path=PATH,
            timestamp=ts,
            nonce="nonce-1",
            body=canonical_json({"action": "dispatch", "limit": 99}),
            provided_signature=sig,
            declared_digest=digest,
            tolerance_seconds=300,
        )
    assert exc.value.code == "BODY_DIGEST_MISMATCH"


@pytest.mark.parametrize("offset", [-1000, 1000])
def test_out_of_tolerance_timestamp_rejected(offset):
    with pytest.raises(DispatchAuthError) as exc:
        check(timestamp=int(time.time()) + offset)
    assert exc.value.code == "STALE_REQUEST"


def test_missing_secret_rejected():
    with pytest.raises(DispatchAuthError) as exc:
        verify_signature(
            secret="",
            method="POST",
            path=PATH,
            timestamp=int(time.time()),
            nonce="nonce-1",
            body=BODY,
            provided_signature="0" * 64,
            declared_digest=body_digest(BODY),
            tolerance_seconds=300,
        )
    assert exc.value.code == "SIGNING_SECRET_MISSING"


def test_canonical_json_is_key_sorted():
    assert canonical_json({"b": 1, "a": 2}) == b'{"a":2,"b":1}'


def test_wrong_path_rejected():
    ts, digest, sig = sign(path="/internal/other")
    with pytest.raises(DispatchAuthError) as exc:
        verify_signature(
            secret=SECRET,
            method="POST",
            path=PATH,
            timestamp=ts,
            nonce="nonce-1",
            body=BODY,
            provided_signature=sig,
            declared_digest=digest,
            tolerance_seconds=300,
        )
    assert exc.value.code == "INVALID_SIGNATURE"
