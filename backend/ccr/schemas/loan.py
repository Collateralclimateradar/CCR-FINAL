"""Pydantic schemas for the loan register."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    RootModel,
    StringConstraints,
    field_validator,
    model_validator,
)

from ccr.schemas.collateral_import import ImportIssue
from ccr.schemas.text import CLEANED


LoanStatus = Literal["active", "closed", "defaulted", "paid_off"]

Ref = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
    CLEANED,
]

PositiveAmount = Annotated[
    Decimal,
    Field(gt=0, max_digits=18, decimal_places=2, allow_inf_nan=False),
]

Balance = Annotated[
    Decimal,
    Field(ge=0, max_digits=18, decimal_places=2, allow_inf_nan=False),
]


class LoanCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    external_ref: Ref
    borrower_reference: Ref | None = None
    original_amount: PositiveAmount
    outstanding_balance: Balance
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    origination_date: date
    maturity_date: date | None = None
    status: LoanStatus = "active"

    # Required on purpose: the sender must say if the record is synthetic.
    is_synthetic: bool

    @model_validator(mode="after")
    def consistent_terms(self):
        if self.outstanding_balance > self.original_amount:
            raise ValueError(
                "outstanding_balance cannot exceed original_amount"
            )
        if (
            self.maturity_date is not None
            and self.maturity_date < self.origination_date
        ):
            raise ValueError("maturity_date cannot precede origination_date")
        if self.status == "paid_off" and self.outstanding_balance != 0:
            raise ValueError("a paid_off loan must have a zero balance")
        return self


class LoanUpdate(BaseModel):
    """Partial update. Currency and synthetic status never change."""

    model_config = ConfigDict(extra="forbid")

    external_ref: Ref | None = None
    borrower_reference: Ref | None = None
    original_amount: PositiveAmount | None = None
    outstanding_balance: Balance | None = None
    maturity_date: date | None = None
    status: LoanStatus | None = None

    # Optional version check: the updated_at value the caller last read.
    expected_updated_at: datetime | None = None

    @field_validator(
        "external_ref",
        "original_amount",
        "outstanding_balance",
        "status",
        mode="before",
    )
    @classmethod
    def reject_null_for_required_fields(cls, value):
        if value is None:
            raise ValueError("This field cannot be null")
        return value


class LoanRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    external_ref: str
    borrower_reference: str | None
    original_amount: Decimal
    outstanding_balance: Decimal
    currency: str
    origination_date: date
    maturity_date: date | None
    status: str
    is_synthetic: bool
    created_at: datetime
    updated_at: datetime

    allocated_amount: Decimal
    unallocated_amount: Decimal
    allocation_count: int


class LoanCollateralIntegrityIssue(BaseModel):
    code: str
    severity: Literal["error", "warning"]
    message: str
    loan_id: uuid.UUID
    loan_reference: str
    collateral_id: uuid.UUID | None = None
    collateral_reference: str | None = None


class LoanCollateralIntegrityReport(BaseModel):
    organization_id: uuid.UUID
    loan_count: int
    allocation_count: int
    error_count: int
    warning_count: int
    issues: list[LoanCollateralIntegrityIssue]


class LoanTotal(BaseModel):
    currency: str
    loans: int
    outstanding_balance: str


class LoanImportReport(BaseModel):
    """What a loan file holds. The numbers are None until every column is known."""

    header: list[str]
    columns: dict[str, int]
    missing: list[str]
    total_rows: int
    valid_rows: int | None = None
    invalid_rows: int | None = None
    linked_rows: int | None = None
    totals: list[LoanTotal] = []
    issues: list[ImportIssue] = []


LoanColumn = Literal[
    "external_ref",
    "borrower_reference",
    "original_amount",
    "outstanding_balance",
    "currency",
    "origination_date",
    "maturity_date",
    "status",
    "collateral_ref",
]


class LoanColumnChoice(RootModel[dict[LoanColumn, Annotated[int, Field(ge=0)]]]):
    """Which column of the file holds each detail of a loan."""

    @model_validator(mode="after")
    def one_detail_per_column(self):
        if len(set(self.root.values())) != len(self.root):
            raise ValueError("A column can hold one detail only.")
        return self
