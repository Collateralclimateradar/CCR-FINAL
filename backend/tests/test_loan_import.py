"""Adding many loans from one file of the bank."""

import io
import json
import unittest
from datetime import date, datetime
from decimal import Decimal

import pytest
from openpyxl import Workbook
from sqlalchemy import select
from sqlalchemy.orm import Session

from ccr.models import AuditLog, Loan, LoanCollateral
from tests.support import org_url

HEADER = "Loan reference,Original amount,Outstanding balance,Currency,Origination date"


class LoanImportTests(unittest.TestCase):
    @pytest.fixture(autouse=True)
    def environment(self, api_env):
        self.env = api_env
        self.org = api_env.bank()
        self.editor = api_env.headers(self.org, "analyst")

    def send(self, text, path="", *, demo=True, name="loans.csv", headers=None, **form):
        content = text if isinstance(text, bytes) else text.encode()
        return self.env.client.post(
            org_url(self.org, f"/loans/import{path}"),
            files={"file": (name, content)},
            data={"is_synthetic": str(demo).lower(), **form},
            headers=headers or self.editor,
        )

    def saved(self, model=Loan):
        with Session(self.env.engine) as db:
            return db.scalars(
                select(model).where(model.organization_id == self.org)
            ).all()

    def codes(self, *rows, header=HEADER, **form):
        body = self.send("\n".join([header, *rows]), "/preview", **form).json()
        return [(i["row_number"], i["field"], i["code"]) for i in body["issues"]]

    def test_the_preview_counts_the_loans_and_saves_nothing(self):
        response = self.send(
            f"{HEADER}\nL-1,1000.50,900.25,AED,2024-01-31\nL-2,500,100,USD,2024-02-01",
            "/preview",
        )
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(
            (body["total_rows"], body["valid_rows"], body["invalid_rows"]), (2, 2, 0)
        )
        self.assertEqual(body["totals"], [
            {"currency": "AED", "loans": 1, "outstanding_balance": "900.25"},
            {"currency": "USD", "loans": 1, "outstanding_balance": "100.00"},
        ])
        self.assertEqual(self.saved(), [])

    def test_the_loans_are_saved_with_one_audit_event(self):
        response = self.send(
            "رقم القرض,مرجع المقترض,المبلغ الأصلي,الرصيد القائم,العملة,تاريخ المنح,"
            "تاريخ الاستحقاق,الحالة\n"
            "L-1,C-9,\"1,250,000.50\",١٠٠٠,درهم,31/01/2024,31/01/2044,متعثر\n"
            "L-2,,5,0,aed,2024-02-01,,مسدد"
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["valid_rows"], 2)
        first, second = sorted(self.saved(), key=lambda loan: loan.external_ref)
        self.assertEqual(first.original_amount, Decimal("1250000.50"))
        self.assertEqual(first.outstanding_balance, Decimal("1000"))
        self.assertEqual((first.currency, first.status), ("AED", "defaulted"))
        self.assertEqual(first.borrower_reference, "C-9")
        self.assertEqual(
            (first.origination_date, first.maturity_date),
            (date(2024, 1, 31), date(2044, 1, 31)),
        )
        self.assertTrue(first.is_synthetic)
        self.assertEqual((second.status, second.maturity_date), ("paid_off", None))
        [event] = self.saved(AuditLog)
        self.assertEqual(event.action, "loan.imported")
        self.assertEqual(event.after_data["imported_rows"], 2)

    def test_an_excel_file_with_dates_and_numbers_is_read(self):
        book = Workbook()
        book.active.append(["Loans of the bank"])
        book.active.append(HEADER.split(","))
        book.active.append(["L-1", 1000.1, 900, "AED", datetime(2024, 3, 4)])
        file = io.BytesIO()
        book.save(file)
        response = self.send(file.getvalue(), name="loans.xlsx")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["issues"], [])
        [loan] = self.saved()
        self.assertEqual(loan.original_amount, Decimal("1000.10"))
        self.assertEqual(loan.origination_date, date(2024, 3, 4))

    def test_every_unclear_row_says_why(self):
        header = f"{HEADER},Maturity date,Status"
        self.assertEqual(
            self.codes(
                ",100,50,AED,2024-01-01,,",
                "L-2,abc,50,AED,2024-01-01,,",
                "L-3,100,-5,AED,2024-01-01,,",
                "L-4,100,150,AED,2024-01-01,,",
                "L-5,100,50,dirhams??,2024-01-01,,",
                "L-6,100,50,AED,31/02/2024,,",
                "L-7,100,50,AED,2024-01-01,2023-01-01,",
                "L-8,100,50,AED,2024-01-01,soon,",
                "L-9,100,50,AED,2024-01-01,,sleeping",
                "L-10,100,50,AED,2024-01-01,,paid off",
                "L-11,0,0,AED,2024-01-01,,",
                "L-12,100,50,AED,2024-01-01,,active",
                "L-12,100,50,AED,2024-01-01,,active",
                header=header,
            ),
            [
                (2, "external_ref", "INVALID_FIELD"),
                (3, "original_amount", "INVALID_FIELD"),
                (4, "outstanding_balance", "INVALID_FIELD"),
                (5, "outstanding_balance", "BALANCE_ABOVE_ORIGINAL"),
                (6, "currency", "INVALID_FIELD"),
                (7, "origination_date", "INVALID_FIELD"),
                (8, "maturity_date", "MATURITY_BEFORE_ORIGINATION"),
                (9, "maturity_date", "INVALID_FIELD"),
                (10, "status", "STATUS_NOT_KNOWN"),
                (11, "outstanding_balance", "PAID_OFF_WITH_BALANCE"),
                (12, "original_amount", "INVALID_FIELD"),
                (13, "external_ref", "DUPLICATE_LOAN"),
                (14, "external_ref", "DUPLICATE_LOAN"),
            ],
        )

    def test_rows_with_errors_are_left_out_and_the_others_are_saved(self):
        body = self.send(
            f"{HEADER}\nL-1,100,50,AED,2024-01-01\nL-2,100,500,AED,2024-01-01"
        ).json()
        self.assertEqual((body["valid_rows"], body["invalid_rows"]), (1, 1))
        self.assertEqual([loan.external_ref for loan in self.saved()], ["L-1"])

    def test_a_loan_that_is_already_recorded_is_never_changed(self):
        self.env.loan(self.org, external_ref="L-1", outstanding_balance=Decimal("7.00"))
        row = "L-1,100,50,AED,2024-01-01"
        self.assertEqual(self.codes(row), [(2, "external_ref", "LOAN_ALREADY_EXISTS")])
        self.assertEqual(self.send(f"{HEADER}\n{row}").json()["valid_rows"], 0)
        self.assertEqual([str(x.outstanding_balance) for x in self.saved()], ["7.00"])

    def test_the_same_reference_in_another_bank_does_not_matter(self):
        other = self.env.bank()
        self.env.loan(other, external_ref="L-1")
        theirs = self.env.collateral(other, external_ref="COL-9")
        self.assertIsNotNone(theirs)
        self.assertEqual(self.codes("L-1,100,50,AED,2024-01-01"), [])
        self.assertEqual(
            self.codes("L-1,100,50,AED,2024-01-01,COL-9", header=f"{HEADER},Collateral reference"),
            [(2, "collateral_ref", "COLLATERAL_NOT_FOUND")],
        )

    # ---------- Dates ----------

    def test_a_date_that_can_be_read_in_two_ways_is_marked(self):
        self.assertEqual(
            self.codes("L-1,100,50,AED,03/04/2024"),
            [(2, "origination_date", "DATE_UNCLEAR")],
        )

    def test_a_file_that_writes_the_month_first_is_refused(self):
        # 03/04 would be saved as 3 April, and the file means 4 March.
        response = self.send(
            f"{HEADER}\nL-1,100,50,AED,03/04/2024\nL-2,100,50,AED,12/25/2024"
        )
        self.assertEqual(response.status_code, 422)
        self.assertIn("month first", response.json()["detail"])
        self.assertEqual(self.saved(), [])

    # ---------- Properties ----------

    def link(self, row, **values):
        self.property = self.env.collateral(
            self.org, **{"external_ref": "COL-1", **values}
        )
        return f"{HEADER},Collateral reference,Status\n{row}"

    def test_a_loan_is_linked_to_its_property_with_its_whole_balance(self):
        body = self.send(self.link("L-1,100,50.25,AED,2024-01-01,COL-1,")).json()
        self.assertEqual((body["issues"], body["linked_rows"]), ([], 1))
        [loan], [link] = self.saved(), self.saved(LoanCollateral)
        self.assertEqual((link.loan_id, link.collateral_id), (loan.id, self.property))
        self.assertEqual(link.allocated_exposure_amount, Decimal("50.25"))
        report = self.env.client.get(
            org_url(self.org, "/loan-collateral-integrity"), headers=self.editor
        ).json()
        self.assertEqual((report["allocation_count"], report["error_count"]), (1, 0))

    def test_an_ended_loan_is_saved_without_a_link(self):
        body = self.send(self.link("L-1,100,0,AED,2024-01-01,COL-1,paid off")).json()
        self.assertEqual([i["code"] for i in body["issues"]], ["LOAN_NOT_LINKED"])
        self.assertEqual((body["valid_rows"], body["linked_rows"]), (1, 0))
        self.assertEqual(self.saved(LoanCollateral), [])

    def test_a_loan_of_an_unknown_or_archived_property_is_left_out(self):
        text = self.link("L-1,100,50,AED,2024-01-01,COL-1,", is_archived=True)
        body = self.send(text).json()
        self.assertEqual([i["code"] for i in body["issues"]], ["COLLATERAL_NOT_FOUND"])
        self.assertEqual(self.saved(), [])

    def test_real_loans_are_not_linked_to_demo_properties(self):
        body = self.send(
            self.link("L-1,100,50,AED,2024-01-01,COL-1,"), demo=False
        ).json()
        self.assertEqual([i["code"] for i in body["issues"]], ["COLLATERAL_DEMO_DIFFERS"])
        self.assertEqual(self.saved(), [])

    # ---------- Columns ----------

    def test_a_column_with_an_unknown_name_is_chosen_by_a_person(self):
        text = "Ref X,Original amount,Outstanding balance,Currency,Origination date\n" \
            "L-1,100,50,AED,2024-01-01"
        body = self.send(text, "/preview").json()
        self.assertEqual(body["missing"], ["external_ref"])
        self.assertIsNone(body["valid_rows"])
        self.assertEqual(body["header"][0], "Ref X")
        self.assertEqual(self.send(text).status_code, 422)
        columns = json.dumps({**body["columns"], "external_ref": 0})
        response = self.send(text, columns=columns)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.saved()[0].external_ref, "L-1")

    def test_a_wrong_choice_of_columns_is_refused(self):
        text = f"{HEADER}\nL-1,100,50,AED,2024-01-01"
        for columns in (
            "no", "[]", '{"external_ref": 99}', '{"external_ref": -1}',
            '{"id": 0}', '{"external_ref": 0, "currency": 0}',
        ):
            with self.subTest(columns):
                response = self.send(text, columns=columns)
                self.assertEqual(response.status_code, 422)
        self.assertEqual(self.saved(), [])

    def test_an_empty_or_damaged_file_is_refused(self):
        for name, content in (
            ("a.csv", HEADER), ("a.xlsx", b"PK broken"), ("a.pdf", b"x"), ("a.csv", b""),
        ):
            with self.subTest(name):
                self.assertEqual(self.send(content, "/preview", name=name).status_code, 422)

    # ---------- People ----------

    def test_only_editors_of_the_bank_can_use_it(self):
        text = f"{HEADER}\nL-1,100,50,AED,2024-01-01"
        viewer = self.env.headers(self.org, "viewer")
        stranger = self.env.headers(self.env.bank(), "admin")
        for path in ("", "/preview"):
            self.assertEqual(self.send(text, path, headers=viewer).status_code, 403)
            self.assertEqual(self.send(text, path, headers=stranger).status_code, 404)
        self.assertEqual(self.saved(), [])

    def test_a_platform_administrator_saves_demo_loans_only(self):
        platform = self.env.headers(self.org, "platform_admin")
        text = f"{HEADER}\nL-1,100,50,AED,2024-01-01"
        self.assertEqual(
            self.send(text, demo=False, headers=platform).status_code, 403
        )
        self.assertEqual(self.send(text, headers=platform).status_code, 200)
