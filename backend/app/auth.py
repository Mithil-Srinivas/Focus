"""Per-device bearer token authentication helpers and FastAPI dependencies."""

import hashlib
import hmac
import secrets
from dataclasses import dataclass

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import DeviceTokenModel, utcnow
from app.errors import ForbiddenError, UnauthorizedError

bearer_scheme = HTTPBearer(auto_error=False)


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_device_token() -> tuple[str, str, str]:
    """Return (plaintext_token, display_prefix, sha256_hash)."""
    raw = f"ppa_{secrets.token_urlsafe(32)}"
    return raw, raw[:12], hash_token(raw)


def _is_admin_token(candidate: str, settings: Settings) -> bool:
    configured = settings.focus_admin_token.get_secret_value().strip()
    if not configured:
        return False
    return hmac.compare_digest(candidate, configured)


@dataclass(frozen=True)
class AuthPrincipal:
    kind: str  # "admin" | "device"
    token_id: str | None = None
    name: str = "admin"


def get_db_session(request: Request) -> Session:  # type: ignore[misc]
    factory = request.app.state.session_factory
    session = factory()
    try:
        yield session
    finally:
        session.close()


def get_settings_dep(request: Request) -> Settings:
    return request.app.state.settings


def require_client_auth(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    session: Session = Depends(get_db_session),
    settings: Settings = Depends(get_settings_dep),
) -> AuthPrincipal:
    """Allow either a valid active device token or the configured admin token."""
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise UnauthorizedError("Missing Bearer token.")

    token = credentials.credentials
    if _is_admin_token(token, settings):
        return AuthPrincipal(kind="admin", name="admin")

    digest = hash_token(token)
    record = session.scalar(
        select(DeviceTokenModel).where(DeviceTokenModel.token_hash == digest)
    )
    if record is None or record.revoked_at is not None:
        raise UnauthorizedError("Invalid or revoked Bearer token.")

    record.last_used_at = utcnow()
    session.commit()
    return AuthPrincipal(kind="device", token_id=record.id, name=record.name)


def require_admin_auth(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    settings: Settings = Depends(get_settings_dep),
) -> AuthPrincipal:
    """Require the configured FOCUS_ADMIN_TOKEN."""
    configured = settings.focus_admin_token.get_secret_value().strip()
    if not configured:
        raise ForbiddenError(
            "FOCUS_ADMIN_TOKEN is not configured on the server; admin endpoints are disabled."
        )
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise UnauthorizedError("Missing admin Bearer token.")
    if not hmac.compare_digest(credentials.credentials, configured):
        raise ForbiddenError("Admin token required.")
    return AuthPrincipal(kind="admin", name="admin")
