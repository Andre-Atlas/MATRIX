"""Ciclo 3 (tudo local): data-sets, chaves virtuais do gateway, motor Inspect, safety com alvo real

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-17 12:00:00

Composes the cycle 3 fragments (`migrations/fragments/`, kept as the source, like 0009's):
- l7_data_sets: `data_sets`, `data_set_versions`, `data_set_files`, `data_set_tags` (C2, G3 section 2)
- l2_gateway: `gateway_virtual_keys` (`mxv_` keys, C4)
- l4_sandboxes: `sandbox_runs.engine_info` + removal of explicit null limits in `sandbox_policy` (C6)
- l6_safety: six columns on `safety_scans` + idempotent fix of the rows written before L6 (C7)

Order: the purely additive tables first (L7, L2: nothing that exists is touched), then the column
changes that also correct data (L4, L6). The four fragments are independent of each other;
`downgrade()` runs them in reverse order.

What `downgrade()` (0010 -> 0009) discards, logged with row counts before anything is dropped:
- every file data-set: the four `data_set*` tables (manifests, versions, tags). The artifacts the
  manifests point at stay. The `mlops_artifact_lineage` edges from or to a `data_set_version` node are
  deleted with them (0009 code does not know that node kind); `runs.dataset_version_id` keeps the id
  as an opaque reference.
- every gateway virtual key (`gateway_virtual_keys`): clients using an `mxv_` key stop authenticating.
- `sandbox_runs.engine_info`. Runs of the `inspect` backend stay (0009 code fails a queued one with
  "Unsupported sandbox runner_backend"); the null limit keys removed by the upgrade are not restored
  (they meant "server default", which is what their absence means).
- `safety_scans.message`, `error_count`, `not_tested_count`, `config`, `job_id`, `finished_at`. Scans
  started by L6 code keep their status (`queued`, `running`, `error`, `cancelled` fit the 0009
  column); the data fix (old rows marked `simulated`, empty `passed`/`warning` turned `not_evaluated`)
  is not undone, on purpose: it removed claims that no model ever backed. `config` is the only mark of
  an L6 scan, so a later upgrade treats those scans as pre-L6 ones: labelled `simulated` (the safe
  direction), and a `passed`/`warning`/`failed` one also gets the legacy message.
Upgrading again after a downgrade is otherwise safe: both data fixes only touch rows that need them.
"""

from __future__ import annotations

import importlib.util
import logging
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | Sequence[str] | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_FRAGMENTS = (
    "l7_data_sets",
    "l2_gateway",
    "l4_sandboxes",
    "l6_safety",
)

log = logging.getLogger("alembic.runtime.migration")


def _load_fragment(name: str) -> ModuleType:
    path = Path(__file__).resolve().parents[1] / "fragments" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"matrix_migration_fragment_{name}", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load migration fragment: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _count(conn: sa.Connection, sql: str) -> int:
    return int(conn.execute(sa.text(sql)).scalar_one())


def discarded_by_downgrade(conn: sa.Connection) -> dict[str, int]:
    """Rows (or non-empty values) the downgrade drops, by what they are. Read before dropping."""
    return {
        "data_sets": _count(conn, "SELECT count(*) FROM data_sets"),
        "data_set_versions": _count(conn, "SELECT count(*) FROM data_set_versions"),
        "data_set_files": _count(conn, "SELECT count(*) FROM data_set_files"),
        "data_set_tags": _count(conn, "SELECT count(*) FROM data_set_tags"),
        "mlops_artifact_lineage (data_set_version edges)": _count(
            conn,
            "SELECT count(*) FROM mlops_artifact_lineage "
            "WHERE source_type = 'data_set_version' OR target_type = 'data_set_version'",
        ),
        "gateway_virtual_keys": _count(conn, "SELECT count(*) FROM gateway_virtual_keys"),
        "sandbox_runs.engine_info": _count(
            conn, "SELECT count(*) FROM sandbox_runs WHERE engine_info IS NOT NULL"
        ),
        "safety_scans (L6 columns)": _count(
            conn,
            "SELECT count(*) FROM safety_scans WHERE config IS NOT NULL OR message IS NOT NULL "
            "OR job_id IS NOT NULL OR finished_at IS NOT NULL OR error_count <> 0 OR not_tested_count <> 0",
        ),
    }


def upgrade() -> None:
    for name in _FRAGMENTS:
        _load_fragment(name).upgrade()


def downgrade() -> None:
    discarded = {k: v for k, v in discarded_by_downgrade(op.get_bind()).items() if v}
    if discarded:
        log.warning(
            "downgrade 0010 -> 0009 discards: %s", ", ".join(f"{k}={v}" for k, v in discarded.items())
        )
    for name in reversed(_FRAGMENTS):
        _load_fragment(name).downgrade()
