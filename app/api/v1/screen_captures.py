import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, SuperAdminUser, verify_csrf
from app.core.database import get_db
from app.modules.screen_capture.service import ScreenCaptureService

router = APIRouter(prefix="/screen-captures", tags=["screen-captures"])


def get_service() -> ScreenCaptureService:
    return ScreenCaptureService()


@router.get("/policy", response_model=dict)
def get_policy(
    _user: CurrentUser,
    db: Session = Depends(get_db),
    svc: ScreenCaptureService = Depends(get_service),
) -> dict:
    return svc.get_policy(db, user=_user)


@router.post("", dependencies=[Depends(verify_csrf)])
async def upload_captures(
    user: CurrentUser,
    db: Session = Depends(get_db),
    svc: ScreenCaptureService = Depends(get_service),
    captured_at: str = Form(...),
    manifest: str = Form(...),
    files: list[UploadFile] = File(...),
) -> dict:
    try:
        ts = datetime.fromisoformat(captured_at.replace("Z", "+00:00"))
    except ValueError as exc:
        from fastapi import HTTPException

        raise HTTPException(status_code=400, detail="invalid captured_at") from exc
    return await svc.upload_batch(
        db, user, captured_at=ts, manifest_json=manifest, files=files
    )
