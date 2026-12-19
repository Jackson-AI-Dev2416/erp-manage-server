"""AES-256-GCM for employee sensitive fields (separate from session/TOTP keys)."""

import hashlib
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import Settings


class FieldEncryptionError(RuntimeError):
    pass


def _key_bytes(settings: Settings) -> bytes:
    raw = settings.employee_field_encryption_key
    if not raw or not raw.strip():
        raise FieldEncryptionError("Employee field encryption key is not configured")
    material = raw.strip()
    if material.startswith("base64:"):
        import base64

        key = base64.b64decode(material[7:], validate=True)
    else:
        key = hashlib.sha256(material.encode("utf-8")).digest()
    if len(key) != 32:
        raise FieldEncryptionError("Employee field encryption key must yield 32 bytes")
    return key


def encryption_available(settings: Settings) -> bool:
    try:
        _key_bytes(settings)
        return True
    except FieldEncryptionError:
        return False


def encrypt_field(plain: str, settings: Settings) -> bytes:
    key = _key_bytes(settings)
    nonce = os.urandom(12)
    aes = AESGCM(key)
    return nonce + aes.encrypt(nonce, plain.encode("utf-8"), None)


def decrypt_field(blob: bytes, settings: Settings) -> str:
    key = _key_bytes(settings)
    nonce, ciphertext = blob[:12], blob[12:]
    aes = AESGCM(key)
    return aes.decrypt(nonce, ciphertext, None).decode("utf-8")
