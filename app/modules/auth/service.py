from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.network import is_super_admin_source_allowed
from app.core.security import (
    generate_csrf_token,
    generate_session_token,
    hash_session_token,
    session_expires_at,
    verify_password,
)
from app.models.session import UserSession
from app.models.user import User, UserRole
from app.modules.audit.service import AuditService
from app.modules.auth.repository import AuthRepository

GENERIC_AUTH_ERROR = "Invalid login credentials."


class AuthService:
    def __init__(
        self,
        settings: Settings,
        repository: AuthRepository | None = None,
        audit: AuditService | None = None,
    ) -> None:
        self._settings = settings
        self._repo = repository or AuthRepository()
        self._audit = audit or AuditService()

    def _attempt_key(self, login_id: str, ip: str) -> str:
        return f"{login_id.lower()}:{ip}"

    def _check_rate_limit(self, db: Session, login_id: str, ip: str) -> None:
        key = self._attempt_key(login_id, ip)
        now = datetime.now(timezone.utc)
        row = self._repo.get_login_attempt(db, key)
        if row is None:
            return
        window = timedelta(minutes=self._settings.login_window_minutes)
        if now - row.window_started_at > window:
            return
        if row.failed_count >= self._settings.login_max_attempts:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many login attempts. Try again later.",
            )

    def _record_failed_attempt(self, db: Session, login_id: str, ip: str) -> None:
        key = self._attempt_key(login_id, ip)
        now = datetime.now(timezone.utc)
        row = self._repo.get_login_attempt(db, key)
        window = timedelta(minutes=self._settings.login_window_minutes)
        if row is None or now - row.window_started_at > window:
            self._repo.upsert_login_attempt(db, key, 1, now)
        else:
            self._repo.upsert_login_attempt(db, key, row.failed_count + 1, row.window_started_at)
        self._audit.login_failure(db, ip, login_id)

    def _clear_attempts(self, db: Session, login_id: str, ip: str) -> None:
        key = self._attempt_key(login_id, ip)
        row = self._repo.get_login_attempt(db, key)
        if row:
            row.failed_count = 0
            row.window_started_at = datetime.now(timezone.utc)

    def _enforce_super_admin_source(self, user: User, client_ip: str) -> None:
        if user.role != UserRole.SUPER_ADMIN:
            return
        if not self._settings.super_admin_loopback_only:
            return
        if self._settings.app_env == "test" and client_ip in ("testclient", "127.0.0.1"):
            return
        if not is_super_admin_source_allowed(client_ip, self._settings):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Super admin access is restricted to trusted local sources.",
            )

    def _initial_session_mfa_complete(self, user: User) -> bool:
        return True

    def login(
        self,
        db: Session,
        login_id: str,
        password: str,
        ip: str,
        user_agent: str | None,
        client_ip: str,
    ) -> tuple[str, str, User, bool]:
        self._check_rate_limit(db, login_id, ip)
        user = self._repo.get_user_by_login_id(db, login_id)
        if user is None or not verify_password(password, user.password_hash):
            self._record_failed_attempt(db, login_id, ip)
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=GENERIC_AUTH_ERROR,
            )
        if not user.is_active:
            self._record_failed_attempt(db, login_id, ip)
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=GENERIC_AUTH_ERROR,
            )
        self._enforce_super_admin_source(user, client_ip)
        self._clear_attempts(db, login_id, ip)
        # Allow concurrent sessions (web + messenger, multiple devices).
        self._repo.prune_expired_sessions(db, user.id)
        self._repo.enforce_session_limit(db, user.id, self._settings.max_sessions_per_user)
        token = generate_session_token()
        token_hash = hash_session_token(token, self._settings.secret_key)
        expires = session_expires_at(self._settings)
        mfa_complete = self._initial_session_mfa_complete(user)
        self._repo.create_session(
            db,
            user.id,
            token_hash,
            expires,
            ip,
            user_agent,
            mfa_complete=mfa_complete,
        )
        self._repo.update_last_login(db, user)
        self._audit.login_success(db, user.id, ip, user.login_id)
        csrf = generate_csrf_token()
        db.commit()
        db.refresh(user)
        return token, csrf, user, mfa_complete

    def complete_mfa(
        self, db: Session, session: UserSession, user: User
    ) -> tuple[str, str]:
        token = generate_session_token()
        token_hash = hash_session_token(token, self._settings.secret_key)
        session.session_token_hash = token_hash
        session.expires_at = session_expires_at(self._settings)
        session.mfa_complete = True
        csrf = generate_csrf_token()
        db.commit()
        db.expunge(session)
        return token, csrf

    def logout(self, db: Session, raw_token: str | None) -> None:
        if not raw_token:
            return
        token_hash = hash_session_token(raw_token, self._settings.secret_key)
        session = self._repo.get_session_by_token_hash(db, token_hash)
        if session:
            self._repo.delete_session(db, session)
            db.commit()

    def resolve_session(
        self, db: Session, raw_token: str | None
    ) -> tuple[UserSession, User] | None:
        if not raw_token:
            return None
        token_hash = hash_session_token(raw_token, self._settings.secret_key)
        session = self._repo.get_session_by_token_hash(db, token_hash)
        if session is None:
            return None
        if session.expires_at < datetime.now(timezone.utc):
            self._repo.delete_session(db, session)
            db.commit()
            return None
        user = self._repo.get_user_by_id(db, session.user_id)
        if user is None or not user.is_active:
            self._repo.delete_session(db, session)
            db.commit()
            return None
        now = datetime.now(timezone.utc)
        session.last_seen_at = now
        session.expires_at = session_expires_at(self._settings)
        if user.role == UserRole.SUPER_ADMIN and not session.mfa_complete:
            session.mfa_complete = True
        db.commit()
        return session, user
