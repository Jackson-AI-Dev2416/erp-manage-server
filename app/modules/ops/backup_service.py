import os
import shutil
import subprocess
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.core.backup_crypto import BackupCryptoError, decrypt_payload, encrypt_payload, payload_sha256_hex
from app.core.config import Settings
from app.models.backup_run import BackupRun, BackupRunKind, BackupRunStatus
from app.models.user import User, UserRole
from app.modules.notifications.service import NotificationService


class BackupService:
    MIN_FREE_BYTES = 512 * 1024 * 1024

    def __init__(self, settings: Settings, notifications: NotificationService | None = None) -> None:
        self._settings = settings
        self._notify = notifications or NotificationService()

    def _backup_dir(self) -> Path:
        path = Path(self._settings.backup_dir)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _ensure_disk_space(self) -> None:
        usage = shutil.disk_usage(self._backup_dir())
        if usage.free < self.MIN_FREE_BYTES:
            raise RuntimeError("Insufficient disk space for backup")

    def _pg_dump(self) -> bytes:
        url = make_url(self._settings.database_url)
        env = os.environ.copy()
        if url.password:
            env["PGPASSWORD"] = url.password
        host = url.host or "localhost"
        port = str(url.port or 5432)
        user = url.username or "postgres"
        db = url.database or "postgres"
        cmd = [
            "pg_dump",
            "--clean",
            "--if-exists",
            "--no-owner",
            "--no-acl",
            "-h",
            host,
            "-p",
            port,
            "-U",
            user,
            db,
        ]
        return subprocess.check_output(cmd, env=env, stderr=subprocess.PIPE)

    def _retention_cleanup(self, db: Session) -> None:
        days = self._settings.backup_retention_days
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        for row in db.scalars(
            select(BackupRun).where(
                BackupRun.status == BackupRunStatus.SUCCESS,
                BackupRun.started_at < cutoff,
            )
        ).all():
            if row.file_name:
                fp = self._backup_dir() / row.file_name
                if fp.is_file():
                    fp.unlink(missing_ok=True)
        db.execute(delete(BackupRun).where(BackupRun.started_at < cutoff))

    def _notify_failure(self, db: Session, message: str) -> None:
        sa_users = db.scalars(select(User).where(User.role == UserRole.SUPER_ADMIN, User.is_active)).all()
        for u in sa_users:
            self._notify.emit(
                db,
                user_id=u.id,
                notification_type="backup_failed",
                title="백업 실패",
                body=message[:500],
                link_path="/admin/backups",
                dedupe_key=f"backup_failed:{datetime.now(timezone.utc).date().isoformat()}",
            )

    def create_backup(
        self,
        db: Session,
        kind: BackupRunKind,
        triggered_by: uuid.UUID | None = None,
    ) -> BackupRun:
        if not self._settings.backup_encryption_key:
            raise RuntimeError("BACKUP_ENCRYPTION_KEY is not configured")
        run = BackupRun(kind=kind, status=BackupRunStatus.PENDING, triggered_by_user_id=triggered_by)
        db.add(run)
        db.flush()
        started = datetime.now(timezone.utc)
        try:
            self._ensure_disk_space()
            plain = self._pg_dump()
            sha = payload_sha256_hex(plain)
            encrypted = encrypt_payload(plain, self._settings.backup_encryption_key)
            fname = f"ts3-backup-{started.strftime('%Y%m%dT%H%M%SZ')}-{run.id.hex[:8]}.ts3bk"
            path = self._backup_dir() / fname
            path.write_bytes(encrypted)
            os.chmod(path, 0o600)
            run.status = BackupRunStatus.SUCCESS
            run.file_name = fname
            run.file_size_bytes = len(encrypted)
            run.content_sha256 = sha
            run.finished_at = datetime.now(timezone.utc)
            self._retention_cleanup(db)
        except (subprocess.CalledProcessError, BackupCryptoError, OSError, RuntimeError) as exc:
            run.status = BackupRunStatus.FAILED
            run.error_message = str(exc)[:2000]
            run.finished_at = datetime.now(timezone.utc)
            self._notify_failure(db, run.error_message or "backup failed")
        db.commit()
        db.refresh(run)
        return run

    def list_runs(self, db: Session, limit: int = 50) -> list[BackupRun]:
        return list(
            db.scalars(
                select(BackupRun).order_by(BackupRun.started_at.desc()).limit(limit)
            ).all()
        )

    def get_run(self, db: Session, run_id: uuid.UUID) -> BackupRun | None:
        return db.get(BackupRun, run_id)

    def read_decrypted_dump(self, run: BackupRun) -> bytes:
        if not run.file_name or not self._settings.backup_encryption_key:
            raise BackupCryptoError("Backup file unavailable")
        blob = (self._backup_dir() / run.file_name).read_bytes()
        plain = decrypt_payload(blob, self._settings.backup_encryption_key)
        if payload_sha256_hex(plain) != run.content_sha256:
            raise BackupCryptoError("Checksum mismatch")
        return plain

    def should_run_scheduled_backup(self, db: Session, now: datetime | None = None) -> bool:
        now = now or datetime.now(timezone.utc)
        tz = ZoneInfo(self._settings.company_timezone)
        local = now.astimezone(tz)
        if local.hour != self._settings.backup_local_hour:
            return False
        today_local = local.date()
        last = db.scalars(
            select(BackupRun)
            .where(
                BackupRun.kind == BackupRunKind.SCHEDULED,
                BackupRun.status == BackupRunStatus.SUCCESS,
            )
            .order_by(BackupRun.started_at.desc())
            .limit(1)
        ).first()
        if last is None:
            return True
        last_local = last.started_at.astimezone(tz).date()
        return last_local < today_local
