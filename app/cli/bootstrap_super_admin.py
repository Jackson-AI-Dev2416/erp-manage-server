"""Create the first SUPER_ADMIN account (local CLI only)."""

import getpass
import os
import re
import sys

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import hash_password
from app.models.user import UserRole
from app.modules.auth.repository import AuthRepository


def _validate_login_id(login_id: str) -> str | None:
    if not re.match(r"^[a-zA-Z0-9._-]{3,64}$", login_id):
        return "Login id must be 3-64 chars: letters, digits, . _ -"
    return None


def _configure_stdio() -> None:
    """Docker exec from Windows can mix encodings; normalize UTF-8 for prompts."""
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError, AttributeError):
                pass


def _read_line(prompt: str) -> str:
    sys.stdout.write(prompt)
    sys.stdout.flush()
    raw = sys.stdin.buffer.readline()
    if not raw:
        return ""
    return raw.decode("utf-8", errors="replace").strip("\r\n")


def _read_password(prompt: str) -> str:
    if sys.stdin.isatty():
        try:
            return getpass.getpass(prompt)
        except (UnicodeDecodeError, OSError):
            pass
    return _read_line(prompt)


def main() -> int:
    _configure_stdio()
    settings = get_settings()
    engine = create_engine(settings.database_url)
    repo = AuthRepository()

    with Session(engine) as db:
        if repo.count_super_admins(db) > 0:
            print("Bootstrap skipped: a SUPER_ADMIN account already exists.", file=sys.stderr)
            return 2

        auto = os.getenv("TS3_BOOTSTRAP_AUTO", "").strip() == "1"
        if auto and settings.app_env not in ("test", "verify", "development"):
            print("Non-interactive bootstrap is only allowed in test/verify/development.", file=sys.stderr)
            return 1
        if auto:
            login_id = os.getenv("TS3_BOOTSTRAP_LOGIN_ID", "").strip()
            display_name = os.getenv("TS3_BOOTSTRAP_DISPLAY_NAME", "E2E Super Admin").strip()
            password = os.getenv("TS3_BOOTSTRAP_PASSWORD", "")
            password2 = password
        else:
            print("TS-3 — initial SUPER_ADMIN bootstrap (local)")
            login_id = _read_line("Login id: ")
            display_name = _read_line("Display name: ")
            password = _read_password("Password: ")
            password2 = _read_password("Password (confirm): ")
        err = _validate_login_id(login_id)
        if err:
            print(err, file=sys.stderr)
            return 1
        if not display_name:
            print("Display name is required.", file=sys.stderr)
            return 1
        if password != password2:
            print("Passwords do not match.", file=sys.stderr)
            return 1
        if len(password) < 8:
            print("Password must be at least 8 characters.", file=sys.stderr)
            return 1

        if repo.get_user_by_login_id(db, login_id):
            print("Login id already in use.", file=sys.stderr)
            return 1

        repo.create_user(
            db,
            login_id=login_id,
            display_name=display_name,
            password_hash=hash_password(password),
            role=UserRole.SUPER_ADMIN,
        )
        db.commit()
        print("SUPER_ADMIN account created successfully.")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
