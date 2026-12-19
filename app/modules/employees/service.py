import io
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from fastapi import HTTPException, status
from openpyxl import Workbook
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.field_encryption import (
    FieldEncryptionError,
    decrypt_field,
    encrypt_field,
    encryption_available,
)
from app.models.employee_family import EmployeeFamilyMember
from app.models.employee_profile import EmployeeProfile
from app.models.finance import FinanceCounterparty
from app.models.user import User, UserRole
from app.modules.auth.repository import AuthRepository
from app.modules.audit.service import AuditService
from app.modules.employees.audit import record_profile_event
from app.modules.employees.repository import EmployeeProfileRepository
from app.modules.finance.dates import company_today
from app.modules.system.company_timezone import get_company_timezone
from app.schemas.employees import EmployeeProfileCreate, EmployeeProfileUpdate


@dataclass
class SensitiveBundle:
    birth_date: date | None = None
    phone_1: str | None = None
    phone_2: str | None = None
    phone_3: str | None = None


class EmployeeProfileService:
    def __init__(
        self,
        repository: EmployeeProfileRepository | None = None,
        user_repo: AuthRepository | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._repo = repository or EmployeeProfileRepository()
        self._users = user_repo or AuthRepository()
        self._settings = settings or get_settings()
        self._audit = AuditService()

    def _can_manage(self, actor: User) -> bool:
        return actor.role in (UserRole.SUPER_ADMIN, UserRole.EMPLOYEE_ADMIN)

    def _get_user_or_404(self, db: Session, user_id: uuid.UUID) -> User:
        user = self._users.get_user_by_id(db, user_id)
        if user is None:
            raise HTTPException(status_code=404, detail="User not found")
        return user

    def _sensitive_requested(self, fields_set: set[str], body: object) -> bool:
        keys = {
            "birth_date",
            "phone_1",
            "phone_2",
            "phone_3",
            "contact",
        }
        if fields_set.intersection(keys):
            return True
        if isinstance(body, EmployeeProfileCreate):
            return (
                body.birth_date is not None
                or body.phone_1
                or body.phone_2
                or body.phone_3
            )
        return False

    def _require_encryption(self, fields_set: set[str], body: object) -> None:
        if self._sensitive_requested(fields_set, body) and not encryption_available(
            self._settings
        ):
            raise HTTPException(
                status_code=503,
                detail="Sensitive employee fields are unavailable: encryption key not configured",
            )

    def _load_sensitive(
        self, db: Session, profile: EmployeeProfile, include_sensitive: bool
    ) -> SensitiveBundle:
        if not include_sensitive:
            return SensitiveBundle()
        row = self._repo.get_sensitive(db, profile.id)
        if row is None:
            return SensitiveBundle()
        try:
            birth: date | None = None
            if row.birth_date_encrypted:
                birth = date.fromisoformat(
                    decrypt_field(row.birth_date_encrypted, self._settings)
                )
            p1 = (
                decrypt_field(row.contact_encrypted, self._settings)
                if row.contact_encrypted
                else None
            )
            p2 = (
                decrypt_field(row.phone2_encrypted, self._settings)
                if row.phone2_encrypted
                else None
            )
            p3 = (
                decrypt_field(row.phone3_encrypted, self._settings)
                if row.phone3_encrypted
                else None
            )
            return SensitiveBundle(birth_date=birth, phone_1=p1, phone_2=p2, phone_3=p3)
        except FieldEncryptionError:
            raise HTTPException(
                status_code=503,
                detail="Unable to decrypt sensitive employee fields",
            )

    def _save_sensitive(
        self,
        db: Session,
        profile: EmployeeProfile,
        bundle: SensitiveBundle,
        fields_set: set[str],
    ) -> None:
        if not fields_set.intersection(
            {"birth_date", "phone_1", "phone_2", "phone_3", "contact"}
        ):
            return
        row = self._repo.ensure_sensitive_row(db, profile.id)
        if "birth_date" in fields_set:
            row.birth_date_encrypted = (
                encrypt_field(bundle.birth_date.isoformat(), self._settings)
                if bundle.birth_date
                else None
            )
        if "phone_1" in fields_set or "contact" in fields_set:
            row.contact_encrypted = (
                encrypt_field(bundle.phone_1.strip(), self._settings)
                if bundle.phone_1
                else None
            )
        if "phone_2" in fields_set:
            row.phone2_encrypted = (
                encrypt_field(bundle.phone_2.strip(), self._settings)
                if bundle.phone_2
                else None
            )
        if "phone_3" in fields_set:
            row.phone3_encrypted = (
                encrypt_field(bundle.phone_3.strip(), self._settings)
                if bundle.phone_3
                else None
            )

    def _family_to_dict(self, members: list[EmployeeFamilyMember]) -> list[dict]:
        return [
            {
                "id": str(m.id),
                "relation": m.relation,
                "name": m.name,
                "birth_date": m.birth_date,
                "job_title": m.job_title,
            }
            for m in members
        ]

    def _to_response(
        self,
        profile: EmployeeProfile,
        user: User,
        sensitive: SensitiveBundle,
        family: list[EmployeeFamilyMember],
        mask_phones: bool = False,
    ) -> dict:
        def mask_phone(p: str | None) -> str | None:
            if not p or not mask_phones:
                return p
            return p[:2] + "***" if len(p) > 2 else "***"

        return {
            "id": str(profile.id),
            "user_id": str(profile.user_id),
            "display_name": user.display_name,
            "login_id": user.login_id,
            "role": user.role.value,
            "is_active": user.is_active,
            "gender": profile.gender,
            "hire_date": profile.hire_date,
            "birth_date": sensitive.birth_date,
            "blood_type": profile.blood_type,
            "height_cm": profile.height_cm,
            "weight_kg": profile.weight_kg,
            "home_address": profile.home_address,
            "phone_1": mask_phone(sensitive.phone_1),
            "phone_2": mask_phone(sensitive.phone_2),
            "phone_3": mask_phone(sensitive.phone_3),
            "hobby": profile.hobby,
            "disease_relation": profile.disease_relation,
            "notes": profile.notes,
            "family_members": self._family_to_dict(family),
            "major": profile.major,
            "skills": profile.skills,
            "display_order": profile.display_order,
            "created_at": profile.created_at,
            "updated_at": profile.updated_at,
        }

    def list_account_candidates(self, db: Session, actor: User) -> list[dict]:
        if not self._can_manage(actor):
            raise HTTPException(status_code=403, detail="Forbidden")
        users = self._repo.list_users_without_profile(db)
        return [
            {
                "id": str(u.id),
                "login_id": u.login_id,
                "display_name": u.display_name,
                "is_active": u.is_active,
            }
            for u in users
        ]

    def list_profiles(
        self,
        db: Session,
        actor: User,
        q: str | None,
        is_active: bool | None,
        sort: str,
        order: str,
        ip: str | None,
    ) -> list[dict]:
        if not self._can_manage(actor):
            raise HTTPException(status_code=403, detail="Forbidden")
        rows = self._repo.list_filtered(db, q, is_active, sort, order)
        out = []
        for p, u in rows:
            sens = self._load_sensitive(db, p, True)
            family = self._repo.list_family(db, p.id)
            out.append(self._to_response(p, u, sens, family))
        if rows:
            record_profile_event(
                db,
                rows[0][0].id,
                actor.id,
                "employee_profile.list",
                ip,
                f"count={len(rows)}",
            )
            db.commit()
        return out

    def get_profile_for_user(
        self, db: Session, actor: User, user_id: uuid.UUID, ip: str | None
    ) -> dict:
        if actor.role == UserRole.EMPLOYEE and actor.id != user_id:
            raise HTTPException(status_code=403, detail="Forbidden")
        if not self._can_manage(actor) and actor.id != user_id:
            raise HTTPException(status_code=403, detail="Forbidden")
        profile = self._repo.get_by_user_id(db, user_id)
        if profile is None:
            raise HTTPException(status_code=404, detail="Employee profile not found")
        user = self._get_user_or_404(db, user_id)
        include_sensitive = self._can_manage(actor) or actor.id == user_id
        sens = self._load_sensitive(db, profile, include_sensitive)
        family = self._repo.list_family(db, profile.id)
        mask = actor.role == UserRole.EMPLOYEE
        record_profile_event(
            db, profile.id, actor.id, "employee_profile.view", ip, f"user_id={user_id}"
        )
        db.commit()
        return self._to_response(profile, user, sens, family, mask_phones=mask)

    def next_display_order(self, db: Session, actor: User) -> dict:
        if not self._can_manage(actor):
            raise HTTPException(status_code=403, detail="Forbidden")
        return {"next": self._repo.max_display_order(db) + 1}

    def create_profile(
        self,
        db: Session,
        actor: User,
        body: EmployeeProfileCreate,
        ip: str | None,
    ) -> dict:
        if not self._can_manage(actor):
            raise HTTPException(status_code=403, detail="Forbidden")
        user = self._get_user_or_404(db, body.user_id)
        if body.display_name:
            user.display_name = body.display_name.strip()
            self._users.update_user_fields(db, user)
        if self._repo.get_by_user_id(db, body.user_id) is not None:
            raise HTTPException(
                status_code=409, detail="Employee profile already exists for this user"
            )
        fields_set = set(body.model_fields_set) | {
            "birth_date",
            "phone_1",
            "phone_2",
            "phone_3",
        }
        self._require_encryption(fields_set, body)
        bundle = SensitiveBundle(
            birth_date=body.birth_date,
            phone_1=body.phone_1,
            phone_2=body.phone_2,
            phone_3=body.phone_3,
        )
        if body.display_order is not None:
            display_order = body.display_order
        else:
            display_order = self._repo.max_display_order(db) + 1
        try:
            profile = self._repo.create(
                db,
                body.user_id,
                major=body.major,
                skills=body.skills,
                hire_date=body.hire_date,
                notes=body.notes,
                gender=body.gender,
                blood_type=body.blood_type,
                height_cm=body.height_cm,
                weight_kg=body.weight_kg,
                home_address=body.home_address,
                hobby=body.hobby,
                disease_relation=body.disease_relation,
                display_order=display_order,
            )
            self._save_sensitive(db, profile, bundle, fields_set)
            self._repo.replace_family(
                db,
                profile.id,
                [m.model_dump() for m in body.family_members],
            )
            record_profile_event(
                db, profile.id, actor.id, "employee_profile.created", ip, None
            )
            db.commit()
            db.refresh(profile)
        except FieldEncryptionError:
            db.rollback()
            raise HTTPException(status_code=503, detail="Encryption unavailable")
        except Exception:
            db.rollback()
            raise
        sens = self._load_sensitive(db, profile, True)
        family = self._repo.list_family(db, profile.id)
        return self._to_response(profile, user, sens, family)

    def delete_profile(
        self,
        db: Session,
        actor: User,
        user_id: uuid.UUID,
        ip: str | None,
    ) -> None:
        if not self._can_manage(actor):
            raise HTTPException(status_code=403, detail="Forbidden")
        if actor.id == user_id:
            raise HTTPException(status_code=400, detail="Cannot delete your own profile")
        profile = self._repo.get_by_user_id(db, user_id)
        if profile is None:
            raise HTTPException(status_code=404, detail="Employee profile not found")
        user = self._get_user_or_404(db, user_id)
        if user.role == UserRole.SUPER_ADMIN and actor.role != UserRole.SUPER_ADMIN:
            raise HTTPException(status_code=403, detail="Forbidden")
        if user.role == UserRole.SUPER_ADMIN and user.is_active:
            self._users_guard_last_super_admin(db, user)
        try:
            self._repo.delete(db, profile)
            if user.is_active:
                user.is_active = False
                self._users.delete_user_sessions(db, user.id)
                self._audit.user_deactivated(db, actor.id, user.id, ip or "")
            self._deactivate_finance_counterparty_for_user(db, user.id)
            self._users.update_user_fields(db, user)
            db.commit()
        except Exception:
            db.rollback()
            raise

    @staticmethod
    def _deactivate_finance_counterparty_for_user(db: Session, user_id: uuid.UUID) -> None:
        row = db.scalars(
            select(FinanceCounterparty).where(FinanceCounterparty.linked_user_id == user_id)
        ).first()
        if row is not None and row.is_active:
            row.is_active = False
            db.flush()

    def _users_guard_last_super_admin(self, db: Session, target: User) -> None:
        count = self._users.count_active_super_admins(db)
        if count <= 1 and target.is_active and target.role == UserRole.SUPER_ADMIN:
            raise HTTPException(
                status_code=400,
                detail="Cannot remove the last active super admin",
            )

    def update_profile(
        self,
        db: Session,
        actor: User,
        user_id: uuid.UUID,
        body: EmployeeProfileUpdate,
        ip: str | None,
    ) -> dict:
        if not self._can_manage(actor):
            raise HTTPException(status_code=403, detail="Forbidden")
        profile = self._repo.get_by_user_id(db, user_id)
        if profile is None:
            raise HTTPException(status_code=404, detail="Employee profile not found")
        user = self._get_user_or_404(db, user_id)
        fields_set = set(body.model_fields_set)
        self._require_encryption(fields_set, body)
        if "display_name" in fields_set and body.display_name:
            user.display_name = body.display_name.strip()
            self._users.update_user_fields(db, user)
        if "login_id" in fields_set:
            new_login = (body.login_id or "").strip()
            if len(new_login) < 2 or len(new_login) > 64:
                raise HTTPException(status_code=400, detail="ID는 2~64자여야 합니다.")
            if new_login != user.login_id:
                taken = self._users.get_user_by_login_id(db, new_login)
                if taken is not None and taken.id != user.id:
                    raise HTTPException(status_code=409, detail="이미 사용 중인 ID입니다.")
                user.login_id = new_login
                self._users.update_user_fields(db, user)
        for attr in (
            "gender",
            "blood_type",
            "height_cm",
            "weight_kg",
            "home_address",
            "hobby",
            "disease_relation",
            "major",
            "skills",
            "hire_date",
            "notes",
            "display_order",
        ):
            if attr in fields_set:
                setattr(profile, attr, getattr(body, attr))
        profile.updated_at = datetime.now(timezone.utc)
        sens = self._load_sensitive(db, profile, True)
        if "birth_date" in fields_set:
            sens.birth_date = body.birth_date
        if "phone_1" in fields_set:
            sens.phone_1 = body.phone_1
        if "phone_2" in fields_set:
            sens.phone_2 = body.phone_2
        if "phone_3" in fields_set:
            sens.phone_3 = body.phone_3
        try:
            self._save_sensitive(
                db,
                profile,
                sens,
                fields_set
                | {"phone_1", "phone_2", "phone_3", "birth_date"},
            )
            if "family_members" in fields_set and body.family_members is not None:
                self._repo.replace_family(
                    db,
                    profile.id,
                    [m.model_dump() for m in body.family_members],
                )
            self._repo.save(db, profile)
            record_profile_event(
                db,
                profile.id,
                actor.id,
                "employee_profile.updated",
                ip,
                ",".join(sorted(fields_set)),
            )
            db.commit()
            db.refresh(profile)
        except FieldEncryptionError:
            db.rollback()
            raise HTTPException(status_code=503, detail="Encryption unavailable")
        except Exception:
            db.rollback()
            raise
        sens = self._load_sensitive(db, profile, True)
        family = self._repo.list_family(db, profile.id)
        return self._to_response(profile, user, sens, family)

    def export_excel(
        self,
        db: Session,
        actor: User,
        q: str | None,
        is_active: bool | None,
        ip: str | None,
    ) -> bytes:
        if not self._can_manage(actor):
            raise HTTPException(status_code=403, detail="Forbidden")
        rows = self._repo.list_filtered(db, q, is_active, "display_order", "asc")
        wb = Workbook()
        ws = wb.active
        ws.title = "employees"
        ws.append(
            [
                "display_name",
                "login_id",
                "is_active",
                "gender",
                "hire_date",
                "birth_date",
                "phone_1",
                "notes",
            ]
        )
        for p, u in rows:
            sens = self._load_sensitive(db, p, True)
            ws.append(
                [
                    u.display_name,
                    u.login_id,
                    u.is_active,
                    p.gender,
                    p.hire_date.isoformat() if p.hire_date else "",
                    sens.birth_date.isoformat() if sens.birth_date else "",
                    sens.phone_1 or "",
                    p.notes,
                ]
            )
        if rows:
            record_profile_event(
                db,
                rows[0][0].id,
                actor.id,
                "employee_profile.export",
                ip,
                f"rows={len(rows)}",
            )
            db.commit()
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()

    def birthday_reminders(self, db: Session, actor: User) -> list[dict]:
        today = company_today(get_company_timezone(db, self._settings.company_timezone))
        rows = self._repo.list_filtered(db, None, True, "display_order", "asc")
        items: list[dict] = []
        for profile, user in rows:
            sens = self._load_sensitive(db, profile, True)
            birth = sens.birth_date
            if birth is None:
                continue
            try:
                bday = date(today.year, birth.month, birth.day)
            except ValueError:
                bday = date(today.year, birth.month, 28)
            day_before = bday - timedelta(days=1)
            if today == bday:
                items.append({"display_name": user.display_name, "kind": "today"})
            elif today == day_before:
                items.append({"display_name": user.display_name, "kind": "day_before"})
        return items
