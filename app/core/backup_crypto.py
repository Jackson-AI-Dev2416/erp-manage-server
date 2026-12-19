"""Encrypt/decrypt TS-3 backup payloads (separate from session/TOTP/employee keys)."""

import hashlib
import os
import struct

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"TS3BK1\x00"


class BackupCryptoError(RuntimeError):
    pass


def _derive_key(backup_encryption_key: str) -> bytes:
    raw = backup_encryption_key.strip()
    if not raw:
        raise BackupCryptoError("BACKUP_ENCRYPTION_KEY is required")
    if raw.startswith("base64:"):
        import base64

        key = base64.b64decode(raw[7:], validate=True)
    else:
        key = hashlib.sha256(raw.encode("utf-8")).digest()
    if len(key) != 32:
        raise BackupCryptoError("BACKUP_ENCRYPTION_KEY must yield 32 bytes")
    return key


def encrypt_payload(plain: bytes, backup_encryption_key: str) -> bytes:
    key = _derive_key(backup_encryption_key)
    nonce = os.urandom(12)
    aes = AESGCM(key)
    ciphertext = aes.encrypt(nonce, plain, None)
    digest = hashlib.sha256(plain).digest()
    return MAGIC + digest + nonce + ciphertext


def decrypt_payload(blob: bytes, backup_encryption_key: str) -> bytes:
    if not blob.startswith(MAGIC):
        raise BackupCryptoError("Invalid backup file header")
    offset = len(MAGIC)
    digest = blob[offset : offset + 32]
    offset += 32
    nonce = blob[offset : offset + 12]
    offset += 12
    ciphertext = blob[offset:]
    key = _derive_key(backup_encryption_key)
    plain = AESGCM(key).decrypt(nonce, ciphertext, None)
    if hashlib.sha256(plain).digest() != digest:
        raise BackupCryptoError("Backup integrity check failed")
    return plain


def payload_sha256_hex(plain: bytes) -> str:
    return hashlib.sha256(plain).hexdigest()
