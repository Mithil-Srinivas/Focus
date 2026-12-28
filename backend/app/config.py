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

    # Phase 5: Optional local AI planning engine (CPU-first, replaceable OpenAI-compatible server)
    llm_base_url: str = ""  # e.g. http://192.168.1.50:8080/v1 (llama.cpp) or http://.../v1 (Ollama)
    llm_model: str = "qwen2.5-1.5b-instruct"
    llm_api_key: SecretStr = Field(default=SecretStr(""))  # Optional; usually blank for local servers
    llm_timeout_seconds: float = Field(default=300.0, gt=0)
    llm_max_tokens: int = Field(default=512, ge=128, le=2048)

    # Dedicated ClickUp list ID strictly reserved for AI planning memory (goals, activity, summaries)
    clickup_ai_memory_list_id: str | None = None
    # ClickUp `loaf` space containing Habits list and Learning subject folders
    clickup_loaf_space_name: str = "loaf"
    clickup_learning_space_id: str | None = None
    clickup_habits_list_id: str | None = None
    ai_plan_cooldown_seconds: int = Field(default=1800, ge=0)  # 30 min default
    ai_max_recommendations: int = Field(default=3, ge=1, le=5)

    # Read-only ClickUp Project Docs cache (API v3)
    clickup_docs_cache_ttl_seconds: int = Field(default=3600, ge=60)
    clickup_docs_max_chars: int = Field(default=600, ge=150, le=2000)

    @field_validator(
        "default_todoist_project_id",
        "default_clickup_list_id",
        "clickup_ai_memory_list_id",
        "clickup_learning_space_id",
        "clickup_habits_list_id",
        mode="before",
    )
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
