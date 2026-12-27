"""User preference endpoints shared across desktop and Android clients."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.auth import AuthPrincipal, get_db_session, get_settings_dep, require_client_auth
from app.config import Settings
from app.schemas.preferences import PreferencesResponse, UpdatePreferencesRequest
from app.services.preferences import get_or_create_preferences

router = APIRouter(prefix="/preferences", tags=["preferences"])


@router.get("", response_model=PreferencesResponse)
def get_preferences(
    _principal: AuthPrincipal = Depends(require_client_auth),
    session: Session = Depends(get_db_session),
    settings: Settings = Depends(get_settings_dep),
) -> PreferencesResponse:
    prefs = get_or_create_preferences(session, settings)
    return PreferencesResponse.model_validate(prefs)


@router.patch("", response_model=PreferencesResponse)
def update_preferences(
    payload: UpdatePreferencesRequest,
    _principal: AuthPrincipal = Depends(require_client_auth),
    session: Session = Depends(get_db_session),
    settings: Settings = Depends(get_settings_dep),
) -> PreferencesResponse:
    prefs = get_or_create_preferences(session, settings)
    updates = payload.model_dump(exclude_unset=True)

    for key, value in updates.items():
        if key == "default_capture_source" and value is not None:
            setattr(prefs, key, value.value)
        else:
            setattr(prefs, key, value)

    session.commit()
    session.refresh(prefs)
    return PreferencesResponse.model_validate(prefs)
