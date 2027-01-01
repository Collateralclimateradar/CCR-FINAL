"""Run the real CCR API and web app for the acceptance tests.

Only the two external services are replaced: the climate data source and the
AI model. Everything else, including PostgreSQL, is the production code.

    DATABASE_URL=postgresql+psycopg://user:pass@localhost/ccr_e2e python e2e/server.py

The database is emptied on every start. Its name must end in "_e2e".
"""

import io
import json
import os
import sys
import threading
from dataclasses import replace
from datetime import datetime, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
API_PORT = 8700
WEB_PORT = 8701
PRODUCTION_API = "https://ccr-backend-oep5.onrender.com"

ADMIN_EMAIL = "platform@ccr-e2e.com"
ADMIN_PASSWORD = "Acceptance-Platform-7291"

os.environ["ENVIRONMENT"] = "test"
os.environ["JWT_SECRET"] = "acceptance-tests-only-0123456789-0123456789-0123456789"
os.environ["CORS_ALLOWED_ORIGINS"] = f"http://localhost:{WEB_PORT}"
os.environ["LOG_LEVEL"] = "WARNING"
sys.path.insert(0, str(ROOT / "backend"))

import uvicorn  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from openpyxl import Workbook  # noqa: E402
from sqlalchemy import create_engine, text, update  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from ccr.ai.dependencies import get_ai_provider, get_optional_ai_provider  # noqa: E402
from ccr.ai.providers.base import AIResponse  # noqa: E402
from ccr.api.v1.climate_location_screening import get_climate_data_provider  # noqa: E402
from ccr.core.config import get_settings  # noqa: E402
from ccr.core.security import hash_password  # noqa: E402
from ccr.main import app  # noqa: E402
from ccr.models import Organization, User  # noqa: E402
from ccr.services.climate_data_provider import (  # noqa: E402
    STATED_AREA_LEVEL,
    ClimateDataNotCoveredError,
    ClimateDataUnavailableError,
    ClimateHazard,
    ClimateHazardResult,
    HazardLevel,
)
from ccr.services.uae_climate_provider import UAEClimateProvider  # noqa: E402


class ControlledClimateSource:
    """Fixed levels per emirate. The tests can switch the source off."""

    name = "acceptance-climate-source"
    available = True

    AREAS = (
        # (southern latitude limit, name, flood, coastal, extreme heat)
        (25.60, "Ras Al-Khaimah", HazardLevel.HIGH, HazardLevel.MODERATE, HazardLevel.HIGH),
        (24.90, "Dubai", HazardLevel.MODERATE, HazardLevel.LOW, HazardLevel.HIGH),
        (22.00, "Abu Dhabi", HazardLevel.LOW, HazardLevel.VERY_HIGH, HazardLevel.HIGH),
    )

    def assess_location(self, *, latitude, longitude, hazards):
        if not self.available:
            raise ClimateDataUnavailableError("The source is switched off.")
        if not (22 <= latitude <= 27 and 51 <= longitude <= 57):
            raise ClimateDataNotCoveredError("Outside the covered area.")
        _, area, *levels = next(a for a in self.AREAS if latitude >= a[0])
        return self._results(area, levels, "emirate", latitude, longitude, hazards)

    def assess_stated_area(self, *, area, latitude, longitude, hazards):
        if not self.available:
            raise ClimateDataUnavailableError("The source is switched off.")
        _, _, *levels = next(a for a in self.AREAS if a[1] == area)
        return self._results(area, levels, STATED_AREA_LEVEL, latitude, longitude, hazards)

    def refine_to_point(self, results, *, latitude, longitude):
        """Use the real coastal map, only for the records of its own test."""

        if round(float(latitude), 4) not in (25.1972, 25.1950, 25.1124):
            return results
        named = [replace(result, source="thinkhazard") for result in results]
        return UAEClimateProvider.refine_to_point(
            UAEClimateProvider.__new__(UAEClimateProvider),
            named, latitude=latitude, longitude=longitude,
        )

    def _results(self, area, levels, administrative_level, latitude, longitude, hazards):
        by_hazard = dict(
            zip((ClimateHazard.FLOOD, ClimateHazard.COASTAL, ClimateHazard.EXTREME_HEAT), levels)
        )
        return [
            ClimateHazardResult(
                source=self.name,
                hazard=hazard,
                level=by_hazard[hazard],
                retrieved_at=datetime.now(timezone.utc),
                latitude=latitude,
                longitude=longitude,
                reference_url="https://example.com/acceptance",
                assessment_scope="administrative_area",
                administrative_area=area,
                administrative_level=administrative_level,
            )
            for hazard in hazards
        ]


class ControlledModel:
    """Returns markup on purpose: the web app must show it as plain text."""

    provider_name = "acceptance-model"

    async def generate(self, request):
        return AIResponse(
            content="## Summary\n**Flood** needs review.\n- <img src=x onerror=alert(1)>",
            provider=self.provider_name,
            model="acceptance-model-1",
        )


