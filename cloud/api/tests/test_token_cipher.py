"""Token encryption at rest (AES-256-GCM)."""

import base64

import pytest
from cryptography.exceptions import InvalidTag

from app.integrations.crypto import IntegrationUnavailable, TokenCipher

KEY = base64.b64encode(b"k" * 32).decode()


def test_roundtrip_and_random_nonce():
    cipher = TokenCipher(KEY)
    first = cipher.encrypt("refresh-token-value")
    second = cipher.encrypt("refresh-token-value")
    assert first != second  # random nonce
    assert b"refresh-token-value" not in first
    assert cipher.decrypt(first) == "refresh-token-value"


def test_wrong_key_cannot_decrypt():
    encrypted = TokenCipher(KEY).encrypt("secret")
    other = TokenCipher(base64.b64encode(b"z" * 32).decode())
    with pytest.raises(InvalidTag):
        other.decrypt(encrypted)


def test_invalid_key_is_rejected():
    with pytest.raises(IntegrationUnavailable):
        TokenCipher("")
    with pytest.raises(IntegrationUnavailable):
        TokenCipher("short")
