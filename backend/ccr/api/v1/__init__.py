"""Version 1 API router registration."""

from fastapi import APIRouter

from ccr.api.v1.climate_screening_policy_settings import (
    router as climate_screening_policy_settings_router,
)

api_router = APIRouter()

api_router.include_router(
    climate_screening_policy_settings_router
)
