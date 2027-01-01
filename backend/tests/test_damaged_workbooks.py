"""Damaged Excel files are refused with a clear message, never with a crash."""

import io

import pytest
from openpyxl import Workbook

from ccr.services.spreadsheet_reader import (
    SpreadsheetError,
    convert_xlsx_to_csv,
    read_sheet_starts,
)


def workbook() -> bytes:
    book = Workbook()
    book.active.append(["external_ref", "city"])
    output = io.BytesIO()
    book.save(output)
    return output.getvalue()


def change_directory(content: bytes, offset: int, value: bytes) -> bytes:
    """Change the first entry of the list of files at the end of the archive."""

    start = content.index(b"PK\x01\x02") + offset
    return content[:start] + value + content[start + len(value):]


@pytest.mark.parametrize("damage", [
    # A version of the archive format that does not exist.
    lambda content: change_directory(content, 6, b"\xcf\x00"),
    # A name that says it is UTF-8 and is not.
    lambda content: change_directory(
        change_directory(content, 8, b"\x00\x08"), 46, b"\xff\xfe"
    ),
    # Half of the file.
    lambda content: content[: len(content) // 2],
], ids=["version", "name", "half"])
def test_a_damaged_workbook_is_refused(damage):
    content = damage(workbook())
    with pytest.raises(SpreadsheetError):
        convert_xlsx_to_csv(content, max_rows=10)
    with pytest.raises(SpreadsheetError):
        read_sheet_starts(content, rows=5, max_columns=5)


def test_the_undamaged_workbook_is_read():
    assert convert_xlsx_to_csv(workbook(), max_rows=10) == b"external_ref,city\r\n"
