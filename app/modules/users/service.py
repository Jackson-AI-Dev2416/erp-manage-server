import uuid

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core.passwords import INITIAL_EMPLOYEE_PASSWORD
from app.core.security import hash_password, verify_password
from app.models.user import User, UserRole
from app.modules.audit.service import AuditService
from app.modules.auth.repository import AuthRepository
from app.modules.employees.repository import EmployeeProfileRepository


class UsersService:
    def __init__(
        self,
        repository: AuthRepository | None = None,
        audit: AuditService | None = None,
    ) -> None:
        self._repo = repository or AuthRepository()
        self._audit = audit or AuditService()
        self._profiles = EmployeeProfileRepository()

    def _ensure_actor_can_manage_target(self, actor: User, target: User) -> None:
        if target.role == UserRole.SUPER_ADMIN and actor.role != UserRole.SUPER_ADMIN:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")

    def _ensure_role_assignable(self, actor: User, role: UserRole) -> None:
        if actor.role == UserRole.EMPLOYEE_ADMIN and role == UserRole.SUPER_ADMIN:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")

    def list_users(self, db: Session) -> list[User]:
        return self._repo.list_users(db)

    def create_user(
        self,
        db: Session,
        actor: User,
        login_id: str,
        display_name: str,
        password: str | None,
        role: UserRole,
        ip: str,
    ) -> User:
        self._ensure_role_assignable(actor, role)
        normalized_login = login_id.strip()
        raw = (password or "").strip() or INITIAL_EMPLOYEE_PASSWORD
        if len(raw) < 8:
            raise HTTPException(
                status_code=400, detail="Password must be at least 8 characters"
            )
        use_initial = password is None or not password.strip()
        password_hash = hash_password(raw)

        existing = self._repo.get_user_by_login_id(db, normalized_login)
        if existing is not None:
            if existing.is_active:
                raise HTTPException(status_code=409, detail="Login ID already exists")
            if self._profiles.get_by_user_id(db, existing.id) is not None:
                raise HTTPException(status_code=409, detail="Login ID already exists")
            self._ensure_actor_can_manage_target(actor, existing)
            existing.display_name = display_name.strip()
            existing.role = role
            existing.password_hash = password_hash
            existing.must_change_password = use_initial
            existing.is_active = True
            self._repo.update_user_fields(db, existing)
            self._repo.delete_user_sessions(db, existing.id)
            self._audit.user_created(db, actor.id, existing.id, ip, existing.login_id)
            db.commit()
            db.refresh(existing)
            return existing

        user = self._repo.create_user(
            db,
            login_id=normalized_login,
            display_name=display_name.strip(),
            password_hash=password_hash,
            role=role,
            must_change_password=use_initial,
        )
        self._audit.user_created(db, actor.id, user.id, ip, user.login_id)
        db.commit()
        db.refresh(user)
        return user

    def _get_or_404(self, db: Session, user_id: uuid.UUID) -> User:
        user = self._repo.get_user_by_id(db, user_id)
        if user is None:
            raise HTTPException(status_code=404, detail="User not found")
        return user

    def _guard_last_super_admin(
        self, db: Session, target: User, new_role: UserRole | None, deactivate: bool
    ) -> None:
        if target.role != UserRole.SUPER_ADMIN:
            return
        if deactivate or (new_role is not None and new_role != UserRole.SUPER_ADMIN):
            count = self._repo.count_active_super_admins(db)
            if count <= 1 and target.is_active:
                raise HTTPException(
                    status_code=400,
                    detail="Cannot remove or demote the last active super admin",
                )

    def update_user(
        self,
        db: Session,
        actor: User,
        user_id: uuid.UUID,
        display_name: str | None,
        role: UserRole | None,
        is_active: bool | None,
        ip: str,
    ) -> User:
        target = self._get_or_404(db, user_id)
        self._ensure_actor_can_manage_target(actor, target)
        if role is not None:
            self._ensure_role_assignable(actor, role)
        if target.id == actor.id and role is not None and role != actor.role:
            raise HTTPException(status_code=400, detail="Cannot change your own role")
        if target.id == actor.id and is_active is False:
            raise HTTPException(status_code=400, detail="Cannot deactivate yourself")
        if role is not None:
            self._guard_last_super_admin(db, target, role, False)
            if role != target.role:
                self._audit.user_role_changed(db, actor.id, target.id, ip, role.value)
                target.role = role
                self._repo.delete_user_sessions(db, target.id)
        if is_active is not None:
            self._guard_last_super_admin(db, target, None, not is_active)
            if not is_active and target.is_active:
                self._audit.user_deactivated(db, actor.id, target.id, ip)
                target.is_active = False
                self._repo.delete_user_sessions(db, target.id)
            elif is_active:
                target.is_active = True
        if display_name is not None:
            target.display_name = display_name.strip()
        self._repo.update_user_fields(db, target)
        db.commit()
        db.refresh(target)
        return target

    def reset_password(
        self,
        db: Session,
        actor: User,
        user_id: uuid.UUID,
        new_password: str | None,
        ip: str,
    ) -> None:
        target = self._get_or_404(db, user_id)
        self._ensure_actor_can_manage_target(actor, target)
        if new_password is None or not new_password.strip():
            raw = INITIAL_EMPLOYEE_PASSWORD
            target.must_change_password = True
        else:
            raw = new_password.strip()
            if len(raw) < 8:
                raise HTTPException(
                    status_code=400, detail="Password must be at least 8 characters"
                )
            target.must_change_password = True
        target.password_hash = hash_password(raw)
        self._audit.password_reset(db, actor.id, target.id, ip)
        self._repo.delete_user_sessions(db, target.id)
        db.commit()

    def change_own_password(
        self,
        db: Session,
        user: User,
        current_password: str | None,
        new_password: str,
        ip: str,
    ) -> None:
        if len(new_password) < 8:
            raise HTTPException(
                status_code=400, detail="Password must be at least 8 characters"
            )
        if new_password == INITIAL_EMPLOYEE_PASSWORD:
            raise HTTPException(
                status_code=400,
                detail="Choose a different password than the default initial password",
            )
        if not user.must_change_password:
            if current_password is None or not verify_password(
                current_password, user.password_hash
            ):
                raise HTTPException(
                    status_code=401, detail="Current password is incorrect"
                )
        user.password_hash = hash_password(new_password)
        user.must_change_password = False
        self._audit.password_reset(db, user.id, user.id, ip)
        self._repo.update_user_fields(db, user)
        db.commit()
