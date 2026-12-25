"""The sources of a report: `resolve` checks and pins them when the report is created (API), `load` reads them in the
worker. Every lookup filters by project."""

from __future__ import annotations

import csv
import io
import json
import random
import unicodedata
from collections.abc import Callable, Iterable, Iterator, Mapping
from typing import Any, BinaryIO

from sqlalchemy import select
from sqlalchemy.orm import Session

from matrix_server.artifacts import ArtifactStore, BlobNotFound
from matrix_server.data_sets import service as data_sets
from matrix_server.data_sets.models import DataSetFile
from matrix_server.drift.config import (
    DataSetSource,
    DriftConfig,
    GoldenSource,
    MonitorTracesSource,
    TracesSource,
    parse_time,
)
from matrix_server.drift.table import (
    MAX_CELL_CHARS,
    MAX_COLUMN_NAME_CHARS,
    MAX_COLUMNS,
    Table,
    csv_cell,
    flatten,
)
from matrix_server.storage.db import as_utc
from matrix_server.storage.models import Dataset, DatasetCommit, DatasetCommitItem, DatasetItem

MAX_FILE_BYTES = 500 * 1024 * 1024  # contract G4
MAX_LINE_BYTES = 10 * 1024 * 1024
MAX_CELLS = 2_000_000  # rows * columns kept in memory for one side
MAX_CHARS = 160_000_000  # characters of text kept in memory for one side
CHECK_EVERY_ROWS = 5_000
SEED = 20261224  # the same source gives the same sample
CSV_SUFFIXES = {".csv": ",", ".tsv": "\t"}
JSONL_SUFFIXES = (".jsonl", ".ndjson")
TRACE_COLUMNS = ("latency_ms", "input_tokens", "output_tokens", "cost_usd", "status", "model", "input", "output")
TRACE_TEXT_COLUMNS = ("input", "output")


