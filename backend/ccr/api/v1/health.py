
"""Health check endpoint."""

import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from ccr.core.config import get_settings
from ccr.db.session import get_db

logger = logging.getLogger(__name__)

router = APIRouter(tags=["health"])


@router.get("/health")
def health_check(db: Session = Depends(get_db)):
    """Check application and database availability."""
    settings = get_settings()

    try:
        db.execute(text("SELECT 1"))

        return {
            "status": "healthy",
            "database": {"status": "up"},
            "app": {"name": settings.app_name},
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    except SQLAlchemyError:
        logger.exception(
            "Health check failed: database connectivity error."
        )

        return JSONResponse(
            status_code=503,
            content={
                "status": "unhealthy",
                "database": {"status": "down"},
                "app": {"name": settings.app_name},
                "timestamp": datetime.now(timezone.utc).isoformat(),
            },
        )
