from __future__ import annotations

import os
from functools import lru_cache
from pydantic import BaseModel, Field


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _parse_emails(value: str | None) -> list[str]:
    if not value:
        return []
    return [e.strip().lower() for e in value.split(",") if e.strip()]


class Settings(BaseModel):
    app_name: str = "Mon Mini-Journal"
    base_url: str = "http://localhost:8000"
    session_secret: str = "change-me-in-production-min-32-chars"
    cron_secret: str = ""
    timezone: str = "Europe/Paris"

    # Authentication (Google OAuth 2.0)
    google_oauth_client_id: str = ""
    google_oauth_client_secret: str = ""
    allowed_emails: list[str] = Field(default_factory=list)

    # Google Drive storage (stateless)
    google_drive_folder_id: str = ""
    google_drive_interests_folder_id: str = ""
    google_service_account_json: str = ""
    google_refresh_token: str = ""

    # Gemini AI
    gemini_api_key: str = ""
    gemini_model: str = "gemini-flash-latest"

    # App behavior
    demo_mode: bool = False
    archive_retention_days: int = 7

    @property
    def is_production(self) -> bool:
        return self.base_url.startswith("https://")

    @property
    def oauth_configured(self) -> bool:
        return bool(
            self.google_oauth_client_id
            and self.google_oauth_client_secret
            and self.allowed_emails
        )

    @property
    def drive_configured(self) -> bool:
        has_creds = bool(
            self.google_service_account_json
            or (
                self.google_refresh_token
                and self.google_oauth_client_id
                and self.google_oauth_client_secret
            )
        )
        return bool(self.google_drive_folder_id and has_creds)

    @property
    def gemini_configured(self) -> bool:
        return bool(self.gemini_api_key)

    @property
    def redirect_uri(self) -> str:
        return f"{self.base_url.rstrip('/')}/auth/callback"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    # Render automatically injects RENDER_EXTERNAL_URL in production.
    base_url = (
        os.getenv("BASE_URL")
        or os.getenv("RENDER_EXTERNAL_URL")
        or "http://localhost:8000"
    ).rstrip("/")

    allowed_raw = os.getenv("ALLOWED_EMAILS") or os.getenv("ALLOWED_EMAIL") or ""

    return Settings(
        app_name=os.getenv("APP_NAME", "Mon Mini-Journal"),
        base_url=base_url,
        session_secret=os.getenv("SESSION_SECRET", "dev-insecure-secret-change-me").strip(),
        cron_secret=os.getenv("CRON_SECRET", "").strip().strip('"').strip("'"),
        timezone=os.getenv("TZ", "Europe/Paris"),
        google_oauth_client_id=os.getenv("GOOGLE_OAUTH_CLIENT_ID", ""),
        google_oauth_client_secret=os.getenv("GOOGLE_OAUTH_CLIENT_SECRET", ""),
        allowed_emails=_parse_emails(allowed_raw),
        google_drive_folder_id=os.getenv("GOOGLE_DRIVE_FOLDER_ID", ""),
        google_drive_interests_folder_id=os.getenv("GOOGLE_DRIVE_INTERESTS_FOLDER_ID", ""),
        google_service_account_json=os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON", ""),
        google_refresh_token=os.getenv("GOOGLE_REFRESH_TOKEN", ""),
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_model=(os.getenv("GEMINI_MODEL") or "gemini-flash-latest").strip(),
        demo_mode=_parse_bool(os.getenv("DEMO_MODE"), default=False),
        archive_retention_days=int(os.getenv("ARCHIVE_RETENTION_DAYS", "7")),
    )
