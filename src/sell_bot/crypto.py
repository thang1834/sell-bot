"""Symmetric encryption for secrets at rest (bot tokens, GAS secrets, stock).

AES-256-GCM with a random 96-bit nonce per value. Ciphertext format:
``v1:<base64(nonce || ciphertext)>`` so the scheme can rotate later.
"""

from __future__ import annotations

import base64
import hashlib
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_PREFIX = "v1:"
_NONCE_BYTES = 12


class DecryptionError(ValueError):
    """Raised when a stored value cannot be decrypted with the master key."""


class SecretCipher:
    def __init__(self, master_key: bytes) -> None:
        if len(master_key) != 32:
            raise ValueError("master key must be exactly 32 bytes")
        self._aesgcm = AESGCM(master_key)

    @classmethod
    def from_base64(cls, encoded: str) -> SecretCipher:
        return cls(base64.b64decode(encoded, validate=True))

    def encrypt(self, plaintext: str) -> str:
        if not plaintext:
            raise ValueError("refusing to encrypt an empty secret")
        nonce = os.urandom(_NONCE_BYTES)
        ciphertext = self._aesgcm.encrypt(nonce, plaintext.encode("utf-8"), None)
        return _PREFIX + base64.b64encode(nonce + ciphertext).decode("ascii")

    def decrypt(self, stored: str) -> str:
        if not stored.startswith(_PREFIX):
            raise DecryptionError("stored value is not in v1 encrypted format")
        try:
            raw = base64.b64decode(stored[len(_PREFIX) :], validate=True)
            nonce, ciphertext = raw[:_NONCE_BYTES], raw[_NONCE_BYTES:]
            return self._aesgcm.decrypt(nonce, ciphertext, None).decode("utf-8")
        except (ValueError, InvalidTag) as exc:
            raise DecryptionError("cannot decrypt stored secret") from exc

    @staticmethod
    def is_encrypted(value: str) -> bool:
        return value.startswith(_PREFIX)


def content_hash(content: str) -> str:
    """Stable hash used to detect duplicate stock items without storing plaintext."""
    return hashlib.sha256(content.strip().encode("utf-8")).hexdigest()