class ControlledColumnModel:
    """Understands two names that are not in CCR's own lists."""

    provider_name = "acceptance-model"

    async def generate(self, request):
        data = json.loads(request.messages[-1].content)
        if "goal" in data and "property_types" in data:
            answer = (
                {"understood": True, "kind": "reduce_pct", "value": 50}
                if "half" in data["goal"] else {"understood": False}
            )
            return AIResponse(
                content=json.dumps(answer), provider=self.provider_name,
                model="acceptance-model-1",
            )
        if "first_loans" in data:
            first = data["first_loans"][0]
            return AIResponse(
                content=(
                    f"Memo to the risk committee\n\nStart with {first['properties'][0]}. "
                    f"It needs AED {first['amount']}."
                ),
                provider=self.provider_name, model="acceptance-model-1",
            )
        if "steps" in data or "problems" in data or "people" in data:
            arabic = "Arabic" in request.messages[0].content
            text = "ابدأ بالخطوة الأولى." if arabic else "Begin at the top. <img src=x onerror=alert(1)>"
            if "people" in data:
                text = f"{text} {data['people'][0]['person']}"
            return AIResponse(
                content=text, provider=self.provider_name, model="acceptance-model-1",
            )
        if "tasks" in data:
            arabic = "Arabic" in request.messages[0].content
            text = (
                "ابدأ بالمهمة الأولى، فهي الأهم اليوم." if arabic
                else "Start with the first task. <img src=x onerror=alert(1)>"
            )
            return AIResponse(
                content=json.dumps({"headline": text, "reasons": {}}),
                provider=self.provider_name, model="acceptance-model-1",
            )
        if "columns" in data:
            answer = {"columns": [
                {"index": column["index"], "field": "city", "confident": False}
                for column in data["columns"] if column["name"] == "Town or area"
            ]}
        else:
            answer = {"types": {name: "villa" for name in data["names"] if name == "قصر"}}
        return AIResponse(
            content=json.dumps(answer), provider=self.provider_name, model="acceptance-model-1"
        )


source = ControlledClimateSource()
app.dependency_overrides[get_climate_data_provider] = lambda: source
app.dependency_overrides[get_ai_provider] = lambda: ControlledModel()
app.dependency_overrides[get_optional_ai_provider] = lambda: ControlledColumnModel()


def bank_workbook():
    """A guide sheet first, then the collateral, as banks often send it."""

    book = Workbook()
    book.active.title = "Data guide"
    book.active.append(["column_name", "category", "description"])
    book.active.append(["asset_id", "Asset", "Unique ID"])
    sheet = book.create_sheet("Main data")
    sheet.append(["asset_id", "emirate", "latitude", "longitude", "collateral_type", "asset_category"])
    sheet.append(["UAE-1", "Dubai", 25.2, 55.27, "Real Estate", "Office Complex"])
    sheet.append(["UAE-2", "Sharjah", 25.3, 55.4, "Equipment", "Data Center"])
    output = io.BytesIO()
    book.save(output)
    return output.getvalue()


class WebApp(SimpleHTTPRequestHandler):
    """Serve frontend/ with only the API address and, on request, the map key changed."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT / "frontend"), **kwargs)

    def do_GET(self):
        if self.path == "/test/bank-file.xlsx":
            self.send_response(200)
            self.end_headers()
            self.wfile.write(bank_workbook())
        elif self.path.split("?")[0] in ("/", "/index.html"):
            page = (ROOT / "frontend/index.html").read_text("utf-8")
            assert PRODUCTION_API in page
            body = page.replace(PRODUCTION_API, f"http://localhost:{API_PORT}")
            if self.path.endswith("?map-key=test-key"):
                empty = 'name="ccr-map-api-key" content=""'
                assert empty in body
                body = body.replace(empty, empty[:-1] + 'test-key"')
            body = body.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            super().do_GET()

    def do_POST(self):
        if self.path in ("/test/climate-source/on", "/test/climate-source/off"):
            source.available = self.path.endswith("/on")
            self.send_response(204)
        elif self.path == "/test/expire-temporary-passwords":
            with Session(create_engine(os.environ["DATABASE_URL"])) as db:
                db.execute(
                    update(User)
                    .where(User.must_change_password)
                    .values(temporary_password_expires_at=User.created_at)
                )
                db.commit()
            self.send_response(204)
        elif self.path in ("/test/two-step/on", "/test/two-step/off"):
            # Off at first, so that the other steps sign in with a password.
            on = self.path.endswith("/on")
            get_settings().mfa_encryption_key = "acceptance-key-" * 3 if on else ""
            self.send_response(204)
        else:
            self.send_response(404)
        self.end_headers()

    def log_message(self, *args):
        pass


def prepare_database():
    url = make_url(os.environ["DATABASE_URL"])
    if not (url.database or "").endswith("_e2e"):
        sys.exit('Refusing to empty a database whose name does not end in "_e2e".')

    engine = create_engine(url)
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA public CASCADE"))
        connection.execute(text("CREATE SCHEMA public"))

    config = Config(str(ROOT / "backend/alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "backend/migrations"))
    command.upgrade(config, "head")

    with Session(engine) as session:
        organization = Organization(name="CCR Platform")
        session.add(organization)
        session.flush()
        session.add(
            User(
                organization_id=organization.id,
                email=ADMIN_EMAIL,
                full_name="Platform Operator",
                password_hash=hash_password(ADMIN_PASSWORD),
                role="platform_admin",
            )
        )
        session.commit()
    engine.dispose()


if __name__ == "__main__":
    prepare_database()
    web = ThreadingHTTPServer(("localhost", WEB_PORT), WebApp)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    uvicorn.run(app, host="localhost", port=API_PORT, log_level="warning")
