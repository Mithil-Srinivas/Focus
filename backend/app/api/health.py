"""Unauthenticated health probe endpoint."""

from datetime import datetime, timezone

from fastapi import APIRouter

router = APIRouter(tags=["health"])


@router.get("/health")
def health_check() -> dict[str, str]:
    return {
        "status": "ok",
        "server_time": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }
