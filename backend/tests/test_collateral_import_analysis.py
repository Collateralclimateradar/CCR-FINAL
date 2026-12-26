"""Imports of bank files whose columns do not follow the CCR template."""

import asyncio
import io
import json
from decimal import Decimal

import pytest
from openpyxl import Workbook
from sqlalchemy import select
from sqlalchemy.orm import Session

from ccr.ai.dependencies import get_optional_ai_provider
from ccr.ai.providers.base import AIResponse
from ccr.main import app
from ccr.models import AuditLog, Collateral
from ccr.services import ai_budget, collateral_column_mapping, collateral_import

ARABIC = (
    "رقم العقار,نوع العقار,الإمارة,المدينة,خط العرض,خط الطول,اسم المالك\n"
    "P-1,فيلا,دبي,دبي,25.2048493827,55.2708,Sensitive Owner\n"
    "P-2,شقة,أبوظبي,العين,٢٤٫٤٥,٥٤٫٣٨,Another Owner\n"
)


class Model:
    """Answers with the given JSON values and keeps what it was sent."""

    provider_name = "test-model"

    def __init__(self, *answers):
        self.answers = list(answers)
        self.sent = []

    async def generate(self, request):
        self.sent.append(request.messages[-1].content)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return AIResponse(
            content=answer if isinstance(answer, str) else json.dumps(answer),
            provider=self.provider_name,
            model="test-1",
        )


class Bank:
    def __init__(self, env, role="analyst"):
        self.env = env
        self.id = env.bank()
        self.headers = env.headers(self.id, role)
        self.use(None)

    def use(self, model):
        app.dependency_overrides[get_optional_ai_provider] = lambda: model
        return model

    def post(self, path, content, mapping=None, name="portfolio.csv"):
        if isinstance(content, str):
            content = content.encode()
        return self.env.client.post(
            f"/api/v1/organizations/{self.id}/collaterals/{path}",
            files={"file": (name, content)},
            data={"mapping": json.dumps(mapping)} if mapping else {},
            headers=self.headers,
        )

    def analyze(self, content, mapping=None, **kwargs):
        response = self.post("import/analyze", content, mapping, **kwargs)
        assert response.status_code == 200, response.text
        return response.json()

    def records(self):
        with Session(self.env.engine) as db:
            return list(
                db.scalars(select(Collateral).order_by(Collateral.external_ref))
            )


@pytest.fixture
def bank(api_env):
    return Bank(api_env)


def fields(result):
    return {column["name"]: column["field"] for column in result["columns"]}


def test_arabic_columns_are_understood_without_ai(bank):
    result = bank.analyze(ARABIC)

    assert fields(result) == {
        "رقم العقار": "external_ref",
        "نوع العقار": "property_type",
        "الإمارة": "region",
        "المدينة": "city",
        "خط العرض": "latitude",
        "خط الطول": "longitude",
        "اسم المالك": None,
    }
    assert result["missing"] == ["is_synthetic"]
    assert result["preview"]["valid_rows"] == 2
    assert result["ai"] == "not_needed" or result["ai"] == "unavailable"
    assert bank.records() == []


def test_the_reviewed_mapping_is_what_gets_imported(bank):
    mapping = {**bank.analyze(ARABIC)["mapping"], "is_synthetic": False}

    report = bank.post("import", ARABIC, mapping)

    assert report.status_code == 200, report.text
    assert report.json()["imported_rows"] == 2
    first, second = bank.records()
    assert (first.property_type, first.region, first.city) == ("villa", "Dubai", "Dubai")
    assert first.latitude == Decimal("25.204849")
    assert first.is_synthetic is False
    assert (second.property_type, second.region, second.city) == ("apartment", "Abu Dhabi", "Al Ain")
    assert (second.latitude, second.longitude) == (Decimal("24.45"), Decimal("54.38"))
    assert "Owner" not in repr([vars(row) for row in bank.records()])

    with Session(bank.env.engine) as db:
        audit = db.scalars(
            select(AuditLog).where(AuditLog.action == "collateral.imported")
        ).one()
    assert audit.after_data["columns"]["external_ref"] == "رقم العقار"


def test_real_or_demo_is_never_guessed(bank):
    mapping = bank.analyze(ARABIC)["mapping"]

    assert bank.post("import", ARABIC, mapping).status_code == 422
    assert bank.records() == []


def test_ai_gets_column_names_and_property_types_only(bank):
    model = bank.use(Model(
        {"columns": [{"index": 0, "field": "external_ref", "confident": True}]},
        {"types": {"قصر": "villa"}},
    ))
    content = (
        "Our file number,Property type,City,Owner name,Lat,Long\n"
        "SECRET-REF,قصر,Secretville,Secret Person,25.111111,55.222222\n"
    )

    result = bank.analyze(content)

    assert fields(result)["Our file number"] == "external_ref"
    assert result["ai"] == "used"
    assert result["mapping"]["property_types"] == {"قصر": "villa"}
    sent = "\n".join(model.sent)
    assert "Our file number" in sent and "قصر" in sent
    for secret in ("SECRET-REF", "Secretville", "Secret Person", "25.111", "55.222"):
        assert secret not in sent


def test_first_data_row_is_not_sent_when_there_are_no_column_names(bank):
    model = bank.use(Model())

    result = bank.analyze("Sara Ali,villa,Dubai\nOmar Said,villa,Dubai\n")

    assert model.sent == []
    assert "external_ref" in result["missing"]
    assert result["preview"] is None


def test_values_are_not_sent_from_a_type_column_only_ai_identified(bank):
    model = bank.use(Model({"columns": [
        {"index": 1, "field": "property_type", "confident": True},
    ]}))

    bank.analyze("Collateral ID,Holder,City\nC-1,Secret Person,Dubai\n")

    assert len(model.sent) == 1
    assert "Secret Person" not in model.sent[0]


@pytest.mark.parametrize("answer", [
    RuntimeError("down"),
    "not json",
    {"columns": "wrong"},
    [1, 2],
])
def test_import_continues_when_ai_fails(bank, answer):
    bank.use(Model(answer))

    result = bank.analyze("Collateral ID,Property type,Something\nC-1,villa,x\n")

    assert result["ai"] == "unavailable"
    assert result["preview"]["valid_rows"] == 1


def test_ai_cannot_choose_unknown_taken_or_protected_fields(bank):
    bank.use(Model({"columns": [
        {"index": 2, "field": "external_ref", "confident": True},
        {"index": 3, "field": "is_synthetic", "confident": True},
        {"index": 4, "field": "organization_id", "confident": True},
        {"index": 99, "field": "city", "confident": True},
    ]}))

    result = bank.analyze(
        "Collateral ID,Property type,Alpha,Beta,Gamma\nC-1,villa,a,true,c\n"
    )

    assert [column["field"] for column in result["columns"]] == [
        "external_ref", "property_type", None, None, None,
    ]


def test_an_unconfident_answer_needs_review(bank):
    bank.use(Model({"columns": [
        {"index": 2, "field": "city", "confident": False},
    ]}))

    result = bank.analyze("Collateral ID,Property type,Place\nC-1,villa,Dubai\n")

    assert result["columns"][2]["field"] == "city"
    assert result["columns"][2]["needs_review"] is True


def test_a_confident_answer_that_the_values_contradict_needs_review(bank):
    bank.use(Model({"columns": [
        {"index": 2, "field": "latitude", "confident": True},
        {"index": 3, "field": "longitude", "confident": True},
    ]}))

    result = bank.analyze(
        "Collateral ID,Property type,North,Plot\nC-1,villa,25.2,Block A\nC-2,villa,25.3,Block B\n"
    )

    assert [column["needs_review"] for column in result["columns"]] == [
        False, False, False, True,
    ]


def test_exchanged_coordinate_columns_need_review(bank):
    result = bank.analyze(
        "Collateral ID,Property type,Latitude,Longitude\nC-1,villa,55.27,25.20\nC-2,villa,54.38,24.45\n"
    )

    assert [column["needs_review"] for column in result["columns"]] == [
        False, False, True, True,
    ]


