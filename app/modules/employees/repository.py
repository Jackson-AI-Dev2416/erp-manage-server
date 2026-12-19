import uuid

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.models.employee_family import EmployeeFamilyMember
from app.models.employee_profile import EmployeeProfile
from app.models.employee_sensitive import EmployeeProfileSensitive
from app.models.user import User


class EmployeeProfileRepository:
    def get_by_user_id(self, db: Session, user_id: uuid.UUID) -> EmployeeProfile | None:
        return db.scalar(
            select(EmployeeProfile).where(EmployeeProfile.user_id == user_id)
        )

    def get_sensitive(
        self, db: Session, profile_id: uuid.UUID
    ) -> EmployeeProfileSensitive | None:
        return db.get(EmployeeProfileSensitive, profile_id)

    def ensure_sensitive_row(
        self, db: Session, profile_id: uuid.UUID
    ) -> EmployeeProfileSensitive:
        row = self.get_sensitive(db, profile_id)
        if row is None:
            row = EmployeeProfileSensitive(profile_id=profile_id)
            db.add(row)
            db.flush()
        return row

    def list_filtered(
        self,
        db: Session,
        q: str | None,
        is_active: bool | None,
        sort: str,
        order: str,
    ) -> list[tuple[EmployeeProfile, User]]:
        stmt = select(EmployeeProfile, User).join(
            User, User.id == EmployeeProfile.user_id
        )
        if is_active is not None:
            stmt = stmt.where(User.is_active == is_active)
        if q:
            like = f"%{q}%"
            stmt = stmt.where(
                or_(
                    User.display_name.ilike(like),
                    User.login_id.ilike(like),
                    EmployeeProfile.major.ilike(like),
                    EmployeeProfile.skills.ilike(like),
                )
            )
        sort_col = {
            "display_name": User.display_name,
            "hire_date": EmployeeProfile.hire_date,
            "updated_at": EmployeeProfile.updated_at,
            "login_id": User.login_id,
            "display_order": EmployeeProfile.display_order,
        }.get(sort, EmployeeProfile.display_order)
        if order == "desc":
            stmt = stmt.order_by(sort_col.desc())
        else:
            stmt = stmt.order_by(sort_col.asc())
        return list(db.execute(stmt).all())

    def list_family(self, db: Session, profile_id: uuid.UUID) -> list[EmployeeFamilyMember]:
        return list(
            db.scalars(
                select(EmployeeFamilyMember)
                .where(EmployeeFamilyMember.profile_id == profile_id)
                .order_by(EmployeeFamilyMember.sort_order, EmployeeFamilyMember.id)
            ).all()
        )

    def replace_family(
        self,
        db: Session,
        profile_id: uuid.UUID,
        members: list[dict],
    ) -> None:
        db.execute(
            delete(EmployeeFamilyMember).where(
                EmployeeFamilyMember.profile_id == profile_id
            )
        )
        for i, m in enumerate(members):
            db.add(
                EmployeeFamilyMember(
                    profile_id=profile_id,
                    relation=m["relation"],
                    name=m["name"],
                    birth_date=m.get("birth_date"),
                    job_title=m.get("job_title"),
                    sort_order=i,
                )
            )

    def create(
        self,
        db: Session,
        user_id: uuid.UUID,
        *,
        major: str | None,
        skills: str | None,
        hire_date,
        notes: str | None,
        gender: str | None,
        blood_type: str | None,
        height_cm: str | None,
        weight_kg: str | None,
        home_address: str | None,
        hobby: str | None,
        disease_relation: str | None,
        display_order: int,
    ) -> EmployeeProfile:
        row = EmployeeProfile(
            user_id=user_id,
            major=major,
            skills=skills,
            hire_date=hire_date,
            notes=notes,
            gender=gender,
            blood_type=blood_type,
            height_cm=height_cm,
            weight_kg=weight_kg,
            home_address=home_address,
            hobby=hobby,
            disease_relation=disease_relation,
            display_order=display_order,
        )
        db.add(row)
        db.flush()
        return row

    def max_display_order(self, db: Session) -> int:
        value = db.scalar(select(func.max(EmployeeProfile.display_order)))
        return int(value or 0)

    def save(self, db: Session, profile: EmployeeProfile) -> None:
        db.add(profile)

    def delete(self, db: Session, profile: EmployeeProfile) -> None:
        db.delete(profile)

    def list_users_without_profile(self, db: Session) -> list[User]:
        subq = select(EmployeeProfile.user_id)
        return list(
            db.scalars(
                select(User)
                .where(User.id.not_in(subq))
                .order_by(User.display_name, User.login_id)
            ).all()
        )
