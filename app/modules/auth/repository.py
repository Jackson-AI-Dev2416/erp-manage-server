import uuid
from datetime import datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models.login_attempt import LoginAttempt
from app.models.session import UserSession
from app.models.user import User, UserRole


class AuthRepository:
    def get_user_by_login_id(self, db: Session, login_id: str) -> User | None:
        return db.scalar(select(User).where(User.login_id == login_id))

    def get_user_by_id(self, db: Session, user_id: uuid.UUID) -> User | None:
        return db.get(User, user_id)

    def count_super_admins(self, db: Session) -> int:
        from sqlalchemy import func

        return db.scalar(
            select(func.count())
            .select_from(User)
            .where(User.role == UserRole.SUPER_ADMIN)
        ) or 0

    def count_active_super_admins(self, db: Session) -> int:
        from sqlalchemy import func

        return db.scalar(
            select(func.count())
            .select_from(User)
            .where(
                User.role == UserRole.SUPER_ADMIN,
                User.is_active.is_(True),
            )
        ) or 0

    def list_users(self, db: Session) -> list[User]:
        return list(db.scalars(select(User).order_by(User.login_id)))

    def update_user_fields(self, db: Session, user: User) -> None:
        db.add(user)

    def create_user(
        self,
        db: Session,
        login_id: str,
        display_name: str,
        password_hash: str,
        role: UserRole,
        must_change_password: bool = False,
    ) -> User:
        user = User(
            login_id=login_id,
            display_name=display_name,
            password_hash=password_hash,
            role=role,
            is_active=True,
            must_change_password=must_change_password,
        )
        db.add(user)
        db.flush()
        return user

    def update_last_login(self, db: Session, user: User) -> None:
        user.last_login_at = datetime.now(timezone.utc)

    def create_session(
        self,
        db: Session,
        user_id: uuid.UUID,
        token_hash: str,
        expires_at: datetime,
        ip_address: str | None,
        user_agent: str | None,
        mfa_complete: bool = True,
    ) -> UserSession:
        row = UserSession(
            user_id=user_id,
            session_token_hash=token_hash,
            expires_at=expires_at,
            ip_address=ip_address,
            user_agent=user_agent,
            mfa_complete=mfa_complete,
        )
        db.add(row)
        db.flush()
        return row

    def get_session_by_token_hash(
        self, db: Session, token_hash: str
    ) -> UserSession | None:
        return db.scalar(
            select(UserSession).where(UserSession.session_token_hash == token_hash)
        )

    def delete_session(self, db: Session, session: UserSession) -> None:
        db.delete(session)

    def delete_user_sessions(self, db: Session, user_id: uuid.UUID) -> None:
        db.execute(delete(UserSession).where(UserSession.user_id == user_id))

    def prune_expired_sessions(self, db: Session, user_id: uuid.UUID) -> None:
        now = datetime.now(timezone.utc)
        db.execute(
            delete(UserSession).where(
                UserSession.user_id == user_id,
                UserSession.expires_at < now,
            )
        )

    def enforce_session_limit(self, db: Session, user_id: uuid.UUID, max_sessions: int) -> None:
        if max_sessions <= 0:
            return
        rows = list(
            db.scalars(
                select(UserSession)
                .where(UserSession.user_id == user_id)
                .order_by(UserSession.created_at.desc())
            ).all()
        )
        if len(rows) < max_sessions:
            return
        for row in rows[max_sessions - 1 :]:
            db.delete(row)

    def get_login_attempt(self, db: Session, attempt_key: str) -> LoginAttempt | None:
        return db.scalar(
            select(LoginAttempt).where(LoginAttempt.attempt_key == attempt_key)
        )

    def upsert_login_attempt(
        self, db: Session, attempt_key: str, failed_count: int, window_start: datetime
    ) -> None:
        row = self.get_login_attempt(db, attempt_key)
        if row is None:
            db.add(
                LoginAttempt(
                    attempt_key=attempt_key,
                    failed_count=failed_count,
                    window_started_at=window_start,
                )
            )
        else:
            row.failed_count = failed_count
            row.window_started_at = window_start
