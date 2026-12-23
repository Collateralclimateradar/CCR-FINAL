
"""Safely create the first internal CCR platform administrator."""

import os
import sys
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from email_validator import EmailNotValidError, validate_email
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from ccr.core.security import hash_password
from ccr.models import Organization, User, UserRole


BACKEND_DIR = Path(__file__).resolve().parent.parent
INTERNAL_ORGANIZATION_NAME = "CCR Internal"


def expected_database_revision() -> str:
    """Return the newest migration in this code version."""

    config = Config()
    config.set_main_option(
        "script_location", str(BACKEND_DIR / "migrations")
    )
    return ScriptDirectory.from_config(config).get_current_head()


def required_env(name: str, strip: bool = True) -> str:
    value = os.environ.get(name, "")
    value = value.strip() if strip else value

    if not value:
        raise ValueError(f"Required environment variable is missing: {name}")

    return value


def normalize_database_url(value: str) -> str:
    url = make_url(value)

    if url.drivername in {"postgres", "postgresql"}:
        url = url.set(drivername="postgresql+psycopg")

    return url.render_as_string(hide_password=False)


def main() -> None:
    database_url = normalize_database_url(required_env("DATABASE_URL"))

    raw_email = required_env("CCR_PLATFORM_ADMIN_EMAIL")
    full_name = required_env("CCR_PLATFORM_ADMIN_FULL_NAME")
    password = required_env("CCR_PLATFORM_ADMIN_PASSWORD", strip=False)

    try:
        email = validate_email(
            raw_email,
            check_deliverability=False,
        ).normalized.lower()
    except EmailNotValidError as exc:
        raise ValueError("The administrator email is invalid.") from exc

    if len(full_name) > 200:
        raise ValueError("The administrator name is too long.")

    if len(password) < 16:
        raise ValueError("The administrator password must be at least 16 characters.")

    if password.lower() == email.lower():
        raise ValueError("The password must be different from the email.")

    engine = create_engine(
        database_url,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 10},
    )

    try:
        with Session(engine) as session:
            with session.begin():
                revision = session.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one_or_none()

                if revision != expected_database_revision():
                    raise RuntimeError(
                        "Database migration revision is not the expected head."
                    )

                organization = session.scalars(
                    select(Organization).where(
                        Organization.name == INTERNAL_ORGANIZATION_NAME
                    )
                ).first()

                if organization is None:
                    organization = Organization(
                        name=INTERNAL_ORGANIZATION_NAME,
                        is_active=True,
                    )
                    session.add(organization)
                    session.flush()

                if not organization.is_active:
                    raise RuntimeError(
                        "The internal CCR organization is inactive."
                    )

                existing_user = session.scalars(
                    select(User).where(func.lower(User.email) == email)
                ).first()

                if existing_user is not None:
                    if (
                        existing_user.organization_id == organization.id
                        and existing_user.role == UserRole.PLATFORM_ADMIN.value
                        and existing_user.is_active
                    ):
                        print(
                            "The platform administrator already exists. "
                            "No account or password changes were made."
                        )
                        return

                    raise RuntimeError(
                        "This email is already assigned to another account."
                    )

                user = User(
                    organization_id=organization.id,
                    email=email,
                    full_name=full_name,
                    role=UserRole.PLATFORM_ADMIN.value,
                    is_active=True,
                    password_hash=hash_password(password),
                )

                session.add(user)
                session.flush()

        print(
            "Platform administrator account created successfully. "
            "The password was stored as an Argon2 hash."
        )

    finally:
        engine.dispose()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(
            "Bootstrap failed. Check the workflow logs and configuration. "
            f"Error type: {type(exc).__name__}",
            file=sys.stderr,
        )
        sys.exit(1)
