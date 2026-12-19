import secrets
from typing import Annotated

from fastapi import Cookie, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.network import get_client_ip
from app.core.security import hash_session_token
from app.models.session import UserSession
from app.models.user import User, UserRole
from app.modules.audit.service import AuditService
from app.modules.auth.repository import AuthRepository
from app.modules.auth.service import AuthService
from app.modules.users.service import UsersService


def get_auth_service(
    settings: Settings = Depends(get_settings),
) -> AuthService:
    return AuthService(settings, AuthRepository())


def get_audit_service() -> AuditService:
    return AuditService()


def get_users_service() -> UsersService:
    return UsersService()


def get_client_ip_dep(
    request: Request, settings: Settings = Depends(get_settings)
) -> str:
    return get_client_ip(request, settings)


def get_session_token(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> str | None:
    return request.cookies.get(settings.session_cookie_name)


def get_resolved_session(
    db: Session = Depends(get_db),
    token: str | None = Depends(get_session_token),
    auth: AuthService = Depends(get_auth_service),
) -> tuple[UserSession, User] | None:
    return auth.resolve_session(db, token)


def get_current_user_optional(
    resolved: tuple[UserSession, User] | None = Depends(get_resolved_session),
) -> User | None:
    if resolved is None:
        return None
    _, user = resolved
    return user


def get_current_user(
    user: User | None = Depends(get_current_user_optional),
) -> User:
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
        )
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def get_current_session(
    resolved: tuple[UserSession, User] | None = Depends(get_resolved_session),
) -> UserSession:
    if resolved is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
        )
    session, _ = resolved
    return session


CurrentSession = Annotated[UserSession, Depends(get_current_session)]


def verify_csrf(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> None:
    header = request.headers.get("x-csrf-token")
    cookie = request.cookies.get(settings.csrf_cookie_name)
    if not header or not cookie or not secrets.compare_digest(header, cookie):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="CSRF validation failed",
        )


def require_mfa_complete(
    session: UserSession = Depends(get_current_session),
    user: User = Depends(get_current_user),
) -> User:
    if user.role == UserRole.SUPER_ADMIN and not session.mfa_complete:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="MFA verification required",
        )
    return user


MfaCompleteUser = Annotated[User, Depends(require_mfa_complete)]


def require_roles(*roles: UserRole):
    def _dep(user: User = Depends(require_mfa_complete)) -> User:
        if user.role not in roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden",
            )
        return user

    return _dep


SuperAdminUser = Annotated[User, Depends(require_roles(UserRole.SUPER_ADMIN))]

OrgAdminUser = Annotated[
    User,
    Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.EMPLOYEE_ADMIN)),
]


def get_token_hash_for_logout(
    token: str | None,
    settings: Settings = Depends(get_settings),
) -> str | None:
    if not token:
        return None
    return hash_session_token(token, settings.secret_key)
