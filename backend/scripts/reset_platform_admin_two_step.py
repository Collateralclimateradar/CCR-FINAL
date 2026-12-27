"""Forget the lost phone of a CCR platform administrator.

A bank administrator helps the staff of the bank, and a platform administrator
helps bank administrators. Nobody stands above the platform administrator, so
this runs from GitHub by hand. The password is still needed to sign in.
"""

import sys

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from ccr.models import User, UserRole
from ccr.services import two_step
from scripts.bootstrap_platform_admin import (
    normalize_database_url,
    required_env,
)


def main() -> None:
    email = required_env("CCR_PLATFORM_ADMIN_EMAIL").lower()
    engine = create_engine(
        normalize_database_url(required_env("DATABASE_URL"))
    )
    try:
        with Session(engine) as session, session.begin():
            user = session.scalars(
                select(User).where(
                    func.lower(User.email) == email,
                    User.role == UserRole.PLATFORM_ADMIN.value,
                )
            ).first()
            if user is None:
                raise RuntimeError("No platform administrator has this email.")
            two_step.reset(session, user, user)
    finally:
        engine.dispose()
    # The workflow logs are public, so the email is not printed.
    print("Two-step sign-in was reset. Set it up again at the next sign-in.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Reset failed. Error type: {type(exc).__name__}", file=sys.stderr)
        sys.exit(1)