def test_a_reference_column_with_repeated_values_needs_review(bank):
    result = bank.analyze(
        "Collateral ID,Property type\nC-1,villa\nC-1,villa\nC-1,villa\n"
    )

    assert result["columns"][0]["needs_review"] is True


def test_one_coordinate_column_asks_for_the_other(bank):
    result = bank.analyze("Collateral ID,Property type,Latitude\nC-1,villa,25.2\n")

    assert "longitude" in result["missing"]


def test_a_combined_coordinates_column_is_split(bank):
    content = 'Collateral ID,Property type,Coordinates\nC-1,villa,"25.2048, 55.2708"\nC-2,villa,somewhere\n'
    mapping = {**bank.analyze(content)["mapping"], "is_synthetic": True}

    report = bank.post("import", content, mapping).json()

    assert (report["imported_rows"], report["skipped_rows"]) == (1, 1)
    [record] = bank.records()
    assert (record.latitude, record.longitude) == (Decimal("25.2048"), Decimal("55.2708"))


def test_title_rows_above_the_header_keep_excel_row_numbers(bank):
    book = Workbook()
    sheet = book.active
    for row in (
        ["Falcon Bank portfolio"], [],
        ["Collateral ID", "Property type", "Notes"],
        ["C-1", "villa", "x"], [], ["C-2", None, "y"],
    ):
        sheet.append(row)
    output = io.BytesIO()
    book.save(output)

    result = bank.analyze(output.getvalue(), name="portfolio.xlsx")

    assert result["preview"]["total_rows"] == 2
    [invalid] = [row for row in result["preview"]["rows"] if not row["is_valid"]]
    assert invalid["row_number"] == 6


def test_semicolon_files_are_read(bank):
    result = bank.analyze("Collateral ID;Property type;City\nC-1;villa;Dubai\n")

    assert result["preview"]["valid_rows"] == 1


def test_a_shifted_csv_row_is_rejected(bank):
    result = bank.analyze("Collateral ID,Property type\nC-1,villa,extra\nC-2,villa\n")

    assert result["preview"]["valid_rows"] == 1
    assert result["preview"]["issues"][0]["code"] == "EXTRA_VALUES"


def test_unknown_types_and_places_are_kept_as_written(bank):
    content = "Collateral ID,Property type,Emirate\nC-1,Lighthouse,Atlantis\n"
    mapping = {**bank.analyze(content)["mapping"], "is_synthetic": True}
    bank.post("import", content, mapping)

    [record] = bank.records()
    assert (record.property_type, record.region) == ("Lighthouse", "Atlantis")


def test_a_person_can_change_the_mapping(bank):
    model = bank.use(Model())
    content = "Code,Kind,Collateral ID\nC-1,villa,same\nC-2,villa,same\n"
    mapping = {
        "header_row": 1,
        "columns": [{"index": 0, "field": "external_ref"}, {"index": 1, "field": "property_type"}],
        "is_synthetic": True,
        "property_types": None,
    }

    result = bank.analyze(content, mapping)

    assert model.sent == []
    assert result["missing"] == []
    assert result["preview"]["valid_rows"] == 2
    assert bank.post("import", content, result["mapping"]).json()["imported_rows"] == 2


@pytest.mark.parametrize("change", [
    {"columns": [{"index": 0, "field": "organization_id"}]},
    {"columns": [{"index": 0, "field": "city"}, {"index": 1, "field": "city"}]},
    {"columns": [{"index": 0, "field": "city"}, {"index": 0, "field": "region"}]},
    {"columns": [{"index": 50, "field": "city"}]},
    {"header_row": 0},
    {"header_row": 900},
    {"surprise": 1},
])
def test_an_invalid_mapping_is_refused(bank, change):
    mapping = {**bank.analyze(ARABIC)["mapping"], "is_synthetic": True, **change}

    assert bank.post("import", ARABIC, mapping).status_code == 422
    assert bank.records() == []


def test_mapping_that_is_not_json_is_refused(bank):
    response = bank.env.client.post(
        f"/api/v1/organizations/{bank.id}/collaterals/import",
        files={"file": ("a.csv", ARABIC.encode())},
        data={"mapping": "{"},
        headers=bank.headers,
    )

    assert response.status_code == 422


