"""Device token management schemas."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import ensure_utc


class CreateTokenRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)


class TokenInfoResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    token_prefix: str
    created_at: datetime
    last_used_at: datetime | None = None
    revoked_at: datetime | None = None

    @field_validator("created_at", "last_used_at", "revoked_at", mode="before")
    @classmethod
    def _normalize_tz(cls, v: Any) -> Any:
        if isinstance(v, datetime):
            return ensure_utc(v)
        return v


class TokenCreatedResponse(TokenInfoResponse):
    """Returned once upon creation; plaintext token is never stored or returned again."""

    token: str


class TokenListResponse(BaseModel):
    tokens: list[TokenInfoResponse]
