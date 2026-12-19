import os
import subprocess
import tempfile
import uuid

from fastapi import HTTPException
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.core.backup_crypto import BackupCryptoError
from app.core.config import Settings
from app.models.backup_run import BackupRun, BackupRunStatus
from app.models.user import User
from app.core.security import verify_password
from app.modules.ops.backup_service import BackupService


class RestoreService:
    CONFIRM_PHRASE = "TS3_RESTORE"

    def __init__(self, settings: Settings, backup: BackupService | None = None) -> None:
        self._settings = settings
        self._backup = backup or BackupService(settings)

    def validate_run(self, run: BackupRun | None) -> dict:
        if run is None:
            raise HTTPException(status_code=404, detail="Not found")
        if run.status != BackupRunStatus.SUCCESS or not run.file_name:
            raise HTTPException(status_code=400, detail="Backup not successful")
        try:
            self._backup.read_decrypted_dump(run)
        except BackupCryptoError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "id": str(run.id),
            "file_name": run.file_name,
            "content_sha256": run.content_sha256,
            "started_at": run.started_at.isoformat(),
            "warning": "복원은 현재 데이터를 덮어씁니다. 복원 전 반드시 최신 백업을 확인하세요.",
        }

    def _assert_restore_allowed(self, target_url: str) -> None:
        prod = make_url(self._settings.database_url)
        target = make_url(target_url)
        same_db = (
            prod.host == target.host
            and prod.port == target.port
            and prod.database == target.database
        )
        if same_db and not self._settings.allow_in_place_restore:
            raise HTTPException(
                status_code=403,
                detail="In-place restore disabled. Set ALLOW_IN_PLACE_RESTORE=1 only during maintenance.",
            )

    def restore(
        self,
        db: Session,
        actor: User,
        run: BackupRun,
        password: str,
        confirm_phrase: str,
        ip: str,
        target_database_url: str | None = None,
    ) -> dict:
        if confirm_phrase != self.CONFIRM_PHRASE:
            raise HTTPException(status_code=400, detail="Confirmation phrase mismatch")
        if not verify_password(password, actor.password_hash):
            raise HTTPException(status_code=401, detail="Invalid password")
        self.validate_run(run)
        url = target_database_url or self._settings.backup_restore_database_url or self._settings.database_url
        self._assert_restore_allowed(url)
        plain = self._backup.read_decrypted_dump(run)
        parsed = make_url(url)
        env = os.environ.copy()
        if parsed.password:
            env["PGPASSWORD"] = parsed.password
        with tempfile.NamedTemporaryFile(suffix=".sql", delete=False, mode="wb") as tmp:
            tmp.write(plain)
            tmp_path = tmp.name
        try:
            cmd = [
                "psql",
                "-v",
                "ON_ERROR_STOP=1",
                "-h",
                parsed.host or "localhost",
                "-p",
                str(parsed.port or 5432),
                "-U",
                parsed.username or "postgres",
                "-d",
                parsed.database or "postgres",
                "-f",
                tmp_path,
            ]
            subprocess.run(cmd, env=env, check=True, capture_output=True)
        except subprocess.CalledProcessError as exc:
            err = (exc.stderr or b"").decode("utf-8", errors="replace")[:2000]
            raise HTTPException(status_code=500, detail=f"Restore failed: {err}") from exc
        finally:
            os.unlink(tmp_path)
        return {"ok": True, "restored_to": parsed.database}
