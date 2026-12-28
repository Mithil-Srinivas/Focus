"""Aggregated /api/v1 router."""

from fastapi import APIRouter

from app.api.v1 import (
    auth,
    dashboard,
    habits,
    learning,
    planning,
    preferences,
    projects,
    sync,
    tasks,
)

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(auth.router)
api_v1_router.include_router(dashboard.router)
api_v1_router.include_router(tasks.router)
api_v1_router.include_router(projects.router)
api_v1_router.include_router(habits.router)
api_v1_router.include_router(learning.router)
api_v1_router.include_router(sync.router)
api_v1_router.include_router(preferences.router)
api_v1_router.include_router(planning.router)
