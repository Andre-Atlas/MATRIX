"""Write the part of the server's OpenAPI contract that the TypeScript SDK uses (X1, ciclo 7).

Run with the server's virtualenv, from `server/`:

    uv run python ../sdk/typescript/scripts/export_openapi.py ../sdk/typescript/openapi.json

Only the paths under `SDK_PATH_PREFIXES` are kept, with the component schemas they reach, so a
route added elsewhere (an admin page, `/metrics`) does not change the SDK's contract. The app is
built on a throwaway SQLite database; nothing is served. Output is sorted and stable, so CI can
regenerate it and fail on any difference (`npm run openapi:check`).
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

SDK_PATH_PREFIXES = (
    "/v1/traces",
    "/api/v1/traces",
    "/api/v1/scores",
    "/api/v1/prompts",
    "/api/v1/datasets",
    "/api/v1/data-sets",
    "/api/v1/experiments",
    "/api/v1/blind-comparisons",
)
# Single routes the SDK uses outside those prefixes (A1, ciclo 9: `models.evaluate` and its benchmark run; R3,
# ciclo 11: a scan and its findings as dataset cases).
SDK_EXACT_PATHS = (
    "/api/v1/models/{model_id}/versions/{version}/evaluate",
    "/api/v1/benchmarks/runs/{run_id}",
    "/api/v1/safety/scans/{scan_id}",
    "/api/v1/safety/scans/{scan_id}/findings/{finding_id}/to-dataset",
)


def _refs(node: Any, out: set[str]) -> None:
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith("#/components/schemas/"):
            out.add(ref.rsplit("/", 1)[1])
        for value in node.values():
            _refs(value, out)
    elif isinstance(node, list):
        for value in node:
            _refs(value, out)


def sdk_subset(spec: dict[str, Any]) -> dict[str, Any]:
    paths = {
        path: item
        for path, item in spec["paths"].items()
        if path in SDK_EXACT_PATHS or any(path == p or path.startswith(p + "/") for p in SDK_PATH_PREFIXES)
    }
    schemas = spec.get("components", {}).get("schemas", {})
    keep: set[str] = set()
    _refs(paths, keep)
    pending = list(keep)
    while pending:
        name = pending.pop()
        found: set[str] = set()
        _refs(schemas.get(name, {}), found)
        for ref in found - keep:
            keep.add(ref)
            pending.append(ref)
    return {
        "openapi": spec["openapi"],
        "info": {"title": spec["info"]["title"], "version": spec["info"]["version"]},
        "paths": paths,
        "components": {"schemas": {name: schemas[name] for name in sorted(keep) if name in schemas}},
    }


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: export_openapi.py OUTPUT.json")
    target = Path(sys.argv[1])
    with tempfile.TemporaryDirectory() as tmp:
        for key in [k for k in os.environ if k.startswith("MATRIX_")]:
            del os.environ[key]
        os.environ["MATRIX_DATABASE_URL"] = f"sqlite:///{tmp}/openapi.db"
        os.environ["MATRIX_SPAN_STORE"] = "memory"
        from matrix_server.app import create_app

        spec = create_app().openapi()
    target.write_text(json.dumps(sdk_subset(spec), indent=2, sort_keys=True, ensure_ascii=False) + "\n")
    print(f"wrote {target} ({len(json.loads(target.read_text())['paths'])} paths)")


if __name__ == "__main__":
    main()
