"""AES-256-GCM encryption for OAuth tokens at rest.

The key is server-only (`INTEGRATION_TOKEN_KEY`, 32 bytes as base64/hex/raw).
No token is ever logged, returned by the API, or stored in plaintext.
"""

import base64
import binascii
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_AAD = b"blitz-integration-token-v1"


class IntegrationUnavailable(RuntimeError):
    """The integration subsystem is not configured."""


def _decode_key(material: str) -> bytes:
    text = material.strip()
    if not text:
        raise IntegrationUnavailable("Integration token key is not configured")
    candidates: list[bytes] = []
    padded = text + "=" * (-len(text) % 4)
    for decoder in (base64.urlsafe_b64decode, base64.b64decode):
        try:
            candidates.append(decoder(padded))
        except Exception:
            pass
    if len(text) % 2 == 0:
        try:
            candidates.append(binascii.unhexlify(text))
        except Exception:
            pass
    candidates.append(text.encode())
    for candidate in candidates:
        if len(candidate) == 32:
            return candidate
    raise IntegrationUnavailable("Integration token key must be 32 bytes")


class TokenCipher:
    def __init__(self, key_material: str) -> None:
        self._aes = AESGCM(_decode_key(key_material))

    def encrypt(self, value: str) -> bytes:
        nonce = os.urandom(12)
        return nonce + self._aes.encrypt(nonce, value.encode(), _AAD)

    def decrypt(self, blob: bytes) -> str:
        if len(blob) <= 12:
            raise ValueError("invalid encrypted token")
        nonce, ciphertext = blob[:12], blob[12:]
        return self._aes.decrypt(nonce, ciphertext, _AAD).decode()
