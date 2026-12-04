
"""Checks migrations, append-only protections, and downgrade behavior."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import DBAPIError

from ccr.core.config import get_settings
from ccr.db.base import Base
import ccr.models  # noqa: F401


BACKEND_DIR = Path(__file__).resolve().parent.parent

APPEND_ONLY_ERROR = "Climate screening records are append-only"
POSTGRES_RAISE_EXCEPTION = "P0001"


def _assert_statement_rejected(engine, statement, params):
    """Assert that a database trigger rejects a mutation for the expected reason."""
    with engine.connect() as connection:
        try:
            connection.execute(text(statement), params)
            connection.commit()

        except DBAPIError as exc:
            connection.rollback()

            original_error = exc.orig
            error_message = str(original_error)

            if APPEND_ONLY_ERROR not in error_message:
                raise AssertionError(
                    "The statement failed, but not because of the "
                    "climate screening append-only trigger. "
                    f"Actual database error: {error_message}"
                ) from exc

            sqlstate = (
                getattr(original_error, "sqlstate", None)
                or getattr(original_error, "pgcode", None)
            )

            if sqlstate is not None and sqlstate != POSTGRES_RAISE_EXCEPTION:
                raise AssertionError(
                    "The database returned an unexpected SQLSTATE "
                    f"for the append-only trigger: {sqlstate}"
                ) from exc

        else:
            raise AssertionError(
                "Expected the append-only trigger to reject this statement"
            )


def _seed_climate_screening_records(engine):
    """Insert minimal valid records for append-only trigger tests."""
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO organizations (
                    id, name, is_active, created_at, updated_at
                )
                VALUES (
                    :id, :name, :is_active, :created_at, :updated_at
                )
                """
            ),
            {
                "id": "00000000-0000-0000-0000-000000000001",
                "name": "Migration Test Organization",
                "is_active": True,
                "created_at": "2026-12-01 10:00:00",
                "updated_at": "2026-12-01 10:00:00",
            },
        )

        connection.execute(
            text(
                """
                INSERT INTO collaterals (
                    id, organization_id, external_ref, property_type,
                    is_synthetic, created_at, updated_at
                )
                VALUES (
                    :id, :organization_id, :external_ref, :property_type,
                    :is_synthetic, :created_at, :updated_at
                )
                """
            ),
            {
                "id": "00000000-0000-0000-0000-000000000002",
                "organization_id": "00000000-0000-0000-0000-000000000001",
                "external_ref": "MIGRATION-TEST-001",
                "property_type": "residential",
                "is_synthetic": True,
                "created_at": "2026-12-01 10:00:00",
                "updated_at": "2026-12-01 10:00:00",
            },
        )

        connection.execute(
            text(
                """
                INSERT INTO climate_location_screenings (
                    id, organization_id, collateral_id,
                    latitude, longitude, screened_at, retrieved_at,
                    is_synthetic, created_at, updated_at
                )
                VALUES (
                    :id, :organization_id, :collateral_id,
                    :latitude, :longitude, :screened_at, :retrieved_at,
                    :is_synthetic, :created_at, :updated_at
                )
                """
            ),
            {
                "id": "00000000-0000-0000-0000-000000000003",
                "organization_id": "00000000-0000-0000-0000-000000000001",
                "collateral_id": "00000000-0000-0000-0000-000000000002",
                "latitude": 25.2048,
                "longitude": 55.2708,
                "screened_at": "2026-12-01 10:00:00",
                "retrieved_at": "2026-12-01 10:00:00",
                "is_synthetic": True,
                "created_at": "2026-12-01 10:00:00",
                "updated_at": "2026-12-01 10:00:00",
            },
        )

        connection.execute(
            text(
                """
                INSERT INTO climate_location_hazard_results (
                    id, organization_id, collateral_id, screening_id,
                    hazard, level, source, retrieved_at,
                    latitude, longitude, assessment_scope,
                    created_at, updated_at
                )
                VALUES (
                    :id, :organization_id, :collateral_id, :screening_id,
                    :hazard, :level, :source, :retrieved_at,
                    :latitude, :longitude, :assessment_scope,
                    :created_at, :updated_at
                )
                """
            ),
            {
                "id": "00000000-0000-0000-0000-000000000004",
                "organization_id": "00000000-0000-0000-0000-000000000001",
                "collateral_id": "00000000-0000-0000-0000-000000000002",
                "screening_id": "00000000-0000-0000-0000-000000000003",
                "hazard": "flood",
                "level": "high",
                "source": "migration-test",
                "retrieved_at": "2026-12-01 10:00:00",
                "latitude": 25.2048,
                "longitude": 55.2708,
                "assessment_scope": "administrative_area",
                "created_at": "2026-12-01 10:00:00",
                "updated_at": "2026-12-01 10:00:00",
            },
        )


