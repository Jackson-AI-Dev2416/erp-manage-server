from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import MfaCompleteUser
from app.core.database import get_db
from app.modules.employees.service import EmployeeProfileService
from app.schemas.dashboard import BirthdayReminderResponse

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


def get_employee_service() -> EmployeeProfileService:
    return EmployeeProfileService()


@router.get("/birthday-reminders", response_model=BirthdayReminderResponse)
def list_birthday_reminders(
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: EmployeeProfileService = Depends(get_employee_service),
) -> BirthdayReminderResponse:
    items = svc.birthday_reminders(db, actor)
    return BirthdayReminderResponse(items=items)
