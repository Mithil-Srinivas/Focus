"""Factory and registry for configured external task providers."""

from app.config import Settings
from app.integrations.base import TaskProvider
from app.integrations.clickup import ClickUpProvider
from app.integrations.todoist import TodoistProvider
from app.schemas.common import TaskSource


def build_providers(settings: Settings) -> dict[TaskSource, TaskProvider]:
    """Instantiate all supported platform providers from runtime settings."""
    return {
        TaskSource.TODOIST: TodoistProvider(
            api_token=settings.todoist_api_token.get_secret_value(),
            base_url=settings.todoist_base_url,
            timeout_seconds=settings.http_timeout_seconds,
            default_project_id=settings.default_todoist_project_id,
            default_timezone=settings.default_timezone,
        ),
        TaskSource.CLICKUP: ClickUpProvider(
            api_token=settings.clickup_api_token.get_secret_value(),
            base_url=settings.clickup_base_url,
            team_ids=settings.parsed_clickup_team_ids(),
            default_list_id=settings.default_clickup_list_id,
            timeout_seconds=settings.http_timeout_seconds,
        ),
    }