def test_references_already_in_the_register_are_reported(bank):
    bank.env.collateral(bank.id, external_ref="P-1")

    result = bank.analyze(ARABIC)

    assert result["preview"]["valid_rows"] == 1
    assert "EXTERNAL_REF_ALREADY_EXISTS" in {
        issue["code"] for issue in result["preview"]["issues"]
    }


def test_viewers_cannot_analyze_files(api_env):
    viewer = Bank(api_env, role="viewer")

    assert viewer.post("import/analyze", ARABIC).status_code == 403


def test_a_file_of_blank_lines_is_refused(bank):
    assert bank.post("import/analyze", "\n" * 200_000).status_code == 422
    assert bank.post("import/analyze", "\n\n").status_code == 422


@pytest.mark.parametrize("data_rows,status", [(10_000, 200), (10_001, 422), (10_100, 422)])
def test_the_row_limit_ignores_titles(bank, data_rows, status):
    book = Workbook(write_only=True)
    sheet = book.create_sheet()
    sheet.append(["Portfolio"])
    sheet.append(["Collateral ID", "Property type"])
    for number in range(data_rows):
        sheet.append([f"C-{number}", "villa"])
    output = io.BytesIO()
    book.save(output)

    response = bank.post("import/analyze", output.getvalue(), name="a.xlsx")

    assert response.status_code == status
    if status == 422:
        assert "10,000" in response.json()["detail"]


GUIDE = [["column_name", "category", "description"], ["asset_id", "Asset", "Unique ID"]]
SAMPLE = [["asset_id", "emirate", "latitude", "longitude"], ["S-1", "Dubai", 25.2, 55.27]]
PORTFOLIO = [
    ["asset_id", "emirate", "city_district", "latitude", "longitude", "collateral_type", "asset_category"],
    ["UAE-1", "Dubai", "Deira", 25.2, 55.27, "Real Estate", "Office Complex"],
    ["UAE-2", "Dubai", "Deira", 25.2, 55.27, "Equipment", "Data Center"],
    ["UAE-3", "Dubai", "Deira", 25.2, 55.27, "Land", "Agricultural Land"],
    ["UAE-4", "Dubai", "Deira", 95, 55.27, "Cash/Deposits", "Warehouse"],
]


def workbook(**sheets):
    book = Workbook()
    book.remove(book.active)
    for name, rows in sheets.items():
        sheet = book.create_sheet(name)
        for row in rows:
            sheet.append(row)
    output = io.BytesIO()
    book.save(output)
    return output.getvalue()


def test_the_sheet_that_holds_the_collateral_is_chosen(bank):
    content = workbook(Guide=GUIDE, Sample=SAMPLE, Main=PORTFOLIO)

    result = bank.analyze(content, name="bank.xlsx")

    assert result["sheets"] == ["Guide", "Sample", "Main"]
    assert result["mapping"]["sheet"] == 2
    assert fields(result) == {
        "asset_id": "external_ref",
        "emirate": "region",
        "city_district": "city",
        "latitude": "latitude",
        "longitude": "longitude",
        "collateral_type": "collateral_kind",
        "asset_category": "property_type",
    }
    assert result["missing"] == ["is_synthetic"]


def test_a_person_can_choose_another_sheet(bank):
    content = workbook(Guide=GUIDE, Sample=SAMPLE, Main=PORTFOLIO)

    response = bank.env.client.post(
        f"/api/v1/organizations/{bank.id}/collaterals/import/analyze",
        files={"file": ("bank.xlsx", content)},
        data={"sheet": "1"},
        headers=bank.headers,
    )

    assert response.json()["mapping"]["sheet"] == 1
    assert len(response.json()["columns"]) == 4


@pytest.mark.parametrize("sheet", ["7", "-1", "x"])
def test_an_unknown_sheet_is_refused(bank, sheet):
    response = bank.env.client.post(
        f"/api/v1/organizations/{bank.id}/collaterals/import/analyze",
        files={"file": ("bank.xlsx", workbook(Main=PORTFOLIO))},
        data={"sheet": sheet},
        headers=bank.headers,
    )

    assert response.status_code == 422


