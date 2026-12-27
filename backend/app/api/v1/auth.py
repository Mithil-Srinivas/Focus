"""Admin endpoints for issuing, listing, and revoking per-device bearer tokens."""

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import (
    AuthPrincipal,
    generate_device_token,
    get_db_session,
    require_admin_auth,
)
from app.db.models import DeviceTokenModel, utcnow
from app.errors import NotFoundError
from app.schemas.auth import (
    CreateTokenRequest,
    TokenCreatedResponse,
    TokenInfoResponse,
    TokenListResponse,
)

router = APIRouter(prefix="/auth/tokens", tags=["auth"])


@router.post("", response_model=TokenCreatedResponse, status_code=status.HTTP_201_CREATED)
def create_device_token(
    payload: CreateTokenRequest,
    _admin: AuthPrincipal = Depends(require_admin_auth),
    session: Session = Depends(get_db_session),
) -> TokenCreatedResponse:
    plaintext, prefix, digest = generate_device_token()
    record = DeviceTokenModel(
        name=payload.name.strip(),
        token_prefix=prefix,
        token_hash=digest,
    )
    session.add(record)
    session.commit()
    session.refresh(record)
    return TokenCreatedResponse(
        id=record.id,
        name=record.name,
        token_prefix=record.token_prefix,
        created_at=record.created_at,
        last_used_at=record.last_used_at,
        revoked_at=record.revoked_at,
        token=plaintext,
    )


@router.get("", response_model=TokenListResponse)
def list_device_tokens(
    _admin: AuthPrincipal = Depends(require_admin_auth),
    session: Session = Depends(get_db_session),
) -> TokenListResponse:
    rows = session.scalars(
        select(DeviceTokenModel).order_by(DeviceTokenModel.created_at.desc())
    ).all()
    return TokenListResponse(tokens=[TokenInfoResponse.model_validate(r) for r in rows])


@router.delete("/{token_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_device_token(
    token_id: str,
    _admin: AuthPrincipal = Depends(require_admin_auth),
    session: Session = Depends(get_db_session),
) -> Response:
    record = session.get(DeviceTokenModel, token_id)
    if record is None:
        raise NotFoundError("Device token not found.")
    if record.revoked_at is None:
        record.revoked_at = utcnow()
        session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
