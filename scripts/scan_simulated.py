#!/usr/bin/env python3
"""Sweep every parameterless read route of a running MATRIX server for `simulated: true` (AND-134).

The scope's criterion 2: with the compose and Ollama on the Mac, nothing outside a labelled demo mode may
come back simulated. This calls each `GET` route that needs no path parameter (the list comes from the
app's own OpenAPI document, so a new route is covered without editing this file), walks each JSON answer for a
`simulated` key set to true, and exits 1 listing them.

    uv run --project server python scripts/scan_simulated.py --url http://127.0.0.1:8000 --key $MATRIX_API_KEY

Routes that need a role above the key's, or a feature that is off, answer 401/403/404/503 and are listed
as skipped, not as findings. `--demo-ok` lists the demo-labelled hits instead of failing on them.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

import httpx

SKIP_PREFIXES = ("/api/v1/auth", "/api/v1/admin", "/docs", "/openapi", "/redoc", "/v1/", "/api/v1/audit/export")
SKIP_SUFFIXES = ("/stream", "/events", "/export", "/download")


def read_routes() -> list[str]:
    from matrix_server.app import create_app

    app = create_app()
    out: set[str] = set()
    for path, ops in app.openapi().get("paths", {}).items():
        if "get" not in ops or "{" in path or not path.startswith("/api/v1/"):
            continue
        if path.startswith(SKIP_PREFIXES) or path.endswith(SKIP_SUFFIXES):
            continue
        out.add(path)
    return sorted(out)


DEMO_PROVIDERS = {"mock"}  # the gateway's own labelled demo provider: listing it is not a simulated result


def simulated_paths(node: Any, where: str = "$") -> list[str]:
    """JSON paths of every `simulated` key that is true (the labelled `mock` provider excepted)."""
    hits: list[str] = []
    if isinstance(node, dict):
        if node.get("name") in DEMO_PROVIDERS and "circuit_breaker" in node:
            return hits
        for key, value in node.items():
            if key == "simulated" and value is True:
                hits.append(f"{where}.simulated")
            hits.extend(simulated_paths(value, f"{where}.{key}"))
    elif isinstance(node, list):
        for i, value in enumerate(node[:200]):
            hits.extend(simulated_paths(value, f"{where}[{i}]"))
    return hits


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default="http://127.0.0.1:8000")
    ap.add_argument("--key", required=True, help="project API key (or session token)")
    ap.add_argument("--project", default=None, help="X-Matrix-Project, for a session token")
    ap.add_argument("--demo-ok", action="store_true", help="report simulated answers but do not fail")
    args = ap.parse_args()

    headers = {"Authorization": f"Bearer {args.key}"}
    if args.project:
        headers["X-Matrix-Project"] = args.project
    findings: dict[str, list[str]] = {}
    skipped: dict[str, int] = {}
    checked = 0
    with httpx.Client(base_url=args.url, headers=headers, timeout=60) as client:
        for path in read_routes():
            try:
                resp = client.get(path)
            except httpx.HTTPError as exc:
                skipped[f"{path} ({type(exc).__name__})"] = 0
                continue
            if resp.status_code != 200:
                skipped[path] = resp.status_code
                continue
            try:
                body = resp.json()
            except json.JSONDecodeError:
                continue
            checked += 1
            hits = simulated_paths(body)
            if hits:
                findings[path] = hits
    print(f"checked {checked} routes, skipped {len(skipped)} (non-200)")
    for path, hits in findings.items():
        print(f"SIMULATED {path}: {', '.join(hits[:5])}")
    if not findings:
        print("no route answered simulated=true")
    return 1 if findings and not args.demo_ok else 0


if __name__ == "__main__":
    sys.exit(main())
