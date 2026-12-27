"""Helpers for singleton user preferences."""

from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import UserPreferenceModel, utcnow
from app.schemas.common import TaskSource


def get_or_create_preferences(session: Session, settings: Settings) -> UserPreferenceModel:
    prefs = session.get(UserPreferenceModel, 1)
    if prefs is None:
        prefs = UserPreferenceModel(
            id=1,
            timezone=settings.default_timezone or "UTC",
            default_capture_source=TaskSource.TODOIST.value,
            default_todoist_project_id=settings.default_todoist_project_id,
            default_clickup_list_id=settings.default_clickup_list_id,
            upcoming_days=7,
            include_important_in_today=False,
            widget_config={},
            updated_at=utcnow(),
        )
        session.add(prefs)
        session.commit()
        session.refresh(prefs)
    return prefs
