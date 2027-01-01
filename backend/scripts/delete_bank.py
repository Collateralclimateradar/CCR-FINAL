"""Delete everything CCR holds about one bank, for the end of a pilot.

This runs from GitHub by hand. The web app has no such button, so a stolen
account cannot delete a bank. The bank must be suspended first.

Saved tests, screenings and the audit trail are append-only. Their guards are
lifted inside the one transaction that deletes the bank. PostgreSQL keeps
other writers out of those tables until it ends, and a failure undoes it all.

Encrypted backups are not touched here. GitHub removes them after 7 days.
"""

import sys

from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session

from ccr.db.base import Base
from ccr.models import Organization, User, UserRole
from ccr.services.audit import record_audit_event
from scripts.bootstrap_platform_admin import (
    INTERNAL_ORGANIZATION_NAME,
    expected_database_revision,
    normalize_database_url,
    required_env,
)

PREVIEW = "PREVIEW"
DELETE = "DELETE_BANK"
# Hashes that belong to no bank. Emptied, because some are made from the
# addresses of its staff. They only slow down password guessing.
SHARED = "login_throttles"


class Refused(Exception):
    """The reason is safe to print: the workflow logs are public."""


def _rows_of(table, bank_id):
    """The condition that selects the rows of the bank in a table."""

    if table.name == "organizations":
        return table.c.id == bank_id
    if "organization_id" in table.c:
        return table.c.organization_id == bank_id
    if table.name == "valuations":
        collaterals = Base.metadata.tables["collaterals"]
        return table.c.collateral_id.in_(
            select(collaterals.c.id).where(
                collaterals.c.organization_id == bank_id
            )
        )
    raise Refused(f"No rule says which bank the rows of {table.name} belong to.")


def _bank_tables():
    """Children before parents."""

    return [t for t in reversed(Base.metadata.sorted_tables) if t.name != SHARED]


def _count(session: Session, bank_id) -> int:
    return sum(
        session.scalar(
            select(func.count()).select_from(t).where(_rows_of(t, bank_id))
        )
        for t in _bank_tables()
    )


def _find(session: Session, name: str) -> Organization:
    revision = session.scalar(text("SELECT version_num FROM alembic_version"))
    if revision != expected_database_revision():
        raise Refused("The database and this code are different versions.")
    bank = session.scalars(
        select(Organization).where(Organization.name == name).with_for_update()
    ).first()
    if bank is None:
        raise Refused("No bank has exactly this name.")
    if bank.name == INTERNAL_ORGANIZATION_NAME or session.scalar(
        select(User.id).where(
            User.organization_id == bank.id,
            User.role == UserRole.PLATFORM_ADMIN.value,
        ).limit(1)
    ):
        raise Refused("This is the organization of CCR itself, not a bank.")
    if bank.is_active:
        raise Refused("The bank is still active. Suspend it in CCR first.")
    return bank


def _guards(session: Session, state: str) -> None:
    for table in _bank_tables():
        # USER leaves the foreign keys checked.
        session.execute(text(f'ALTER TABLE "{table.name}" {state} TRIGGER USER'))


def _delete(session: Session, bank_id) -> int:
    ccr = session.scalar(
        select(User.organization_id)
        .where(User.role == UserRole.PLATFORM_ADMIN.value)
        .limit(1)
    )
    if ccr is None:
        raise Refused("There is no CCR organization to keep the proof.")

    _guards(session, "DISABLE")
    deleted = sum(
        session.execute(t.delete().where(_rows_of(t, bank_id))).rowcount
        for t in _bank_tables()
    )
    session.execute(Base.metadata.tables[SHARED].delete())
    if _count(session, bank_id):
        raise Refused("Some records were left, so nothing was deleted.")
    _guards(session, "ENABLE")

    # The proof that it happened, without the name of the bank.
    record_audit_event(
        session, organization_id=ccr, actor_user_id=None,
        action="bank.deleted", entity_type="organization", entity_id=bank_id,
        after_data={"deleted_records": deleted},
    )
    return deleted


def main() -> None:
    name = required_env("CCR_DELETE_BANK_NAME")
    action = required_env("CCR_DELETE_BANK_ACTION")
    if action not in (PREVIEW, DELETE):
        raise Refused(f"Type {PREVIEW} or {DELETE}.")

    engine = create_engine(
        normalize_database_url(required_env("DATABASE_URL")),
        connect_args={"connect_timeout": 10},
        hide_parameters=True,
    )
    try:
        with Session(engine) as session, session.begin():
            # Rather stop than make the other banks wait.
            session.execute(text("SET LOCAL lock_timeout = '10s'"))
            bank_id = _find(session, name).id
            if action == PREVIEW:
                found = _count(session, bank_id)
            else:
                session.expunge_all()
                deleted = _delete(session, bank_id)
    finally:
        engine.dispose()

    if action == PREVIEW:
        print(f"The bank was found, with {found} records. Nothing was deleted.")
    else:
        print(f"The bank and its {deleted} records were deleted.")


if __name__ == "__main__":
    try:
        main()
    except Refused as exc:
        print(f"Refused: {exc}", file=sys.stderr)
        sys.exit(1)
    except Exception as exc:
        print(
            f"The run failed ({type(exc).__name__}). Run {PREVIEW} to see "
            "whether the bank is still there.", file=sys.stderr,
        )
        sys.exit(1)
