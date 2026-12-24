"""One side of a comparison as columns, and what kind of values a column holds."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

# Missing values in a CSV (the defaults of pandas.read_csv); in JSON only `null`, NaN and absent keys are.
CSV_NULLS = frozenset({
    "", "#N/A", "#N/A N/A", "#NA", "-1.#IND", "-1.#QNAN", "-NaN", "-nan", "1.#IND", "1.#QNAN", "<NA>", "N/A", "NA",
    "NULL", "NaN", "None", "n/a", "nan", "null",
})
MAX_COLUMNS = 200
MAX_COLUMN_NAME_CHARS = 200
MAX_CELL_CHARS = 8_000
MAX_FLATTEN_DEPTH = 3
MAX_ABS_NUMBER = 1e150  # larger ones would overflow the squares of a standard deviation
NUMBER_SHARE = 0.95  # a column is numeric when at least this share of its values is

_NUMBER = re.compile(r"[+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")


@dataclass
class Table:
    """`columns[name]` has one value per sampled row (None where missing). `total_rows` counts the whole source."""

    columns: dict[str, list[Any]]
    rows: int
    total_rows: int
    warnings: list[str] = field(default_factory=list)
    typed: bool = True  # False for CSV, where every value is text and "12.5" has to be read as a number

    @classmethod
    def from_rows(
        cls, rows: list[Mapping[str, Any]], total_rows: int, warnings: Iterable[str] = (), *, typed: bool = True
    ) -> Table:
        """Columns in order of first appearance."""
        names: dict[str, None] = {}
        for row in rows:
            for name in row:
                names.setdefault(name)
        return cls({n: [row.get(n) for row in rows] for n in names}, len(rows), total_rows, list(warnings), typed)


def flatten(value: Mapping[str, Any], prefix: str = "", depth: int = 0) -> dict[str, Any]:
    """`{"a": {"b": 1}}` as `{"a.b": 1}`; a list (or what is nested deeper) becomes its JSON text."""
    out: dict[str, Any] = {}
    for key, item in value.items():
        name = f"{prefix}{key}"
        if isinstance(item, Mapping) and depth < MAX_FLATTEN_DEPTH:
            out.update(flatten(item, f"{name}.", depth + 1))
        elif isinstance(item, (Mapping, list)):
            out[name] = json.dumps(item, ensure_ascii=False, sort_keys=True, default=str)[:MAX_CELL_CHARS]
        else:
            out[name] = clean(item)
    return out


def clean(value: Any) -> Any:
    """A JSON value as a cell: NaN and infinity are missing, long texts are cut."""
    if isinstance(value, str):
        return value[:MAX_CELL_CHARS]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def csv_cell(raw: str) -> str | None:
    text = raw.strip()
    return None if text in CSV_NULLS else text[:MAX_CELL_CHARS]


def as_number(value: Any, typed: bool) -> float | None:
    """The value as a finite float, or None. A boolean is not a number, and neither is the text "12.5" in a `typed`
    source."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, str):
        if typed or not _NUMBER.fullmatch(value.strip()):
            return None
        value = value.strip()
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if abs(number) <= MAX_ABS_NUMBER else None  # NaN compares false


def is_boolean(value: Any, typed: bool) -> bool:
    return isinstance(value, bool) or (not typed and isinstance(value, str) and value.casefold() in ("true", "false"))


def as_category(value: Any, typed: bool) -> str:
    if is_boolean(value, typed):
        return str(value).casefold()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))  # 1.0 and 1 are the same category
    return str(value)


def column_type(values: list[Any], typed: bool) -> str:
    """`number`, `boolean`, `string` or `empty` (no value at all)."""
    present = [v for v in values if v is not None]
    if not present:
        return "empty"
    if all(is_boolean(v, typed) for v in present):
        return "boolean"
    if sum(as_number(v, typed) is not None for v in present) >= NUMBER_SHARE * len(present):
        return "number"
    return "string"
