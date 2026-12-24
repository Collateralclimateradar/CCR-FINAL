"""Database tables. Importing this package registers every table with Alembic."""

from ccr.models.audit_log import AuditLog
from ccr.models.collateral import Collateral
from ccr.models.climate_location_assessment import (
    ClimateLocationScreening,
)
from ccr.models.climate_location_hazard_result import (
    ClimateLocationHazardResult,
)
from ccr.models.climate_risk_assessment import ClimateRiskAssessment
from ccr.models.climate_screening_run import (
    ClimateScreeningRun,
    ClimateScreeningRunItem,
)
from ccr.models.coverage_plan import CoveragePlan
from ccr.models.daily_brief import DailyBrief, HiddenBriefTask
from ccr.models.loan import Loan
from ccr.models.loan_collateral import LoanCollateral
from ccr.models.login_throttle import LoginThrottle
from ccr.models.mizan_test import MizanTest
from ccr.models.organization import Organization
from ccr.models.user import User, UserRole
from ccr.models.valuation import Valuation

__all__ = [
    "AuditLog",
    "ClimateLocationHazardResult",
    "ClimateLocationScreening",
    "ClimateRiskAssessment",
    "ClimateScreeningRun",
    "ClimateScreeningRunItem",
    "Collateral",
    "Loan",
    "LoanCollateral",
    "LoginThrottle",
    "CoveragePlan",
    "DailyBrief",
    "HiddenBriefTask",
    "MizanTest",
    "Organization",
    "User",
    "UserRole",
    "Valuation",
]
