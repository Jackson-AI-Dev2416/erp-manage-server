import base64
import hashlib
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


def _derive_totp_key(secret_key: str, totp_encryption_key: str | None, app_env: str) -> bytes:
    if totp_encryption_key and totp_encryption_key.strip():
        material = totp_encryption_key.strip()
    elif app_env == "test":
        material = secret_key
    else:
        raise ValueError("TOTP_ENCRYPTION_KEY is required outside test environment")
    return hashlib.sha256(material.encode("utf-8")).digest()


def encrypt_totp_secret(
    plain: str, secret_key: str, totp_encryption_key: str | None, app_env: str = "development"
) -> bytes:
    key = _derive_totp_key(secret_key, totp_encryption_key, app_env)
    nonce = os.urandom(12)
    aes = AESGCM(key)
    ciphertext = aes.encrypt(nonce, plain.encode("utf-8"), None)
    return nonce + ciphertext


def decrypt_totp_secret(
    blob: bytes, secret_key: str, totp_encryption_key: str | None, app_env: str = "development"
) -> str:
    key = _derive_totp_key(secret_key, totp_encryption_key, app_env)
    nonce, ciphertext = blob[:12], blob[12:]
    aes = AESGCM(key)
    return aes.decrypt(nonce, ciphertext, None).decode("utf-8")
