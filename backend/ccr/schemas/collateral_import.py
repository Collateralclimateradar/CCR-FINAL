"""Response schemas for collateral CSV import operations."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ccr.schemas.collateral import PropertyType

MappedField = Literal[
    "external_ref",
    "owner_reference",
    "property_type",
    "description",
    "country_code",
    "region",
    "city",
    "latitude",
    "longitude",
    "coordinates",
    "is_synthetic",
    # Decides which rows are real estate. It is not stored.
    "collateral_kind",
    # Saved as the first valuation of the property.
    "value_amount",
    "value_date",
    "value_currency",
    "storm_surge_zone",
    "rainfall_flood_zone",
]

AIStatus = Literal["used", "not_needed", "unavailable"]


class ImportIssue(BaseModel):
    """A validation issue associated with one CSV row."""

    model_config = ConfigDict(extra="forbid")

    row_number: int = Field(ge=1)
    field: str | None = None
    code: str = Field(min_length=1, max_length=50)
    message: str = Field(min_length=1, max_length=500)
    severity: Literal["error", "warning"] = "error"


class CollateralImportRowPreview(BaseModel):
    """Safe preview of one parsed CSV row."""

    model_config = ConfigDict(extra="forbid")

    row_number: int = Field(ge=1)
    external_ref: str | None = None
    is_valid: bool
    issues: list[ImportIssue] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_row_status(self):
        has_errors = any(
            issue.severity == "error"
            for issue in self.issues
        )

        if self.is_valid == has_errors:
            raise ValueError(
                "is_valid must be false when errors exist "
                "and true when no errors exist."
            )

        return self


class CollateralImportPreview(BaseModel):
    """Summary returned after validating an uploaded CSV."""

    model_config = ConfigDict(extra="forbid")

    total_rows: int = Field(ge=0)
    valid_rows: int = Field(ge=0)
    invalid_rows: int = Field(ge=0)
    rows: list[CollateralImportRowPreview]
    issues: list[ImportIssue] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_counts(self):
        if self.valid_rows + self.invalid_rows != self.total_rows:
            raise ValueError(
                "valid_rows + invalid_rows must equal total_rows."
            )

        if len(self.rows) > self.total_rows:
            raise ValueError(
                "Preview rows cannot exceed total_rows."
            )

        return self


class CollateralImportReport(BaseModel):
    """Final result of a collateral import operation."""

    model_config = ConfigDict(extra="forbid")

    total_rows: int = Field(ge=0)
    imported_rows: int = Field(ge=0)
    skipped_rows: int = Field(ge=0)
    failed_rows: int = Field(ge=0)
    issues: list[ImportIssue] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_counts(self):
        if (
            self.imported_rows
            + self.skipped_rows
            + self.failed_rows
            != self.total_rows
        ):
            raise ValueError(
                "Imported, skipped, and failed rows "
                "must equal total_rows."
            )

        return self


class ColumnChoice(BaseModel):
    """The field that one column of the uploaded file holds."""

    model_config = ConfigDict(extra="forbid")

    index: int = Field(ge=0, lt=200)
    field: MappedField


class ImportMapping(BaseModel):
    """How to read a bank file. A person reviews it before the import."""

    model_config = ConfigDict(extra="forbid")

    # The position of the Excel worksheet.
    sheet: int = Field(default=0, ge=0, lt=50)
    header_row: int = Field(ge=1, le=20)
    columns: list[ColumnChoice] = Field(max_length=20)
    # Applies to the whole file when it has no such column. Never guessed.
    is_synthetic: bool | None = None
    # The file's own type names and CCR's types. None: not worked out yet.
    property_types: dict[str, PropertyType] | None = Field(
        default=None, max_length=100
    )

    @model_validator(mode="after")
    def each_column_and_field_once(self):
        fields = [column.field for column in self.columns]
        indexes = [column.index for column in self.columns]
        if len(set(fields)) != len(fields) or len(set(indexes)) != len(indexes):
            raise ValueError("Each column and each field can be used once.")
        if "coordinates" in fields and {"latitude", "longitude"} & set(fields):
            raise ValueError(
                "Use one coordinates column, or latitude and longitude."
            )
        return self


class ImportColumn(BaseModel):
    """One column of the file, and what CCR understood it to be."""

    index: int
    name: str
    field: MappedField | None
    matched_by: Literal["name", "ai", "person"] | None
    needs_review: bool


class CollateralImportAnalysis(BaseModel):
    """What an uploaded file contains. Nothing is saved."""

    mapping: ImportMapping
    # Empty unless the file has several worksheets.
    sheets: list[str]
    columns: list[ImportColumn]
    missing: list[str]
    preview: CollateralImportPreview | None
    ai: AIStatus
