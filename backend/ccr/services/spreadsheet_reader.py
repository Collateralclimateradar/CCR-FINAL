"""Safe conversion of an uploaded Excel worksheet to CSV bytes."""

import csv
import io
import zipfile

from openpyxl import load_workbook

# An .xlsx file is a ZIP archive, so its real size is only known once expanded.
MAX_EXPANDED_BYTES = 100 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 1_000
MAX_COLUMNS = 50
MAX_SHEETS = 50


class SpreadsheetError(ValueError):
    """Raised when an Excel file cannot be read safely."""


class RowLimitError(SpreadsheetError):
    """Raised when the worksheet has too many rows."""


def _cell_text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _check_archive(content: bytes) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            entries = archive.infolist()
    except Exception as exc:
        # Damage shows in many ways, for example as an unknown format version.
        raise SpreadsheetError(
            "The file is not a valid Excel (.xlsx) workbook."
        ) from exc

    if (
        len(entries) > MAX_ARCHIVE_ENTRIES
        or sum(entry.file_size for entry in entries) > MAX_EXPANDED_BYTES
    ):
        raise SpreadsheetError("The Excel workbook is too large to process.")


def read_sheet_starts(
    content: bytes, *, rows: int, max_columns: int
) -> list[tuple[str, list[list[str]]]]:
    """Return the name and the first rows of every worksheet."""

    _check_archive(content)
    workbook = None
    try:
        workbook = load_workbook(
            io.BytesIO(content), read_only=True, data_only=True
        )
        starts = []
        for sheet in workbook.worksheets[:MAX_SHEETS]:
            sheet.reset_dimensions()
            starts.append((
                sheet.title,
                [
                    [_cell_text(value) for value in row]
                    for row in sheet.iter_rows(
                        values_only=True, max_row=rows, max_col=max_columns
                    )
                ],
            ))
        return starts
    except Exception as exc:
        # openpyxl raises many unrelated types for malformed workbooks.
        raise SpreadsheetError(
            "The Excel workbook is damaged or unsupported."
        ) from exc
    finally:
        if workbook is not None:
            workbook.close()


def convert_xlsx_to_csv(
    content: bytes,
    *,
    max_rows: int,
    max_columns: int = MAX_COLUMNS,
    sheet_index: int = 0,
) -> bytes:
    """Return one worksheet as UTF-8 CSV, keeping row positions."""

    _check_archive(content)
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    workbook = None

    try:
        workbook = load_workbook(
            io.BytesIO(content), read_only=True, data_only=True
        )
        sheet = workbook.worksheets[sheet_index]
        # The stored dimensions are optional and may be wrong.
        sheet.reset_dimensions()

        data_rows = 0
        header_width = 0
        for position, row in enumerate(
            sheet.iter_rows(values_only=True, max_col=max_columns)
        ):
            values = [_cell_text(value) for value in row]
            while values and not values[-1].strip():
                values.pop()

            if position == 0:
                header_width = len(values)
            elif values:
                data_rows += 1

            # Blank rows also count towards a hard stop on formatted sheets.
            if data_rows > max_rows or position > max_rows * 10:
                raise RowLimitError(
                    f"The Excel file exceeds the {max_rows:,} row limit."
                )

            # A blank row keeps its separators so that later row numbers
            # still match what the user sees in Excel.
            values += [""] * (max(header_width, 2) - len(values))
            writer.writerow(values)
    except SpreadsheetError:
        raise
    except Exception as exc:
        # openpyxl raises many unrelated types for malformed workbooks.
        raise SpreadsheetError(
            "The Excel workbook is damaged or unsupported."
        ) from exc
    finally:
        if workbook is not None:
            workbook.close()

    return output.getvalue().encode("utf-8")
