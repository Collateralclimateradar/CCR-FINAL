
name: Backend tests

on:
  push:
    branches: [ccr-saas-developmenT, "fix/**"]
  pull_request:
    branches: [ccr-saas-developmenT]
  workflow_dispatch:

permissions:
  contents: read

jobs:
  test:
    runs-on: ubuntu-latest
    timeout-minutes: 15

    defaults:
      run:
        working-directory: backend

    services:
      postgres:
        image: postgis/postgis:16-3.4
        env:
          POSTGRES_USER: ci_user
          POSTGRES_PASSWORD: ci_only_password
          POSTGRES_DB: ci_db
        ports:
          - 5432:5432
        options: >-
          --health-cmd "pg_isready -U ci_user -d ci_db"
          --health-interval 5s
          --health-timeout 5s
          --health-retries 10

    env:
      CI_DATABASE_URL: postgresql+psycopg://ci_user:ci_only_password@localhost:5432/ci_db

    steps:
      - uses: actions/checkout@v7.0.1

      - uses: actions/setup-python@v7.1.0
        with:
          python-version: "3.12"

      - name: Install dependencies
        run: pip install -r requirements-dev.txt

      - name: Run tests
        run: pytest -v

      - name: Migrate real PostgreSQL
        env:
          DATABASE_URL: ${{ env.CI_DATABASE_URL }}
        run: alembic upgrade head

      - name: Run climate screening PostgreSQL lock test
        env:
          DATABASE_URL: ${{ env.CI_DATABASE_URL }}
        run: pytest -q tests/test_climate_location_screening_postgres.py

      - name: Verify append-only protection on real PostgreSQL
        env:
          DATABASE_URL: ${{ env.CI_DATABASE_URL }}
        run: |
          python - <<'PY'
          from datetime import datetime, timezone
          import os

          from sqlalchemy import create_engine, text
          from sqlalchemy.exc import DBAPIError

          engine = create_engine(os.environ["DATABASE_URL"])

          organization_id = "00000000-0000-0000-0000-000000000001"
          collateral_id = "00000000-0000-0000-0000-000000000002"
          screening_id = "00000000-0000-0000-0000-000000000003"
          result_id = "00000000-0000-0000-0000-000000000004"
          audit_log_id = "00000000-0000-0000-0000-000000000005"

          now = datetime.now(timezone.utc)

          with engine.begin() as connection:
              connection.execute(
                  text("""
                      INSERT INTO organizations
                      (id, name, is_active, created_at, updated_at)
                      VALUES
                      (:id, :name, TRUE, :created_at, :updated_at)
                  """),
                  {
                      "id": organization_id,
                      "name": "PostgreSQL Immutability Test",
                      "created_at": now,
                      "updated_at": now,
                  },
              )

              connection.execute(
                  text("""
                      INSERT INTO collaterals
                      (id, organization_id, external_ref, property_type,
                       is_synthetic, created_at, updated_at)
                      VALUES
                      (:id, :organization_id, :external_ref, :property_type,
                       TRUE, :created_at, :updated_at)
                  """),
                  {
                      "id": collateral_id,
                      "organization_id": organization_id,
                      "external_ref": "PG-IMMUTABILITY-001",
                      "property_type": "residential",
                      "created_at": now,
                      "updated_at": now,
                  },
              )

              connection.execute(
                  text("""
                      INSERT INTO climate_location_screenings
                      (id, organization_id, collateral_id, latitude,
                       longitude, screened_at, retrieved_at, is_synthetic,
                       created_at, updated_at)
                      VALUES
                      (:id, :organization_id, :collateral_id, 25.2048,
                       55.2708, :now, :now, TRUE, :now, :now)
                  """),
                  {
                      "id": screening_id,
                      "organization_id": organization_id,
                      "collateral_id": collateral_id,
                      "now": now,
                  },
              )

              connection.execute(
                  text("""
                      INSERT INTO climate_location_hazard_results
                      (id, organization_id, collateral_id, screening_id,
                       hazard, level, source, retrieved_at, latitude,
                       longitude, assessment_scope, created_at, updated_at)
                      VALUES
                      (:id, :organization_id, :collateral_id, :screening_id,
                       'flood', 'high', 'ci-test', :now, 25.2048,
                       55.2708, 'administrative_area', :now, :now)
                  """),
                  {
                      "id": result_id,
                      "organization_id": organization_id,
                      "collateral_id": collateral_id,
                      "screening_id": screening_id,
                      "now": now,
                  },
              )

              connection.execute(
                  text("""
                      INSERT INTO audit_logs
                      (id, organization_id, actor_user_id, action,
                       entity_type, entity_id, before_data, after_data,
                       created_at)
                      VALUES
                      (:id, :organization_id, NULL, 'ci_test',
                       'collateral', :entity_id, NULL, NULL, :now)
                  """),
                  {
                      "id": audit_log_id,
                      "organization_id": organization_id,
                      "entity_id": collateral_id,
                      "now": now,
                  },
              )

          def assert_rejected(statement, params, description):
              with engine.connect() as connection:
                  try:
                      connection.execute(text(statement), params)
                      connection.commit()
                  except DBAPIError as exc:
                      connection.rollback()
                      if "append-only" not in str(exc.orig).lower():
                          raise AssertionError(
                              f"{description} failed for an unexpected reason: {exc}"
                          ) from exc
                  else:
                      raise AssertionError(
                          f"PostgreSQL did not block: {description}"
                      )

          assert_rejected(
              """
              UPDATE climate_location_screenings
              SET latitude = 26.0
              WHERE id = :id
              """,
              {"id": screening_id},
              "screening UPDATE",
          )

          assert_rejected(
              """
              DELETE FROM climate_location_screenings
              WHERE id = :id
              """,
              {"id": screening_id},
              "screening DELETE",
          )

          assert_rejected(
              """
              UPDATE climate_location_hazard_results
              SET level = 'low'
              WHERE id = :id
              """,
              {"id": result_id},
              "hazard result UPDATE",
          )

          assert_rejected(
              """
              DELETE FROM climate_location_hazard_results
              WHERE id = :id
              """,
              {"id": result_id},
              "hazard result DELETE",
          )

          assert_rejected(
              """
              UPDATE audit_logs
              SET action = 'modified'
              WHERE id = :id
              """,
              {"id": audit_log_id},
              "audit log UPDATE",
          )

          assert_rejected(
              """
              DELETE FROM audit_logs
              WHERE id = :id
              """,
              {"id": audit_log_id},
              "audit log DELETE",
          )

          with engine.connect() as connection:
              screening_count = connection.execute(
                  text("""
                      SELECT COUNT(*) FROM climate_location_screenings
                      WHERE id = :id
                  """),
                  {"id": screening_id},
              ).scalar_one()

              result_count = connection.execute(
                  text("""
                      SELECT COUNT(*) FROM climate_location_hazard_results
                      WHERE id = :id
                  """),
                  {"id": result_id},
              ).scalar_one()

              audit_log_count = connection.execute(
                  text("""
                      SELECT COUNT(*) FROM audit_logs
                      WHERE id = :id
                  """),
                  {"id": audit_log_id},
              ).scalar_one()

              assert screening_count == 1
              assert result_count == 1
              assert audit_log_count == 1

          engine.dispose()
          print("PostgreSQL append-only protection verified successfully.")
          PY

      - name: Health check against real PostgreSQL
        env:
          DATABASE_URL: ${{ env.CI_DATABASE_URL }}
        run: |
          uvicorn ccr.main:app --port 8000 &

          for attempt in $(seq 1 30); do
            if curl --fail --silent \
              http://localhost:8000/api/v1/health \
              --output health.json; then
              break
            fi

            if [ "$attempt" -eq 30 ]; then
              echo "Health check failed after 60 seconds."
              exit 1
            fi

            sleep 2
          done

          grep -q '"status":"healthy"' health.json
          cat health.json

      - name: Undo migration on real PostgreSQL
        env:
          DATABASE_URL: ${{ env.CI_DATABASE_URL }}
        run: alembic downgrade base