def _assert_climate_screenings_are_append_only(engine):
    """Verify UPDATE and DELETE are rejected for both screening tables."""
    _assert_statement_rejected(
        engine,
        """
        UPDATE climate_location_screenings
        SET latitude = :latitude
        WHERE id = :id
        """,
        {
            "latitude": 26.0,
            "id": "00000000-0000-0000-0000-000000000003",
        },
    )

    _assert_statement_rejected(
        engine,
        """
        DELETE FROM climate_location_screenings
        WHERE id = :id
        """,
        {"id": "00000000-0000-0000-0000-000000000003"},
    )

    _assert_statement_rejected(
        engine,
        """
        UPDATE climate_location_hazard_results
        SET level = :level
        WHERE id = :id
        """,
        {
            "level": "low",
            "id": "00000000-0000-0000-0000-000000000004",
        },
    )

    _assert_statement_rejected(
        engine,
        """
        DELETE FROM climate_location_hazard_results
        WHERE id = :id
        """,
        {"id": "00000000-0000-0000-0000-000000000004"},
    )

    with engine.connect() as connection:
        screening = connection.execute(
            text(
                """
                SELECT latitude
                FROM climate_location_screenings
                WHERE id = :id
                """
            ),
            {"id": "00000000-0000-0000-0000-000000000003"},
        ).one_or_none()

        hazard_result = connection.execute(
            text(
                """
                SELECT level
                FROM climate_location_hazard_results
                WHERE id = :id
                """
            ),
            {"id": "00000000-0000-0000-0000-000000000004"},
        ).one_or_none()

        screening_count = connection.execute(
            text("SELECT COUNT(*) FROM climate_location_screenings")
        ).scalar_one()

        result_count = connection.execute(
            text("SELECT COUNT(*) FROM climate_location_hazard_results")
        ).scalar_one()

        assert screening is not None
        assert float(screening.latitude) == 25.2048

        assert hazard_result is not None
        assert hazard_result.level == "high"

        assert screening_count == 1
        assert result_count == 1


def test_migration_matches_models_and_can_be_undone(tmp_path, monkeypatch):
    db_url = f"sqlite:///{tmp_path / 'migration_test.db'}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    get_settings.cache_clear()

    engine = None

    try:
        cfg = Config(str(BACKEND_DIR / "alembic.ini"))
        cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))

        command.upgrade(cfg, "head")

        engine = create_engine(db_url)
        inspector = inspect(engine)

        tables = set(inspector.get_table_names()) - {"alembic_version"}
        assert tables == set(Base.metadata.tables)

        for name, table in Base.metadata.tables.items():
            migrated = {
                column["name"]
                for column in inspector.get_columns(name)
            }
            assert migrated == {
                column.name for column in table.columns
            }, name

        _seed_climate_screening_records(engine)
        _assert_climate_screenings_are_append_only(engine)

        command.downgrade(cfg, "base")

        inspector = inspect(engine)
        remaining_tables = set(inspector.get_table_names()) - {
            "alembic_version"
        }
        assert remaining_tables == set()

    finally:
        if engine is not None:
            engine.dispose()

        get_settings.cache_clear()