class SourceError(ValueError):
    """A source that cannot be used as asked; the message is safe to show. Retrying cannot help, so the job fails at
    once (`non_retryable`, read by the worker runner)."""

    non_retryable = True

    def __init__(self, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.status = status


Check = Callable[[], None]


# --- at creation ----------------------------------------------------------------------------------


def _suffix(path: str) -> str:
    dot = path.rfind(".")
    return path[dot:].lower() if dot >= 0 else ""


def _is_table(path: str) -> bool:
    return _suffix(path) in CSV_SUFFIXES or _suffix(path) in JSONL_SUFFIXES


def _resolve_data_set(db: Session, project_id: str, source: DataSetSource) -> dict[str, Any]:
    name, _, version_ref = source.ref.partition("@")
    try:
        version = data_sets.resolve_version(db, data_sets.get_data_set(db, project_id, name),
                                            version_ref or data_sets.LATEST)
    except data_sets.DataSetError as exc:
        raise SourceError(exc.detail, exc.status_code) from None
    files = select(DataSetFile.path, DataSetFile.size).where(
        DataSetFile.version_id == version.id, DataSetFile.project_id == project_id
    )
    if source.path is not None:
        path = unicodedata.normalize("NFC", source.path)  # as stored (macOS may send NFD)
        found = db.execute(files.where(DataSetFile.path == path)).first() if "\x00" not in path else None
        if found is None:
            raise SourceError(f"file not found in {name}@{version.version}", 404)
        if not _is_table(found.path):
            raise SourceError("only .csv, .tsv, .jsonl and .ndjson files can be compared")
    else:
        tables = [f for f in db.execute(files.order_by(DataSetFile.path)) if _is_table(f.path)]
        if len(tables) != 1:
            raise SourceError(f"{name}@{version.version} has {len(tables)} CSV, TSV or JSONL files: give the `path` of one")
        found = tables[0]
    if found.size > MAX_FILE_BYTES:
        raise SourceError(f"the file has {found.size} bytes (limit {MAX_FILE_BYTES})")
    return {"type": "dataset_version", "ref": f"{name}@{version.version}", "version_id": version.id, "path": found.path}


def _resolve_golden(db: Session, project_id: str, source: GoldenSource) -> dict[str, Any]:
    dataset_id, _, commit_id = source.ref.partition("@")
    if "\x00" in source.ref:
        raise SourceError("dataset not found", 404)
    name = db.scalar(select(Dataset.name).where(Dataset.id == dataset_id, Dataset.project_id == project_id))
    if name is None:
        raise SourceError("dataset not found", 404)
    if commit_id and db.scalar(
        select(DatasetCommit.id).where(DatasetCommit.id == commit_id, DatasetCommit.dataset_id == dataset_id,
                                       DatasetCommit.project_id == project_id)
    ) is None:
        raise SourceError("commit not found in this dataset", 404)
    return {"type": "golden_dataset", "ref": source.ref, "dataset_id": dataset_id, "name": name,
            "commit_id": commit_id or None}


def resolve(db: Session, project_id: str, source: DataSetSource | GoldenSource | TracesSource, now: Any) -> dict[str, Any]:
    """The source with everything pinned that can be: the data-set version and file, the end of the window."""
    if isinstance(source, DataSetSource):
        out = _resolve_data_set(db, project_id, source)
    elif isinstance(source, GoldenSource):
        out = _resolve_golden(db, project_id, source)
    else:
        end = source.window.to or now
        if end <= source.window.from_:
            raise SourceError("the window starts in the future")
        out = {"type": "traces", "ref": source.ref,
               "window": {"from": _iso(source.window.from_), "to": _iso(end)}}
    return {**out, "sample": source.sample}


def pin(db: Session, project_id: str, config: DriftConfig, now: Any) -> dict[str, Any]:
    """The config as a report stores it, with both sources pinned. `SourceError` names the side that cannot be used."""
    out = config.stored()
    for side in ("reference", "current"):
        source = getattr(config, side)
        try:
            out[side] = resolve(db, project_id, source.at(now) if isinstance(source, MonitorTracesSource) else source, now)
        except SourceError as exc:
            raise SourceError(f"{side}: {exc}", exc.status) from None
    return out


def _iso(value: Any) -> str:
    return as_utc(value).isoformat().replace("+00:00", "Z")


# --- in the worker --------------------------------------------------------------------------------


def _chars(row: Mapping[str, Any]) -> int:
    return sum(len(v) for v in row.values() if isinstance(v, str))


def _reservoir(rows: Iterable[Mapping[str, Any]], size: int, check: Check) -> tuple[list[Any], int, bool]:
    """A uniform sample of at most `size` rows (algorithm R, fixed seed), the number of rows seen, and whether the
    sample had to shrink to stay under `MAX_CELLS` and `MAX_CHARS`. The order of the source is not kept once it samples."""
    rng = random.Random(SEED)
    sample: list[Any] = []
    seen = 0
    widest = 1
    chars = 0
    shrunk = False
    for row in rows:
        if seen % CHECK_EVERY_ROWS == 0:
            check()
        seen += 1
        widest = max(widest, len(row))
        room = max(1, MAX_CELLS // widest)
        if room < size:
            size, shrunk = room, True
            if len(sample) > size:
                sample = rng.sample(sample, size)
                chars = sum(map(_chars, sample))
        if len(sample) < size:
            sample.append(row)
            chars += _chars(row)
        elif (slot := rng.randrange(seen)) < size:
            chars += _chars(row) - _chars(sample[slot])
            sample[slot] = row
        while chars > MAX_CHARS and len(sample) > 1:
            size, shrunk = len(sample) // 2, True
            sample = rng.sample(sample, size)
            chars = sum(map(_chars, sample))
    return sample, seen, shrunk


class _Raw(io.RawIOBase):
    """The body of an S3 object (only `read(n)` is certain to be there) as a raw stream, so it can be buffered."""

    def __init__(self, body: Any) -> None:
        self._body = body

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: Any) -> int:
        data = self._body.read(len(buffer))
        buffer[: len(data)] = data
        return len(data)


def _lines(stream: BinaryIO) -> Iterator[str]:
    """Lines as text, without reading an endless one into memory. Bytes that are not UTF-8 become U+FFFD."""
    first = True
    while line := stream.readline(MAX_LINE_BYTES + 1):
        if len(line) > MAX_LINE_BYTES:
            raise SourceError(f"a line of the file is longer than {MAX_LINE_BYTES} bytes")
        yield line.decode("utf-8-sig" if first else "utf-8", "replace")
        first = False


def _delimiter(header: str, default: str) -> str:
    """The separator that splits the header line most; `default` on a tie."""
    return max((default, ",", ";", "\t", "|"), key=header.count)


def _header(names: list[str]) -> list[str]:
    """Unique column names. Linear in the number of columns: the header is one line of a file of up to hundreds of
    megabytes, read before any limit on the columns applies."""
    out: list[str] = []
    seen: set[str] = set()
    following: dict[str, int] = {}  # the next suffix to try for a repeated name
    for i, raw in enumerate(names):
        name = base = raw.strip()[:MAX_COLUMN_NAME_CHARS] or f"column_{i + 1}"
        while name in seen:
            n = following.get(base, 2)
            name, following[base] = f"{base}_{n}", n + 1
        seen.add(name)
        out.append(name)
    return out


def _csv_rows(lines: Iterator[str], default_delimiter: str, keep: set[str] | None) -> Iterator[dict[str, Any]]:
    first = next(lines, None)
    if first is None:
        return
    delimiter = _delimiter(first, default_delimiter)

    def every() -> Iterator[str]:
        yield first
        yield from lines

    reader = csv.reader((line.replace("\x00", "") for line in every()), delimiter=delimiter)
    try:
        header = _header(next(reader, []))
        wanted = [(i, name) for i, name in enumerate(header) if keep is None or name in keep]
        if len(wanted) > MAX_COLUMNS:
            raise SourceError(f"the file has {len(wanted)} columns (limit {MAX_COLUMNS}): choose some with `columns`")
        for cells in reader:
            if cells:  # a blank line
                yield {name: csv_cell(cells[i]) if i < len(cells) else None for i, name in wanted}
    except csv.Error as exc:
        raise SourceError(f"invalid CSV near line {reader.line_num}: {exc}") from None


def _jsonl_rows(lines: Iterator[str], keep: set[str] | None) -> Iterator[dict[str, Any]]:
    names: set[str] = set()
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except (ValueError, RecursionError):
            raise SourceError(f"line {number} is not valid JSON") from None
        if not isinstance(row, dict):
            raise SourceError(f"line {number} is not a JSON object")
        cells = {k[:MAX_COLUMN_NAME_CHARS]: v for k, v in flatten(row).items()}
        if keep is not None:
            cells = {k: v for k, v in cells.items() if k in keep}
        names.update(cells)
        if len(names) > MAX_COLUMNS:
            raise SourceError(f"the file has more than {MAX_COLUMNS} columns: choose some with `columns`")
        yield cells


def _load_data_set(
    session: Session, project_id: str, source: dict[str, Any], store: ArtifactStore, keep: set[str] | None, check: Check
) -> Table:
    sha256 = session.scalar(
        select(DataSetFile.sha256).where(
            DataSetFile.version_id == source["version_id"], DataSetFile.project_id == project_id,
            DataSetFile.path == source["path"],
        )
    )
    session.rollback()  # no transaction stays open while the file is read
    if sha256 is None:
        raise SourceError(f"{source['ref']} was deleted")
    try:
        stream = store.open(project_id, sha256)
    except BlobNotFound:
        raise SourceError(f"the content of {source['path']} is no longer stored") from None
    with stream:
        suffix = _suffix(source["path"])
        lines = _lines(stream if isinstance(stream, io.BufferedReader) else io.BufferedReader(_Raw(stream), 1 << 20))
        typed = suffix in JSONL_SUFFIXES
        rows = _jsonl_rows(lines, keep) if typed else _csv_rows(lines, CSV_SUFFIXES[suffix], keep)
        sample, total, shrunk = _reservoir(rows, int(source["sample"]), check)
    return Table.from_rows(sample, total, _shrunk_warning(shrunk, len(sample)), typed=typed)


def _shrunk_warning(shrunk: bool, rows: int) -> list[str]:
    return [f"the sample was cut to {rows} rows to fit in memory"] if shrunk else []


def _golden_row(item: Any) -> dict[str, Any]:
    cells = flatten(item.input if isinstance(item.input, dict) else {"value": item.input}, "input.")
    cells["expected_output"] = item.expected_output[:MAX_CELL_CHARS] if item.expected_output is not None else None
    cells["context_chunks"] = len(item.context or [])
    meta = item.metadata if isinstance(item.metadata, dict) else {}
    cells.update(flatten({k: v for k, v in meta.items() if k != "item_key"}, "metadata."))
    return {k[:MAX_COLUMN_NAME_CHARS]: v for k, v in cells.items()}


def _load_golden(session: Session, project_id: str, source: dict[str, Any], keep: set[str] | None, check: Check) -> Table:
    owner = (select(DatasetCommit.id).where(DatasetCommit.id == source["commit_id"], DatasetCommit.project_id == project_id)
             if source["commit_id"] else
             select(Dataset.id).where(Dataset.id == source["dataset_id"], Dataset.project_id == project_id))
    if session.scalar(owner) is None:  # its items went with it: an empty table would read as "nothing to compare"
        raise SourceError(f"dataset {source['name']} was deleted")
    model: Any = DatasetCommitItem if source["commit_id"] else DatasetItem
    parent = model.commit_id == source["commit_id"] if source["commit_id"] else model.dataset_id == source["dataset_id"]
    query = (
        select(model.input, model.expected_output, model.context, model.metadata_.label("metadata"))
        .where(parent, model.project_id == project_id)
        .order_by(model.id)
        .execution_options(yield_per=500)
    )

    def rows() -> Iterator[dict[str, Any]]:
        with session.execute(query) as items:
            for item in items:
                cells = _golden_row(item)
                yield cells if keep is None else {k: v for k, v in cells.items() if k in keep}

    sample, total, shrunk = _reservoir(rows(), int(source["sample"]), check)
    session.rollback()
    return Table.from_rows(sample, total, _shrunk_warning(shrunk, len(sample)))


def _load_traces(
    project_id: str, source: dict[str, Any], span_store: Any, keep: set[str] | None, check: Check
) -> Table:
    rows, total = span_store.sample_traces(
        project_id,
        since=parse_time(source["window"]["from"]),
        until=parse_time(source["window"]["to"]),
        name=source["ref"],
        limit=int(source["sample"]),
        max_chars=MAX_CELL_CHARS,
        max_total_chars=MAX_CHARS,
        check=check,
    )
    names = [n for n in TRACE_COLUMNS if keep is None or n in keep]
    return Table({n: [row[n] for row in rows] for n in names}, len(rows), total,
                 _shrunk_warning(len(rows) < min(total, int(source["sample"])), len(rows)))


def load(
    session: Session,
    project_id: str,
    source: dict[str, Any],
    *,
    store: Callable[[], ArtifactStore],
    span_store: Callable[[], Any],
    columns: list[str] | None = None,
    check: Check = lambda: None,
) -> Table:
    """Read a source pinned by `resolve`. Leaves no transaction open in `session`."""
    keep = set(columns) if columns is not None else None
    if source["type"] == "dataset_version":
        return _load_data_set(session, project_id, source, store(), keep, check)
    if source["type"] == "golden_dataset":
        return _load_golden(session, project_id, source, keep, check)
    session.rollback()
    return _load_traces(project_id, source, span_store(), keep, check)
