
"""FastAPI dependencies for AI providers."""

from fastapi import HTTPException

from ccr.ai.providers.base import AIProvider
from ccr.ai.providers.openai import OpenAIProvider


def get_ai_provider() -> AIProvider:
    """Build the configured AI provider."""

    try:
        return OpenAIProvider()
    except ValueError as exc:
        raise HTTPException(
            status_code=503,
            detail="AI analysis is not configured.",
        ) from exc


def get_optional_ai_provider() -> AIProvider | None:
    """The configured provider, or None where the work can go on without AI."""

    try:
        return OpenAIProvider()
    except ValueError:
        return None
