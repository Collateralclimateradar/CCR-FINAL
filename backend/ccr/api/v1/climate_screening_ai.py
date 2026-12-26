
"""AI explanations for persisted climate location screenings."""

import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from ccr.ai.dependencies import get_ai_provider
from ccr.ai.providers.base import AIProvider
from ccr.ai.services.climate_analysis import AnalysisLanguage
from ccr.ai.services.saved_climate_screening import (
    ClimateScreeningHasNoFindingsError,
    ClimateScreeningNotFoundError,
    analyze_saved_climate_screening,
)
from ccr.api.auth_deps import EDITOR_ROLES, require_roles
from ccr.api.deps import get_authorized_organization_or_404
from ccr.db.session import get_db
from ccr.models import Organization, User
from ccr.services.ai_budget import AIBudgetExceeded, CountedAIProvider
from ccr.services.audit import record_audit_event


logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/organizations/{organization_id}/collaterals",
    tags=["climate-screening-ai"],
)


class ClimateScreeningAIAnalysisRead(BaseModel):
    """Descriptive AI analysis of an existing climate screening."""

    model_config = ConfigDict(extra="forbid")

    collateral_id: uuid.UUID
    screening_id: uuid.UUID
    provider: str
    model: str
    analysis: str = Field(min_length=1)
    input_tokens: int | None = None
    output_tokens: int | None = None


@router.post(
    "/{collateral_id}/climate-location-screenings/"
    "{screening_id}/ai-analysis",
    response_model=ClimateScreeningAIAnalysisRead,
)
async def analyze_climate_screening_with_ai(
    organization_id: uuid.UUID,
    collateral_id: uuid.UUID,
    screening_id: uuid.UUID,
    org: Organization = Depends(
        get_authorized_organization_or_404
    ),
    db: Session = Depends(get_db),
    user: User = Depends(
        require_roles(*EDITOR_ROLES)
    ),
    provider: AIProvider = Depends(get_ai_provider),
    language: AnalysisLanguage = Query("en"),
):
    """Explain saved geographic findings without changing risk scores."""

    try:
        result = await analyze_saved_climate_screening(
            db,
            CountedAIProvider(
                provider, db, org.id, user.id, "climate_screening"
            ),
            organization_id=org.id,
            collateral_id=collateral_id,
            screening_id=screening_id,
            language=language,
        )
    except ClimateScreeningNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail="Collateral or climate screening not found.",
        ) from exc
    except ClimateScreeningHasNoFindingsError as exc:
        raise HTTPException(
            status_code=422,
            detail="The climate screening has no saved findings.",
        ) from exc
    except AIBudgetExceeded:
        raise
    except Exception as exc:
        logger.exception("Climate screening AI analysis failed.")
        raise HTTPException(
            status_code=502,
            detail="AI analysis is temporarily unavailable.",
        ) from exc

    record_audit_event(
        db,
        organization_id=org.id,
        actor_user_id=user.id,
        action="collateral.climate_screening_ai_analyzed",
        entity_type="climate_location_screening",
        entity_id=screening_id,
        after_data={
            "collateral_id": str(collateral_id),
            "screening_id": str(screening_id),
            "provider": result.provider,
            "model": result.model,
            "input_tokens": result.input_tokens,
            "output_tokens": result.output_tokens,
        },
    )
    db.commit()

    return ClimateScreeningAIAnalysisRead(
        collateral_id=collateral_id,
        screening_id=screening_id,
        provider=result.provider,
        model=result.model,
        analysis=result.content,
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
    )
