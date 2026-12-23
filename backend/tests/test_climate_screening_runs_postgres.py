"""Parallel workers on one screening run (PostgreSQL)."""

import os
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from ccr.models import ClimateLocationScreening, Collateral, Organization
from ccr.services.climate_data_provider import ClimateHazardResult, HazardLevel
from ccr.services.climate_screening_runs import (
    ScreeningRunConflictError,
    count_items,
    get_run,
    process_batch,
    start_run,
)


class SteadyProvider:
    name = "steady"

    def assess_location(self, *, latitude, longitude, hazards):
        return [
            ClimateHazardResult(
                source=self.name,
                hazard=hazard,
                level=HazardLevel.LOW,
                retrieved_at=datetime.now(timezone.utc),
                latitude=latitude,
                longitude=longitude,
            )
            for hazard in hazards
        ]


def test_parallel_workers_screen_each_collateral_exactly_once():
    url = os.environ.get("DATABASE_URL", "")
    if "postgresql" not in url:
        pytest.skip("This test requires PostgreSQL.")

    engine = create_engine(url)
    org = uuid.uuid4()
    total = 60

    with Session(engine, expire_on_commit=False) as db:
        db.add(Organization(id=org, name=f"Parallel {org}"))
        db.flush()
        db.add_all(
            Collateral(
                organization_id=org,
                external_ref=f"C{index:03}",
                property_type="villa",
                latitude=Decimal("25.2"),
                longitude=Decimal("55.27"),
                is_synthetic=True,
            )
            for index in range(total)
        )
        db.commit()
        run = start_run(
            db, organization_id=org, scope="needing",
            max_age_days=None, actor_user_id=None,
        )
        run_id = run.id

        with pytest.raises(ScreeningRunConflictError):
            start_run(
                db, organization_id=org, scope="all",
                max_age_days=None, actor_user_id=None,
            )

    def work(_):
        while True:
            with Session(engine) as db:
                try:
                    process_batch(
                        db, organization_id=org, run_id=run_id,
                        provider=SteadyProvider(), actor_user_id=None, limit=7,
                    )
                except ScreeningRunConflictError:
                    return

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(work, range(4)))

    with Session(engine) as db:
        assert get_run(db, organization_id=org, run_id=run_id).status == "completed"
        assert count_items(db, run_id)["succeeded"] == total
        screened = Counter(
            db.scalars(
                select(ClimateLocationScreening.collateral_id).where(
                    ClimateLocationScreening.organization_id == org
                )
            )
        )
    assert len(screened) == total
    assert set(screened.values()) == {1}
    engine.dispose()
