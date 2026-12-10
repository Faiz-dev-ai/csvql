"""Bounded, advisory schema sampling with the engine's numeric rules."""
from dataclasses import asdict, dataclass
import csv
import json
from pathlib import Path

from csvql.errors import CsvqlError
from csvql.lexer import NUMBER


@dataclass(frozen=True)
class Column:
    name: str
    inferred_type: str
    samples: tuple[str, ...]
    empty_count: int
    missing_count: int


@dataclass(frozen=True)
class Schema:
    dataset_id: str
    columns: tuple[Column, ...]
    sampled_rows: int
    sample_limit: int

    @property
    def names(self) -> list[str]:
        return [column.name for column in self.columns]

    def compact(self) -> str:
        """JSON is data, never executable prompt instructions."""
        return json.dumps(asdict(self), ensure_ascii=True, separators=(",", ":"))


def extract_schema(path: Path, dataset_id: str, *, sample_limit: int = 100,
                   max_bytes: int = 10 * 1024 * 1024, validate_all: bool = False) -> Schema:
    """Sample at most sample_limit rows, optionally validating the rest. Types never coerce source values.

    Missing trailing cells are legal, as in the engine. Excess cells, duplicate
    or blank headers, invalid UTF-8 and malformed sampled records are rejected.
    Rows beyond the sample are checked only when validate_all is enabled.
    """
    if not isinstance(sample_limit, int) or isinstance(sample_limit, bool) or not 1 <= sample_limit <= 1000:
        raise ValueError("sample_limit must be between 1 and 1000")
    try:
        if Path(path).stat().st_size > max_bytes:
            raise CsvqlError(f"Dataset exceeds {max_bytes} bytes")
        with open(path, encoding="utf-8-sig", newline="") as stream:
            reader = csv.reader(stream, strict=True)
            headers = next(reader, None)
            if not headers:
                raise CsvqlError("CSV file has no header")
            if len(headers) > 100 or any(not h.strip() or len(h) > 256 or '\x00' in h for h in headers):
                raise CsvqlError("CSV requires 1–100 nonblank headers of at most 256 characters without NUL")
            if len(set(headers)) != len(headers):
                raise CsvqlError("CSV header contains duplicate column names")
            values = [set() for _ in headers]
            samples = [[] for _ in headers]
            empty = [0] * len(headers)
            missing = [0] * len(headers)
            count = 0
            while validate_all or count < sample_limit:
                row = next(reader, None)
                if row is None:
                    break
                if not row:  # DictReader also ignores blank records.
                    continue
                if len(row) > len(headers):
                    raise CsvqlError(f"CSV row at line {reader.line_num} has more fields than the header")
                if any('\x00' in value for value in row):
                    raise CsvqlError("CSV values must not contain NUL")
                if count == sample_limit:
                    continue
                count += 1
                for i in range(len(headers)):
                    if i >= len(row):
                        missing[i] += 1
                        continue
                    value = row[i]
                    if not value.strip():
                        empty[i] += 1
                    else:
                        values[i].add("numeric" if NUMBER.fullmatch(value.strip()) else "text")
                    preview = value[:120]
                    if preview not in samples[i] and len(samples[i]) < 3:
                        samples[i].append(preview)
            columns = tuple(Column(name, "mixed" if len(values[i]) > 1 else
                                   next(iter(values[i]), "unknown"), tuple(samples[i]),
                                   empty[i], missing[i]) for i, name in enumerate(headers))
            return Schema(dataset_id, columns, count, sample_limit)
    except (OSError, UnicodeError, csv.Error) as exc:
        raise CsvqlError(f"Cannot inspect CSV: {exc}") from exc
