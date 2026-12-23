
"""Load persisted climate screening data and analyze it with an AI provider."""

import uuid

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ccr.ai.providers.base import AIProvider, AIResponse
from ccr.ai.services.climate_analysis import (
    AnalysisLanguage,
    ClimateHazardFinding,
    analyze_climate_screening,
)
from ccr.models import (
    ClimateLocationHazardResult,
    ClimateLocationScreening,
    Collateral,
)


class ClimateScreeningNotFoundError(Exception):
    """Raised when the requested collateral or screening does not exist."""


class ClimateScreeningHasNoFindingsError(Exception):
    """Raised when a saved screening has no hazard findings."""


async def analyze_saved_climate_screening(
    db: Session,
    provider: AIProvider,
    *,
    organization_id: uuid.UUID,
    collateral_id: uuid.UUID,
    screening_id: uuid.UUID,
    language: AnalysisLanguage = "en",
) -> AIResponse:
    """Analyze an existing screening owned by the requested organization.

    This function never creates or modifies climate screening records.
    It only reads validated persisted findings and sends them to the AI
    provider for explanatory analysis.
    """

    collateral_statement = select(Collateral).where(
        Collateral.id == collateral_id,
        Collateral.organization_id == organization_id,
        Collateral.is_archived.is_(False),
    )

    collateral = db.scalars(
        collateral_statement
    ).one_or_none()

    if collateral is None:
        raise ClimateScreeningNotFoundError(
            "Collateral not found."
        )

    screening_statement = select(ClimateLocationScreening).where(
        ClimateLocationScreening.id == screening_id,
        ClimateLocationScreening.organization_id == organization_id,
        ClimateLocationScreening.collateral_id == collateral_id,
    )

    screening = db.scalars(
        screening_statement
    ).one_or_none()

    if screening is None:
        raise ClimateScreeningNotFoundError(
            "Climate screening not found."
        )

    findings_statement = (
        select(ClimateLocationHazardResult)
        .where(
            ClimateLocationHazardResult.organization_id
            == organization_id,
            ClimateLocationHazardResult.collateral_id
            == collateral_id,
            ClimateLocationHazardResult.screening_id
            == screening_id,
        )
        .order_by(ClimateLocationHazardResult.hazard.asc())
    )

    stored_findings = db.scalars(
        findings_statement
    ).all()

    if not stored_findings:
        raise ClimateScreeningHasNoFindingsError(
            "The requested screening has no saved hazard findings."
        )

    findings = [
        ClimateHazardFinding(
            hazard=result.hazard,
            level=result.level,
            source=result.source,
            assessment_scope=result.assessment_scope,
            retrieved_at=result.retrieved_at,
            administrative_area=result.administrative_area,
            administrative_level=result.administrative_level,
            raw_category=result.raw_category,
            reference_url=result.reference_url,
        )
        for result in stored_findings
    ]

    return await analyze_climate_screening(
        provider,
        collateral_id=collateral.id,
        screening_id=screening.id,
        screened_at=screening.screened_at,
        findings=findings,
        language=language,
    )
