"""Syntax and semantic boundary shared by manual and generated SQL."""
from dataclasses import dataclass

from csvql.analytics import label, validate_query
from csvql.ast import referenced_columns
from csvql.errors import CsvqlError
from csvql.lexer import tokenize
from csvql.nl.schema import Schema
from csvql.parser import parse


class ValidationError(CsvqlError):
    def __init__(self, message: str, *, repairable: bool = True):
        super().__init__(message)
        self.repairable = repairable


@dataclass(frozen=True)
class ValidatedQuery:
    query: dict
    columns: list[str]
    max_rows: int


def validate_sql(sql: str, schema: Schema, *, max_rows: int = 500) -> ValidatedQuery:
    """Parse one complete SELECT; authorize FROM before any execution.

    Sampled types cannot prove aggregation safety after WHERE. The engine checks
    actual participating cells, preserving valid filtered mixed-type queries.
    The execution query gets a cap plus one row to detect actual truncation.
    """
    if not isinstance(max_rows, int) or isinstance(max_rows, bool) or max_rows < 1:
        raise ValueError("max_rows must be a positive integer")
    if not isinstance(sql, str) or not sql.strip() or len(sql) > 16000:
        raise ValidationError("SQL must contain 1–16000 characters", repairable=False)
    try:
        query = parse(tokenize(sql))
        if query['from'] != schema.dataset_id:
            raise ValidationError("FROM must exactly match the selected dataset identifier", repairable=False)
        columns, _ = validate_query(query, schema.names)
        columns.extend(referenced_columns(query['where']))
        for column in columns:
            if column not in schema.names:
                raise ValidationError(f"Unknown column {column!r}")
        query['limit'] = min(query.get('limit', max_rows + 1), max_rows + 1)
        output = schema.names if query['select_all'] else [label(item) for item in query['select']]
        return ValidatedQuery(query, output, max_rows)
    except ValidationError:
        raise
    except CsvqlError as exc:
        raise ValidationError(str(exc)) from exc