def test_the_reviewed_sheet_is_the_one_imported(bank):
    content = workbook(Guide=GUIDE, Main=PORTFOLIO)
    mapping = {**bank.analyze(content, name="a.xlsx")["mapping"], "is_synthetic": True}

    report = bank.post("import", content, mapping, name="a.xlsx").json()

    assert (report["imported_rows"], report["skipped_rows"]) == (2, 2)
    assert [(r.external_ref, r.property_type) for r in bank.records()] == [
        ("UAE-1", "office"), ("UAE-3", "land"),
    ]


def test_collateral_that_is_not_real_estate_is_left_out_with_one_reason(bank):
    preview = bank.analyze(workbook(Main=PORTFOLIO), name="a.xlsx")["preview"]

    assert preview["valid_rows"] == 2
    assert [(i["row_number"], i["code"]) for i in preview["issues"]] == [
        (3, "NOT_REAL_ESTATE"), (5, "NOT_REAL_ESTATE"),
    ]


def test_a_person_can_import_every_kind_by_leaving_the_column_out(bank):
    content = workbook(Main=PORTFOLIO[:4])
    mapping = bank.analyze(content, name="a.xlsx")["mapping"]
    mapping["columns"] = [c for c in mapping["columns"] if c["field"] != "collateral_kind"]
    mapping["is_synthetic"] = True

    assert bank.post("import", content, mapping, name="a.xlsx").json()["imported_rows"] == 3


def test_a_collateral_type_column_of_property_types_is_the_property_type(bank):
    result = bank.analyze("asset_id,collateral_type\nA-1,Residential\nA-2,Land\n")

    assert fields(result)["collateral_type"] == "property_type"
    assert result["preview"]["valid_rows"] == 2


def test_files_with_one_table_report_no_sheets(bank):
    assert bank.analyze(ARABIC)["sheets"] == []


UNKNOWN = "رقم العقار,نوع العقار,Town or area\nP-1,فيلا,دبي\n"


def ai_uses(bank):
    with Session(bank.env.engine) as db:
        return ai_budget.ai_calls_today(db, bank.id)


def test_matching_columns_counts_in_the_daily_ai_budget(bank, monkeypatch):
    monkeypatch.setattr(ai_budget, "AI_DAILY_BUDGET", 2)
    bank.use(Model({"columns": []}, RuntimeError("no answer")))
    bank.analyze(UNKNOWN)
    assert ai_uses(bank) == 1
    # A call that failed was still a call.
    assert bank.analyze(UNKNOWN)["ai"] == "unavailable"
    assert ai_uses(bank) == 2
    # The file can still be imported by hand once the budget is used.
    unused = bank.use(Model())
    assert bank.analyze(UNKNOWN)["ai"] == "unavailable"
    assert unused.sent == []


def test_a_file_that_needs_no_ai_is_not_counted(bank):
    bank.use(Model())
    bank.analyze("رقم العقار,نوع العقار\nP-1,فيلا\n", {
        "header_row": 1, "is_synthetic": False, "property_types": {},
        "columns": [{"index": 0, "field": "external_ref"},
                    {"index": 1, "field": "property_type"}],
    })
    assert ai_uses(bank) == 0


@pytest.mark.parametrize("path", ["import/preview", "import", "import/analyze"])
def test_a_large_file_does_not_hold_up_other_users(bank, monkeypatch, path):
    """The rows must be checked outside the thread that answers everybody."""

    on_event_loop = []
    real = collateral_import.validate_collateral_csv

    def spy(*args, **kwargs):
        try:
            asyncio.get_running_loop()
            on_event_loop.append(True)
        except RuntimeError:
            on_event_loop.append(False)
        return real(*args, **kwargs)

    monkeypatch.setattr(collateral_import, "validate_collateral_csv", spy)
    monkeypatch.setattr(collateral_column_mapping, "validate_collateral_csv", spy)
    response = bank.post(
        path, "external_ref,property_type,is_synthetic\nP-1,villa,false\n"
    )
    assert response.status_code == 200
    assert on_event_loop == [False]
