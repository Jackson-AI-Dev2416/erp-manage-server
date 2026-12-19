from sqlalchemy.orm import Session

from app.core.database import check_database_connection


class SystemRepository:
    def is_database_healthy(self, _session: Session | None = None) -> bool:
        return check_database_connection()
