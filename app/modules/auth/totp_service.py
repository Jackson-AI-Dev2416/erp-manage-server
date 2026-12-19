import secrets
import uuid
from datetime import datetime, timedelta, timezone

import pyotp
from fastapi import HTTPException, status
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.encryption import decrypt_totp_secret, encrypt_totp_secret
from app.core.security import (
    generate_recovery_codes,
    hash_recovery_code,
    verify_password,
)
from app.models.totp_attempt import TotpAttempt
from app.models.totp_recovery import UserTotpRecoveryCode
from app.models.user import User
from app.modules.audit.service import AuditService


class TotpService:
    def __init__(self, settings: Settings, audit: AuditService | None = None) -> None:
        self._settings = settings
        self._audit = audit or AuditService()

    def _attempt_key(self, user_id: uuid.UUID, ip: str) -> str:
        return f"totp:{user_id}:{ip}"

    def _check_rate_limit(self, db: Session, user_id: uuid.UUID, ip: str) -> None:
        key = self._attempt_key(user_id, ip)
        now = datetime.now(timezone.utc)
        row = db.scalar(select(TotpAttempt).where(TotpAttempt.attempt_key == key))
        if row is None:
            return
        window = timedelta(minutes=self._settings.totp_window_minutes)
        if now - row.window_started_at > window:
            return
        if row.failed_count >= self._settings.totp_max_attempts:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many TOTP attempts. Try again later.",
            )

    def _record_failure(self, db: Session, user_id: uuid.UUID, ip: str) -> None:
        key = self._attempt_key(user_id, ip)
        now = datetime.now(timezone.utc)
        row = db.scalar(select(TotpAttempt).where(TotpAttempt.attempt_key == key))
        window = timedelta(minutes=self._settings.totp_window_minutes)
        if row is None or now - row.window_started_at > window:
            db.add(TotpAttempt(attempt_key=key, failed_count=1, window_started_at=now))
        else:
            row.failed_count += 1

    def _clear_attempts(self, db: Session, user_id: uuid.UUID, ip: str) -> None:
        key = self._attempt_key(user_id, ip)
        row = db.scalar(select(TotpAttempt).where(TotpAttempt.attempt_key == key))
        if row:
            row.failed_count = 0
            row.window_started_at = datetime.now(timezone.utc)

    def _decrypt_secret(self, user: User) -> str:
        if not user.totp_secret_encrypted:
            raise HTTPException(status_code=400, detail="TOTP not configured")
        return decrypt_totp_secret(
            user.totp_secret_encrypted,
            self._settings.secret_key,
            self._settings.totp_encryption_key,
            self._settings.app_env,
        )

    def begin_setup(self, db: Session, user: User, password: str, ip: str) -> dict[str, str]:
        if user.role.value != "SUPER_ADMIN":
            raise HTTPException(status_code=403, detail="Forbidden")
        if not verify_password(password, user.password_hash):
            raise HTTPException(status_code=401, detail="Invalid credentials")
        if user.totp_enabled:
            raise HTTPException(status_code=400, detail="TOTP already enabled")
        secret = pyotp.random_base32()
        user.totp_secret_encrypted = encrypt_totp_secret(
            secret,
            self._settings.secret_key,
            self._settings.totp_encryption_key,
            self._settings.app_env,
        )
        user.totp_enabled_at = None
        db.commit()
        totp = pyotp.TOTP(secret)
        uri = totp.provisioning_uri(name=user.login_id, issuer_name="TS-3")
        return {"secret": secret, "otpauth_uri": uri}

    def confirm_setup(
        self, db: Session, user: User, code: str, ip: str
    ) -> list[str]:
        if user.role.value != "SUPER_ADMIN":
            raise HTTPException(status_code=403, detail="Forbidden")
        if user.totp_enabled:
            raise HTTPException(status_code=400, detail="TOTP already enabled")
        secret = self._decrypt_secret(user)
        totp = pyotp.TOTP(secret)
        if not totp.verify(code, valid_window=self._settings.totp_valid_window):
            self._record_failure(db, user.id, ip)
            db.commit()
            raise HTTPException(status_code=401, detail="Invalid TOTP code")
        user.totp_enabled_at = datetime.now(timezone.utc)
        user.totp_last_used_step = None
        codes = generate_recovery_codes()
        db.execute(
            delete(UserTotpRecoveryCode).where(UserTotpRecoveryCode.user_id == user.id)
        )
        for plain in codes:
            db.add(
                UserTotpRecoveryCode(
                    user_id=user.id,
                    code_hash=hash_recovery_code(plain, self._settings.secret_key),
                )
            )
        self._clear_attempts(db, user.id, ip)
        self._audit.totp_enabled(db, user.id, ip)
        db.commit()
        return codes

    def _verify_code(self, user: User, secret: str, code: str) -> bool:
        totp = pyotp.TOTP(secret)
        if not totp.verify(code, valid_window=self._settings.totp_valid_window):
            return False
        step = int(datetime.now(timezone.utc).timestamp()) // 30
        if user.totp_last_used_step is not None and step <= user.totp_last_used_step:
            return False
        user.totp_last_used_step = step
        return True

    def verify_login_code(
        self, db: Session, user: User, code: str, ip: str
    ) -> None:
        self._check_rate_limit(db, user.id, ip)
        if not user.totp_enabled:
            raise HTTPException(status_code=400, detail="TOTP not enabled")
        secret = self._decrypt_secret(user)
        if not self._verify_code(user, secret, code):
            self._record_failure(db, user.id, ip)
            db.commit()
            raise HTTPException(status_code=401, detail="Invalid TOTP code")
        self._clear_attempts(db, user.id, ip)
        db.commit()

    def verify_recovery_code(
        self, db: Session, user: User, code: str, ip: str
    ) -> None:
        self._check_rate_limit(db, user.id, ip)
        code_hash = hash_recovery_code(code.strip(), self._settings.secret_key)
        row = db.scalar(
            select(UserTotpRecoveryCode).where(
                UserTotpRecoveryCode.user_id == user.id,
                UserTotpRecoveryCode.code_hash == code_hash,
                UserTotpRecoveryCode.used_at.is_(None),
            )
        )
        if row is None:
            self._record_failure(db, user.id, ip)
            db.commit()
            raise HTTPException(status_code=401, detail="Invalid recovery code")
        row.used_at = datetime.now(timezone.utc)
        self._clear_attempts(db, user.id, ip)
        self._audit.totp_recovery_used(db, user.id, ip)
        db.commit()

    def disable(
        self, db: Session, user: User, password: str, code: str, ip: str
    ) -> None:
        if not verify_password(password, user.password_hash):
            raise HTTPException(status_code=401, detail="Invalid credentials")
        if user.totp_enabled:
            secret = self._decrypt_secret(user)
            if not self._verify_code(user, secret, code):
                raise HTTPException(status_code=401, detail="Invalid TOTP code")
        user.totp_secret_encrypted = None
        user.totp_enabled_at = None
        user.totp_last_used_step = None
        db.execute(
            delete(UserTotpRecoveryCode).where(UserTotpRecoveryCode.user_id == user.id)
        )
        self._audit.totp_disabled(db, user.id, ip)
        db.commit()

    def regenerate_recovery_codes(
        self, db: Session, user: User, password: str, code: str, ip: str
    ) -> list[str]:
        if not verify_password(password, user.password_hash):
            raise HTTPException(status_code=401, detail="Invalid credentials")
        if not user.totp_enabled:
            raise HTTPException(status_code=400, detail="TOTP not enabled")
        secret = self._decrypt_secret(user)
        if not self._verify_code(user, secret, code):
            raise HTTPException(status_code=401, detail="Invalid TOTP code")
        codes = generate_recovery_codes()
        db.execute(
            delete(UserTotpRecoveryCode).where(UserTotpRecoveryCode.user_id == user.id)
        )
        for plain in codes:
            db.add(
                UserTotpRecoveryCode(
                    user_id=user.id,
                    code_hash=hash_recovery_code(plain, self._settings.secret_key),
                )
            )
        db.commit()
        return codes
