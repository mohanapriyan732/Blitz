"""JWT verification tests: forged, expired, mis-scoped and malformed tokens."""

import uuid
from datetime import timedelta

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException

from app.auth import decode_token


def test_valid_token_yields_identity(settings, make_token, fake_jwks):
    sub = uuid.uuid4()
    user = decode_token(make_token(sub=str(sub)), settings)
    assert user.id == sub
    assert user.role == "authenticated"


def test_expired_token_rejected(settings, make_token, fake_jwks):
    token = make_token(expires_in=timedelta(minutes=-5))
    with pytest.raises(HTTPException) as exc:
        decode_token(token, settings)
    assert exc.value.status_code == 401


def test_wrong_audience_rejected(settings, make_token, fake_jwks):
    with pytest.raises(HTTPException):
        decode_token(make_token(aud="service_role"), settings)


def test_wrong_issuer_rejected(settings, make_token, fake_jwks):
    with pytest.raises(HTTPException):
        decode_token(make_token(iss="https://evil.example/auth/v1"), settings)


def test_wrong_signature_rejected(settings, make_token, fake_jwks):
    other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with pytest.raises(HTTPException):
        decode_token(make_token(signing_key=other_key), settings)


def test_alg_none_rejected(settings, make_token, fake_jwks):
    with pytest.raises(HTTPException):
        decode_token(make_token(algorithm="none"), settings)


def test_non_uuid_subject_rejected(settings, make_token, fake_jwks):
    with pytest.raises(HTTPException):
        decode_token(make_token(sub="not-a-uuid"), settings)


def test_missing_subject_rejected(settings, make_token, fake_jwks):
    with pytest.raises(HTTPException):
        decode_token(make_token(sub=None), settings)


def test_garbage_token_rejected(settings, fake_jwks):
    with pytest.raises(HTTPException):
        decode_token("not.a.jwt", settings)
