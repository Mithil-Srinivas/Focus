"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central runtime settings. Secrets are stored as SecretStr to prevent accidental logging."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Personal Productivity Assistant API"
    app_version: str = "0.1.0"

    # Auth — required for issuing/revoking client device tokens.
    focus_admin_token: SecretStr = Field(default=SecretStr(""))

    # Database
    database_url: str = "sqlite:///./data/focus.db"

    # Timezone & CORS
    default_timezone: str = "UTC"
    cors_origins: str = ""

    # Todoist official API v1
    todoist_api_token: SecretStr = Field(default=SecretStr(""))
    todoist_base_url: str = "https://api.todoist.com/api/v1"
    default_todoist_project_id: str | None = None
    todoist_webhook_secret: SecretStr = Field(default=SecretStr(""))

    # ClickUp official API v2
    clickup_api_token: SecretStr = Field(default=SecretStr(""))
    clickup_base_url: str = "https://api.clickup.com/api/v2"
    clickup_team_ids: str = ""
    default_clickup_list_id: str | None = None
    clickup_webhook_secret: SecretStr = Field(default=SecretStr(""))

    # Sync tuning
    sync_cooldown_seconds: int = Field(default=30, ge=0)
    sync_interval_seconds: int = Field(default=300, ge=0)
    http_timeout_seconds: float = Field(default=15.0, gt=0)

    @field_validator("default_todoist_project_id", "default_clickup_list_id", mode="before")
    @classmethod
    def _empty_str_to_none(cls, value: str | None) -> str | None:
        if isinstance(value, str) and not value.strip():
            return None
        return value.strip() if isinstance(value, str) else value

    def parsed_cors_origins(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    def parsed_clickup_team_ids(self) -> list[str]:
        return [t.strip() for t in self.clickup_team_ids.split(",") if t.strip()]

    def ensure_sqlite_parent_dir(self) -> None:
        if self.database_url.startswith("sqlite:///") and ":memory:" not in self.database_url:
            raw_path = self.database_url.removeprefix("sqlite:///")
            Path(raw_path).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    return Settings()
