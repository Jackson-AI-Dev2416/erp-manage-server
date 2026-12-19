import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.deps import OrgAdminUser, get_client_ip_dep, verify_csrf
from app.core.database import get_db
from app.models.user import User
from app.modules.users.service import UsersService
from app.schemas.users import (
    CreateUserRequest,
    ResetPasswordRequest,
    UpdateUserRequest,
    UserListItem,
)

router = APIRouter(prefix="/users", tags=["users"])


def get_users_service() -> UsersService:
    return UsersService()


def _to_item(user: User) -> UserListItem:
    return UserListItem(
        id=str(user.id),
        login_id=user.login_id,
        display_name=user.display_name,
        role=user.role.value,
        is_active=user.is_active,
    )


@router.get("", response_model=list[UserListItem])
def list_users(
    _: OrgAdminUser,
    db: Session = Depends(get_db),
    svc: UsersService = Depends(get_users_service),
) -> list[UserListItem]:
    return [_to_item(u) for u in svc.list_users(db)]


@router.post("", response_model=UserListItem, status_code=status.HTTP_201_CREATED)
def create_user(
    body: CreateUserRequest,
    actor: OrgAdminUser,
    db: Session = Depends(get_db),
    ip: str = Depends(get_client_ip_dep),
    _: None = Depends(verify_csrf),
    svc: UsersService = Depends(get_users_service),
) -> UserListItem:
    user = svc.create_user(
        db,
        actor,
        body.login_id,
        body.display_name,
        body.password,
        body.role,
        ip,
    )
    return _to_item(user)


@router.patch("/{user_id}", response_model=UserListItem)
def update_user(
    user_id: uuid.UUID,
    body: UpdateUserRequest,
    actor: OrgAdminUser,
    db: Session = Depends(get_db),
    ip: str = Depends(get_client_ip_dep),
    _: None = Depends(verify_csrf),
    svc: UsersService = Depends(get_users_service),
) -> UserListItem:
    user = svc.update_user(
        db,
        actor,
        user_id,
        body.display_name,
        body.role,
        body.is_active,
        ip,
    )
    return _to_item(user)


@router.post("/{user_id}/reset-password", status_code=status.HTTP_204_NO_CONTENT)
def reset_password(
    user_id: uuid.UUID,
    body: ResetPasswordRequest,
    actor: OrgAdminUser,
    db: Session = Depends(get_db),
    ip: str = Depends(get_client_ip_dep),
    _: None = Depends(verify_csrf),
    svc: UsersService = Depends(get_users_service),
) -> None:
    svc.reset_password(db, actor, user_id, body.new_password, ip)
