from app.core.config import Settings


class StartupConfigurationError(RuntimeError):
    pass


def validate_production_settings(settings: Settings) -> list[str]:
    """Return warnings; raise on hard failures in production."""
    warnings: list[str] = []
    if settings.app_env not in ("production", "prod"):
        return warnings
    if not settings.secret_key or settings.secret_key == "change-me-in-production":
        raise StartupConfigurationError("SECRET_KEY must be set for production")
    if not settings.employee_field_encryption_key or not settings.employee_field_encryption_key.strip():
        raise StartupConfigurationError("EMPLOYEE_FIELD_ENCRYPTION_KEY is required in production")
    if not settings.backup_encryption_key or not settings.backup_encryption_key.strip():
        raise StartupConfigurationError("BACKUP_ENCRYPTION_KEY is required in production")
    return warnings
