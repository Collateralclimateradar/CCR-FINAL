
"""Application entry point."""
import logging
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware

from sqlalchemy.exc import DataError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from ccr.api.v1 import api_router, dev_router
from ccr.core.body_limit import BodyLimitMiddleware
from ccr.core.config import Settings, get_settings
from ccr.core.logging import configure_logging
from ccr.core.security import MIN_SECRET_LENGTH, ServerBusyError
from ccr.db.session import dispose_engine
from ccr.services.ai_budget import AIBudgetExceeded
from ccr.services.two_step import MIN_KEY_LENGTH

logger = logging.getLogger(__name__)

# Broken connection, too many connections, stopping or starting.
DATABASE_AWAY_STATES = ("08", "53300", "57P")

# How long one thread may keep Python to itself. With the default of 0.005,
# reading a large Excel file held up all other requests for up to a second.
THREAD_SWITCH_SECONDS = 0.0005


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
    if not settings.two_step_sign_in:
        problems.append(
            "TWO_STEP_SIGN_IN is off, so a password alone opens every account."
        )
    elif len(settings.mfa_encryption_key) < MIN_KEY_LENGTH:
        problems.append(
            f"MFA_ENCRYPTION_KEY has fewer than {MIN_KEY_LENGTH} characters, "
            "so two-step sign-in is off."
        )
    if not get_cors_origins(settings):
        problems.append(
            "CORS_ALLOWED_ORIGINS is empty, so the web app cannot call the API."
        )
    return problems


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    sys.setswitchinterval(THREAD_SWITCH_SECONDS)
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

    @app.exception_handler(PoolTimeoutError)
    @app.exception_handler(ServerBusyError)
    async def _server_busy(request: Request, exc: Exception):
        return JSONResponse(
            status_code=503,
            content={
                "detail": "The server is busy. Try again in a few seconds."
            },
            headers={"Retry-After": "5"},
        )

    @app.exception_handler(OperationalError)
    async def _database_away(request: Request, exc: OperationalError):
        # The state is missing when no connection could be made at all.
        state = getattr(exc.orig, "sqlstate", None)
        if state is None or exc.connection_invalidated or state.startswith(
            DATABASE_AWAY_STATES
        ):
            logger.error("The database is away (%s)", state)
            return await _server_busy(request, exc)
        raise exc

    @app.exception_handler(DataError)
    async def _unusable_value(request: Request, exc: DataError):
        # For example a hidden character in a search, or a number too large.
        # The database message may repeat the value, so it is not logged.
        logger.warning(
            "Refused by the database: %s %s (%s)",
            request.method, request.url.path, type(exc.orig).__name__,
        )
        return JSONResponse(
            status_code=422,
            content={"detail": "A value in this request cannot be used."},
        )

    @app.exception_handler(RequestValidationError)
    async def _invalid_request(request: Request, exc: RequestValidationError):
        # The value itself is left out: it may be a file that JSON cannot hold.
        errors = [
            {key: value for key, value in error.items() if key != "input"}
            for error in exc.errors()
        ]
        return JSONResponse(
            status_code=422, content={"detail": jsonable_encoder(errors)}
        )

    # Added first, so that its answers get the headers below and CORS.
    app.add_middleware(BodyLimitMiddleware)

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next):
        try:
            response = await call_next(request)
        except Exception:
            # Answered here, inside CORS. Without its headers, a browser would
            # report a lost connection instead of a server error.
            logger.exception(
                "Unexpected error: %s %s", request.method, request.url.path
            )
            response = JSONResponse(
                status_code=500,
                content={"detail": "Something went wrong. Try again."},
            )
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
