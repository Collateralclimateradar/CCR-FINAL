
"""Application settings, read from environment variables (or a .env file)."""

import os
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Climate Guard AI"
    app_version: str = "0.1.0"
    environment: str = "development"
    log_level: str = "INFO"

    # Comma-separated list of explicitly trusted frontend origins.
    cors_allowed_origins: str = ""

    # Development routes remain disabled unless explicitly enabled.
    enable_dev_routes: bool = False

    # JWT configuration.
    jwt_secret: str = Field(default="", repr=False)
    jwt_expire_minutes: int = Field(default=30, ge=1, le=1440)

    # Protects the secrets of two-step sign-in. At least 32 characters. Without
    # it, nobody can turn two-step sign-in on. If it changes, everybody who
    # uses two-step sign-in must set it up again, so keep a copy.
    mfa_encryption_key: str = Field(default="", repr=False)
    # "off" stops asking for codes, and everybody signs in with the password
    # alone. The phones are kept for when it is switched on again.
    two_step_sign_in: bool = True

    # The header in which the proxy in front of the server states the address
    # of the visitor. Set it only if that proxy replaces what visitors send.
    # Cloudflare stands in front of every Render service and does so.
    client_address_header: str = Field(
        default_factory=lambda: (
            "cf-connecting-ip" if os.environ.get("RENDER") == "true" else ""
        )
    )

    # Database configuration.
    database_url: str

    # OpenAI configuration.
    # Keep the API key in the environment, never in source code.
    openai_api_key: str = Field(default="", repr=False)
    openai_model: str = "gpt-6-luna"
    openai_timeout_seconds: float = Field(default=30.0, gt=0, le=300)
    openai_max_retries: int = Field(default=2, ge=0, le=5)


@lru_cache
def get_settings() -> Settings:
    return Settings()
