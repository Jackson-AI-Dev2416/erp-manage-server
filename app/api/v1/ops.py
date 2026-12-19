import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.api.deps import OrgAdminUser, get_client_ip_dep, verify_csrf
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.models.backup_run import BackupRunKind
from app.modules.ops.backup_service import BackupService
from app.modules.ops.restore_service import RestoreService

router = APIRouter(prefix="/ops", tags=["ops"])


def _backup_svc(settings: Settings = Depends(get_settings)) -> BackupService:
    return BackupService(settings)


def _restore_svc(settings: Settings = Depends(get_settings)) -> RestoreService:
    return RestoreService(settings)


@router.get("/backups")
def list_backups(
    actor: OrgAdminUser,
    db: Session = Depends(get_db),
    svc: BackupService = Depends(_backup_svc),
) -> list[dict]:
    return [
        {
            "id": str(r.id),
            "kind": r.kind.value,
            "status": r.status.value,
            "file_name": r.file_name,
            "file_size_bytes": r.file_size_bytes,
            "content_sha256": r.content_sha256,
            "started_at": r.started_at.isoformat(),
            "finished_at": r.finished_at.isoformat() if r.finished_at else None,
            "error_message": r.error_message,
        }
        for r in svc.list_runs(db)
    ]


@router.post("/backups", dependencies=[Depends(verify_csrf)])
def create_backup(
    actor: OrgAdminUser,
    db: Session = Depends(get_db),
    svc: BackupService = Depends(_backup_svc),
) -> dict:
    run = svc.create_backup(db, BackupRunKind.MANUAL, triggered_by=actor.id)
    return {
        "id": str(run.id),
        "status": run.status.value,
        "file_name": run.file_name,
        "error_message": run.error_message,
    }


@router.get("/backups/{run_id}/validate")
def validate_backup(
    run_id: uuid.UUID,
    actor: OrgAdminUser,
    db: Session = Depends(get_db),
    backup: BackupService = Depends(_backup_svc),
    restore: RestoreService = Depends(_restore_svc),
) -> dict:
    run = backup.get_run(db, run_id)
    return restore.validate_run(run)


@router.get("/backups/{run_id}/download")
def download_backup(
    run_id: uuid.UUID,
    actor: OrgAdminUser,
    db: Session = Depends(get_db),
    svc: BackupService = Depends(_backup_svc),
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    run = svc.get_run(db, run_id)
    if run is None or not run.file_name:
        raise HTTPException(status_code=404, detail="Not found")
    path = Path(settings.backup_dir) / run.file_name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="File missing")
    return FileResponse(path, filename=run.file_name, media_type="application/octet-stream")


@router.post("/backups/{run_id}/restore", dependencies=[Depends(verify_csrf)])
def restore_backup(
    run_id: uuid.UUID,
    body: dict,
    actor: OrgAdminUser,
    db: Session = Depends(get_db),
    backup: BackupService = Depends(_backup_svc),
    restore: RestoreService = Depends(_restore_svc),
    ip: str = Depends(get_client_ip_dep),
) -> dict:
    run = backup.get_run(db, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Not found")
    return restore.restore(
        db,
        actor,
        run,
        password=body["password"],
        confirm_phrase=body.get("confirm_phrase", ""),
        ip=ip,
        target_database_url=body.get("target_database_url"),
    )
