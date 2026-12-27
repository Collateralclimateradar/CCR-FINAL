
"""API version 1: collects all v1 routes."""

from fastapi import APIRouter

from ccr.api.v1.audit import router as audit_router
from ccr.api.v1.auth import router as auth_router
from ccr.api.v1.climate_assessments import (
    router as climate_assessments_router,
)
from ccr.api.v1.climate_location_screening import (
    router as climate_location_screening_router,
)
from ccr.api.v1.climate_screening_ai import (
    router as climate_screening_ai_router,
)
from ccr.api.v1.climate_screening_policy_settings import (
    router as climate_screening_policy_settings_router,
)
from ccr.api.v1.climate_screening_runs import (
    router as climate_screening_runs_router,
)
from ccr.api.v1.collateral_climate_exposure import (
    router as collateral_climate_exposure_router,
)
from ccr.api.v1.collaterals import router as collaterals_router
from ccr.api.v1.coverage_plans import router as coverage_plans_router
from ccr.api.v1.daily_brief import router as daily_brief_router
from ccr.api.v1.guidance import router as guidance_router
from ccr.api.v1.health import router as health_router
from ccr.api.v1.loan_collateral_allocations import (
    router as loan_collateral_allocations_router,
)
from ccr.api.v1.loans import router as loans_router
from ccr.api.v1.mizan_tests import router as mizan_tests_router
from ccr.api.v1.organizations import router as organizations_router
from ccr.api.v1.platform_admin import router as platform_admin_router
from ccr.api.v1.users import policy_router as sign_in_policy_router
from ccr.api.v1.users import router as users_router


# Always available authenticated and public API routes.
api_router = APIRouter()

api_router.include_router(health_router)
api_router.include_router(auth_router)
api_router.include_router(audit_router)
api_router.include_router(climate_assessments_router)
api_router.include_router(climate_location_screening_router)
api_router.include_router(climate_screening_ai_router)
api_router.include_router(climate_screening_policy_settings_router)
api_router.include_router(climate_screening_runs_router)
api_router.include_router(collaterals_router)
api_router.include_router(loans_router)
api_router.include_router(loan_collateral_allocations_router)
api_router.include_router(collateral_climate_exposure_router)
api_router.include_router(coverage_plans_router)
api_router.include_router(daily_brief_router)
api_router.include_router(guidance_router)
api_router.include_router(mizan_tests_router)
api_router.include_router(users_router)
api_router.include_router(sign_in_policy_router)

# Internal CCR platform administration.
api_router.include_router(platform_admin_router)


# DEVELOPMENT ONLY:
# Production banks are onboarded through the platform administration routes.
# These unauthenticated routes stay separate and disabled in production.
dev_router = APIRouter()
dev_router.include_router(organizations_router)
