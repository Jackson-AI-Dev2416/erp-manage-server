from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.api.deps import (
    CurrentUser,
    get_auth_service,
    get_client_ip_dep,
    get_resolved_session,
    get_session_token,
    get_users_service,
    verify_csrf,
)
from app.modules.users.service import UsersService
from app.schemas.users import ChangePasswordRequest
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.security import generate_csrf_token
from app.models.user import User
from app.modules.auth.service import AuthService
from app.schemas.auth import CsrfResponse, LoginRequest, UserMeResponse

router = APIRouter(prefix="/auth", tags=["auth"])


def _set_session_cookie(response: Response, token: str, settings: Settings) -> None:
    response.set_cookie(
        key=settings.session_cookie_name,
        value=token,
        httponly=True,
        secure=settings.effective_cookie_secure(),
        samesite="lax",
        max_age=settings.session_ttl_hours * 3600,
        path="/",
    )


def _set_csrf_cookie(response: Response, csrf: str, settings: Settings) -> None:
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=csrf,
        httponly=False,
        secure=settings.effective_cookie_secure(),
        samesite="lax",
        max_age=settings.session_ttl_hours * 3600,
        path="/",
    )


def _clear_auth_cookies(response: Response, settings: Settings) -> None:
    response.delete_cookie(settings.session_cookie_name, path="/")
    response.delete_cookie(settings.csrf_cookie_name, path="/")


def _user_me(user: User, mfa_complete: bool) -> UserMeResponse:
    return UserMeResponse(
        id=str(user.id),
        login_id=user.login_id,
        display_name=user.display_name,
        role=user.role.value,
        mfa_complete=mfa_complete,
        must_change_password=user.must_change_password,
    )


@router.get("/csrf", response_model=CsrfResponse)
def get_csrf(
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings),
) -> CsrfResponse:
    token = request.cookies.get(settings.csrf_cookie_name) or generate_csrf_token()
    _set_csrf_cookie(response, token, settings)
    return CsrfResponse(csrf_token=token)


@router.post("/login", response_model=UserMeResponse)
def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    auth: AuthService = Depends(get_auth_service),
    settings: Settings = Depends(get_settings),
    _: None = Depends(verify_csrf),
) -> UserMeResponse:
    client_ip = get_client_ip_dep(request, settings)
    token, csrf, user, mfa_complete = auth.login(
        db,
        body.login_id.strip(),
        body.password,
        client_ip,
        request.headers.get("user-agent"),
        client_ip,
    )
    _set_session_cookie(response, token, settings)
    _set_csrf_cookie(response, csrf, settings)
    return _user_me(user, mfa_complete)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    response: Response,
    db: Session = Depends(get_db),
    auth: AuthService = Depends(get_auth_service),
    settings: Settings = Depends(get_settings),
    token: str | None = Depends(get_session_token),
    _: None = Depends(verify_csrf),
) -> None:
    auth.logout(db, token)
    _clear_auth_cookies(response, settings)


@router.get("/me", response_model=UserMeResponse)
def me(
    resolved: tuple | None = Depends(get_resolved_session),
) -> UserMeResponse:
    if resolved is None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    session, user = resolved
    return _user_me(user, session.mfa_complete)


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    body: ChangePasswordRequest,
    user: CurrentUser,
    db: Session = Depends(get_db),
    ip: str = Depends(get_client_ip_dep),
    _: None = Depends(verify_csrf),
    svc: UsersService = Depends(get_users_service),
) -> None:
    svc.change_own_password(
        db, user, body.current_password, body.new_password, ip
    )


@router.get("/session-check")
def session_check(
    resolved: tuple | None = Depends(get_resolved_session),
) -> dict[str, bool]:
    if resolved is None:
        return {"valid": False, "mfa_complete": False}
    session, _ = resolved
    return {"valid": True, "mfa_complete": session.mfa_complete}
