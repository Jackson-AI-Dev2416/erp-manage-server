from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg2://ts3:ts3dev@db:5432/ts3"
    company_timezone: str = "Asia/Seoul"
    app_env: str = "development"
    api_prefix: str = "/api/v1"
    secret_key: str = "change-me-in-production"

    session_cookie_name: str = "ts3_session"
    csrf_cookie_name: str = "ts3_csrf"
    session_ttl_hours: int = 24
    max_sessions_per_user: int = 32

    login_max_attempts: int = 5
    login_window_minutes: int = 15

    super_admin_loopback_only: bool = True
    super_admin_source_cidrs: str = "127.0.0.0/8,::1/128,172.17.0.0/16,172.18.0.0/16"
    trusted_proxy_cidrs: str = "10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"
    totp_encryption_key: str | None = None
    employee_field_encryption_key: str | None = None
    totp_max_attempts: int = 5
    totp_window_minutes: int = 15
    totp_valid_window: int = 1
    enable_rbac_test_routes: bool = False
    cookie_secure: bool = True

    def effective_cookie_secure(self) -> bool:
        if self.app_env in ("test", "verify"):
            return False
        return self.cookie_secure

    def effective_rbac_test_routes(self) -> bool:
        if self.app_env == "test":
            return True
        return self.enable_rbac_test_routes

    chat_max_file_size_bytes: int = 107_374_182_400
    chat_file_transfer_ttl_minutes: int = 480
    chat_upload_dir: str | None = None
    chat_allowed_ws_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    chat_messenger_ws_allow_no_origin: bool = True
    chat_messenger_client_header: str = "TS3-Messenger"
    webrtc_turn_url: str | None = None
    webrtc_turn_username: str | None = None
    webrtc_turn_password: str | None = None

    calendar_reminder_offsets_minutes: str = "30,10"
    calendar_reminder_horizon_days: int = 14
    scheduler_poll_seconds: int = 60

    backup_encryption_key: str | None = None
    backup_dir: str = "/var/lib/ts3/backups"
    screen_capture_dir: str = "/var/lib/ts3/screen-captures"  # env: SCREEN_CAPTURE_DIR
    screen_capture_max_file_bytes: int = 5_242_880

    backup_retention_days: int = 30
    backup_local_hour: int = 2
    backup_restore_database_url: str | None = None
    allow_in_place_restore: bool = False


@lru_cache
def get_settings() -> Settings:
    return Settings()
