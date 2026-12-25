
"""Application entry point."""
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware

from ccr.api.v1 import api_router, dev_router
from ccr.core.config import Settings, get_settings
from ccr.core.logging import configure_logging
from ccr.core.security import MIN_SECRET_LENGTH
from ccr.db.session import dispose_engine
from ccr.services.ai_budget import AIBudgetExceeded

logger = logging.getLogger(__name__)


def dev_routes_enabled(settings: Settings) -> bool:
    """Development routes have no login, so they need explicit permission.

    They are OFF by default, and always OFF in production.
    """
    return (
        settings.enable_dev_routes
        and settings.environment.lower() != "production"
    )


def get_cors_origins(settings: Settings) -> list[str]:
    """Return explicitly configured and normalized frontend origins."""
    return sorted(
        {
            origin.strip().rstrip("/")
            for origin in settings.cors_allowed_origins.split(",")
            if origin.strip()
        }
    )


def find_configuration_problems(settings: Settings) -> list[str]:
    """Describe production settings that leave the platform unusable."""

    if settings.environment.lower() != "production":
        return []

    problems = []
    if len(settings.jwt_secret) < MIN_SECRET_LENGTH:
        problems.append(
            f"JWT_SECRET has fewer than {MIN_SECRET_LENGTH} characters, "
            "so nobody can sign in."
        )
    if not get_cors_origins(settings):
        problems.append(
            "CORS_ALLOWED_ORIGINS is empty, so the web app cannot call the API."
        )
    return problems


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    logger.info(
        "Starting %s v%s (%s)",
        settings.app_name,
        settings.app_version,
        settings.environment,
    )
    for problem in find_configuration_problems(settings):
        logger.critical("Configuration problem: %s", problem)
    yield
    dispose_engine()
    logger.info("Application stopped")


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)

    is_production = settings.environment.lower() == "production"

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        # Interactive docs are hidden in production.
        docs_url=None if is_production else "/docs",
        redoc_url=None,
        openapi_url=None if is_production else "/openapi.json",
        lifespan=lifespan,
    )

    @app.exception_handler(AIBudgetExceeded)
    async def _ai_budget_exceeded(request: Request, exc: AIBudgetExceeded):
        return JSONResponse(
            status_code=429,
            content={
                "detail": (
                    "The AI has reached today's limit for this bank. "
                    "It will be available again tomorrow."
                )
            },
        )

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next):
        response = await call_next(request)
        headers = response.headers
        headers.setdefault("X-Content-Type-Options", "nosniff")
        headers.setdefault("X-Frame-Options", "DENY")
        headers.setdefault("Referrer-Policy", "no-referrer")
        if request.url.path.startswith("/api/"):
            # Bank data must not stay in browser or proxy caches.
            headers.setdefault("Cache-Control", "no-store")
            headers.setdefault(
                "Content-Security-Policy",
                "default-src 'none'; frame-ancestors 'none'",
            )
        if is_production:
            headers.setdefault(
                "Strict-Transport-Security",
                "max-age=31536000; includeSubDomains",
            )
        return response

    cors_origins = get_cors_origins(settings)

    if cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=cors_origins,
            allow_credentials=True,
            allow_methods=[
                "GET",
                "POST",
                "PUT",
                "PATCH",
                "DELETE",
                "OPTIONS",
            ],
            allow_headers=[
                "Authorization",
                "Content-Type",
                "Accept",
            ],
            # Browsers hide these from the frontend unless listed.
            expose_headers=[
                "Content-Disposition",
                "Retry-After",
                "X-Total-Count",
            ],
        )
        logger.info(
            "CORS enabled for %d explicitly configured origin(s)",
            len(cors_origins),
        )
    else:
        logger.info("CORS is disabled: no frontend origins are configured")

    app.include_router(api_router, prefix="/api/v1")

    if dev_routes_enabled(settings):
        logger.warning(
            "Development routes are ON (no login yet). Never expose this to the internet."
        )
        app.include_router(dev_router, prefix="/api/v1")
    elif settings.enable_dev_routes:
        logger.error(
            "ENABLE_DEV_ROUTES is set but ignored because ENVIRONMENT is production."
        )

    return app


app = create_app()
