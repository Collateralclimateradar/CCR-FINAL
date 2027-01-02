"""Work out what an uploaded bank file contains, without saving anything."""

import asyncio
import logging
from dataclasses import dataclass

from fastapi.concurrency import run_in_threadpool

from ccr.ai.providers.base import AIProvider, AIResponse
from ccr.ai.services.import_columns import (
    FIELD_MEANINGS,
    AIUsage,
    is_label,
    suggest_columns,
    suggest_property_types,
)
from ccr.schemas.collateral_import import (
    AIStatus,
    ColumnChoice,
    ImportColumn,
    ImportMapping,
)
from ccr.services.collateral_column_mapping import (
    PROPERTY_TYPES,
    VALUE_FIELDS,
    ImportTable,
    check_mapping,
    find_header_row,
    match_known_columns,
    missing_fields,
    repeated_value_columns,
    unknown_property_types,
    validate_mapped_table,
    values_contradict,
)
from ccr.services.collateral_import import CSVValidationResult

logger = logging.getLogger(__name__)

AI_TIME_LIMIT_SECONDS = 45
MAX_PROPERTY_TYPES_SENT = 30


@dataclass
class ImportAnalysis:
    mapping: ImportMapping
    columns: list[ImportColumn]
    missing: list[str]
    validation: CSVValidationResult | None
    ai: AIStatus
    ai_calls: list[AIResponse]


class _Assistant:
    """AI calls that may fail without stopping the import."""

    def __init__(self, provider: AIProvider | None):
        self.provider = provider
        self.usage = AIUsage()
        self.status: AIStatus = "not_needed"

    async def ask(self, question, *args):
        if self.provider is None or self.status == "unavailable":
            self.status = "unavailable"
            return {}
        try:
            async with asyncio.timeout(AI_TIME_LIMIT_SECONDS):
                answer = await question(self.provider, self.usage, *args)
        except Exception as exc:
            # The message may repeat what was sent, so only its type is logged.
            logger.warning("AI column matching failed: %s", type(exc).__name__)
            self.status = "unavailable"
            return {}
        self.status = "used"
        return answer


async def analyze_import(
    table: ImportTable,
    provider: AIProvider | None,
    mapping: ImportMapping | None = None,
) -> ImportAnalysis:
    """Match the columns, or check the mapping a person already reviewed."""

    assistant = _Assistant(provider)
    by_person = mapping is not None
    if mapping is None:
        mapping, matched_by, review = await _match(table, assistant)
    else:
        check_mapping(table, mapping)
        matched_by = {column.index: "person" for column in mapping.columns}
        review = set()

    header = table.header(mapping.header_row)
    fields = {column.index: column.field for column in mapping.columns}

    if mapping.property_types is None:
        mapping = mapping.model_copy(update={
            "property_types": await _property_types(
                table, mapping.header_row, fields, matched_by, assistant
            )
        })

    missing = missing_fields(mapping)
    validation = None
    if not set(missing) - {"is_synthetic"}:
        # Checking thousands of rows takes seconds.
        validation = await run_in_threadpool(
            validate_mapped_table, table, mapping, provisional=True
        )
        if not by_person and _mostly_exchanged(validation):
            review |= {
                index for index, field in fields.items()
                if field in ("latitude", "longitude", "coordinates")
            }

    return ImportAnalysis(
        mapping=mapping,
        columns=[
            ImportColumn(
                index=index,
                name=name[:200],
                field=fields.get(index),
                matched_by=matched_by.get(index),
                needs_review=index in review,
            )
            for index, name in enumerate(header)
        ],
        missing=missing,
        validation=validation,
        ai=assistant.status,
        ai_calls=assistant.usage.calls,
    )


async def _match(table: ImportTable, assistant: _Assistant):
    header_row, has_known_names = find_header_row(table)
    header = table.header(header_row)
    fields = match_known_columns(table, header_row)
    matched_by = {index: "name" for index in fields}
    review = repeated_value_columns(header, fields)

    taken = set(fields.values())
    if "coordinates" in taken:
        taken |= {"latitude", "longitude"}
    elif taken & {"latitude", "longitude"}:
        taken.add("coordinates")
    free = [name for name in FIELD_MEANINGS if name not in taken]
    unmatched = {
        index: name for index, name in enumerate(header)
        if index not in fields and is_label(name)
    }
    # Without one known name, the row may be customer data. Never send it.
    if has_known_names and free and unmatched:
        answers = await assistant.ask(suggest_columns, unmatched, free)
        chosen = {answer.field for answer in answers.values()}
        for index, answer in answers.items():
            # A combined column is redundant next to separate ones.
            if answer.field == "coordinates" and chosen & {"latitude", "longitude"}:
                continue
            fields[index] = answer.field
            matched_by[index] = "ai"
            if not answer.confident or answer.field in VALUE_FIELDS:
                review.add(index)

    review |= {
        index for index, field in fields.items()
        if values_contradict(field, table.values(header_row, index))
    }
    mapping = ImportMapping(
        sheet=table.sheet,
        header_row=header_row,
        columns=[
            ColumnChoice(index=index, field=field)
            for index, field in sorted(fields.items())
        ],
    )
    return mapping, matched_by, review


async def _property_types(
    table, header_row, fields, matched_by, assistant
) -> dict[str, str]:
    index = next((i for i, f in fields.items() if f == "property_type"), None)
    # The AI may have picked the wrong column. Its cells are only sent when a
    # known name or a person identified it.
    if index is None or matched_by[index] == "ai":
        return {}
    names = unknown_property_types(table.values(header_row, index))
    if not names or len(names) > MAX_PROPERTY_TYPES_SENT:
        return {}
    names = [name for name in names if is_label(name)]
    if not names:
        return {}
    return await assistant.ask(suggest_property_types, names, PROPERTY_TYPES)


def _mostly_exchanged(validation: CSVValidationResult) -> bool:
    located = sum(r["latitude"] is not None for r in validation.valid_records)
    exchanged = sum(
        issue.code == "COORDINATES_POSSIBLY_SWAPPED"
        for issue in validation.preview.issues
    )
    return exchanged * 2 > located
