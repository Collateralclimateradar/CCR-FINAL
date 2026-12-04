
"""Service for creating organization-scoped climate risk assessments."""

import uuid
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ccr.models.climate_risk_assessment import ClimateRiskAssessment
from ccr.models.collateral import Collateral
from ccr.services.climate_risk_scoring import (
    MODEL_VERSION,
    classify_risk,
    normalize_score,
)

SUPPORTED_HAZARDS = frozenset(
    {"flood", "coastal", "extreme_heat"}
)

MAX_SOURCE_LENGTH = 255
MAX_MODEL_VERSION_LENGTH = 50


class CollateralNotFoundError(ValueError):
    """Raised when collateral is missing or outside the organization."""


def create_climate_risk_assessment(
    db: Session,
    *,
    organization_id: uuid.UUID,
    collateral_id: uuid.UUID,
    hazard_type: str,
    risk_score,
    assessment_date: date,
    source: str | None = None,
    model_version: str = MODEL_VERSION,
) -> ClimateRiskAssessment:
    """Create an assessment after verifying collateral ownership.

    Archived collateral is not eligible for new climate assessments.
    Risk level is derived internally from the score.
    Synthetic status is inherited from the collateral.
    The transaction is flushed but not committed by this service.
    """

    if (
        not isinstance(hazard_type, str)
        or hazard_type not in SUPPORTED_HAZARDS
    ):
        raise ValueError("Unsupported climate hazard type.")

    if (
        not isinstance(assessment_date, date)
        or isinstance(assessment_date, datetime)
    ):
        raise ValueError("Assessment date must be a date, not a datetime.")

    if (
        not isinstance(model_version, str)
        or not model_version.strip()
    ):
        raise ValueError("Model version must be a non-empty string.")

    normalized_model_version = model_version.strip()

    if len(normalized_model_version) > MAX_MODEL_VERSION_LENGTH:
        raise ValueError(
            "Model version must not exceed "
            f"{MAX_MODEL_VERSION_LENGTH} characters."
        )

    normalized_source = None

    if source is not None:
        if not isinstance(source, str) or not source.strip():
            raise ValueError(
                "Assessment source must be a non-empty string or None."
            )

        normalized_source = source.strip()

        if len(normalized_source) > MAX_SOURCE_LENGTH:
            raise ValueError(
                "Assessment source must not exceed "
                f"{MAX_SOURCE_LENGTH} characters."
            )

    normalized_score = normalize_score(risk_score)
    risk_level = classify_risk(normalized_score)

    statement = select(Collateral).where(
        Collateral.id == collateral_id,
        Collateral.organization_id == organization_id,
        Collateral.is_archived.is_(False),
    )

    collateral = db.execute(statement).scalar_one_or_none()

    if collateral is None:
        raise CollateralNotFoundError(
            "Collateral not found for this organization."
        )

    assessment = ClimateRiskAssessment(
        organization_id=organization_id,
        collateral_id=collateral_id,
        hazard_type=hazard_type,
        risk_score=normalized_score,
        risk_level=risk_level,
        assessment_date=assessment_date,
        source=normalized_source,
        model_version=normalized_model_version,
        is_synthetic=collateral.is_synthetic,
    )

    db.add(assessment)
    db.flush()

    return assessment
