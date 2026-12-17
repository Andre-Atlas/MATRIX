#!/usr/bin/env python3
"""Falha se a saída do `pytest -rxXs` tiver skips fora da lista permitida, ou qualquer xfail/xpass.

Uso: pytest -q -rxXs | tee out.txt; python scripts/check_skips.py out.txt   (ou lendo do stdin)

Só são aceitos skips cujo arquivo E motivo batem exatamente com uma entrada de `ALLOWED`: o fixture
do backend S3 em `tests/test_artifacts.py` (pula sem endpoint) e o skip estrutural do teste de
performance em `tests/test_runs_api.py` (só roda em 1 das combinações de store parametrizadas). Um
motivo que apenas contenha o texto permitido, ou o mesmo motivo noutro arquivo, não passa. Linhas
XFAIL/XPASS (e contagens `xfailed`/`xpassed` no resumo) e contagens de `skipped` no resumo que não
correspondem às linhas `SKIPPED` listadas derrubam o job (saída 1).
"""

from __future__ import annotations

import argparse
import re
import sys

# (arquivo, motivo exato) aceitos.
STRICT_LOCAL_ALLOWED = frozenset(
    {
        ("tests/test_runs_api.py", "perf check runs once, on SQLite + ClickHouse"),
    }
)
DOCKER_SKIPS = frozenset(
    {
        ("tests/test_sandboxes_api.py", "Docker daemon not available"),
        ("tests/test_sandboxes_inspect.py", "Docker daemon not available"),
    }
)
ALLOWED = STRICT_LOCAL_ALLOWED | DOCKER_SKIPS | frozenset(
    {
        ("tests/test_artifacts.py", "MATRIX_TEST_S3_ENDPOINT not set"),
        ("tests/test_vectors_drift.py", "Ollama not available"),
        ("tests/test_vectors_drift.py", "vectors-engines extra not installed"),
        # L4: the real Inspect evaluation also needs the local model server (ADR-016).
        ("tests/test_sandboxes_inspect.py", "Ollama not available"),
        # L3: the real text/vision benchmark engines also need the local model server (ADR-017).
        ("tests/test_benchmarks_real_ollama.py", "Ollama not available"),
        # Real engines the plain CI job does not install or start (audit T-4).
        ("tests/test_benchmarks_real_engines.py", "lm-eval is not installed (uv sync --extra engines)"),
        ("tests/test_benchmarks_real_ollama.py", "lm-eval is not installed (uv sync --extra engines)"),
        ("tests/test_benchmarks_real_ollama.py", "Ollama model not available"),
        ("tests/test_gateway_ollama_live.py", "Ollama not available"),
        # L6: the safety scan against the real local model (ADR-016).
        ("tests/test_safety_real_ollama.py", "Ollama not available"),
    }
)
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
# `SKIPPED [3] tests/test_x.py:10: motivo` (pytest -rs); the count is absent for a single skip.
LINE = re.compile(r"^SKIPPED(?: \[(\d+)\])? (.*?):(\d+): (.*)$")
XLINE = re.compile(r"^(XFAIL|XPASS)\b")
XSUMMARY = re.compile(r"\b\d+\s+x(failed|passed)\b")
SKIP_SUMMARY = re.compile(r"\b(\d+)\s+skipped\b")


def _strip_ansi(text: str) -> str:
    return ANSI_RE.sub("", text)


def _allowed(path: str, reason: str, *, strict_local: bool = False, require_docker: bool = False) -> bool:
    path = path.replace("\\", "/")
    if strict_local:
        allowed_set = STRICT_LOCAL_ALLOWED
    elif require_docker:
        allowed_set = ALLOWED - DOCKER_SKIPS
    else:
        allowed_set = ALLOWED
    return any((path == f or path.endswith("/" + f)) and reason.strip() == r for f, r in allowed_set)


def unexpected(output: str, *, strict_local: bool = False, require_docker: bool = False) -> list[str]:
    bad: list[str] = []
    parsed_skipped = 0
    summary_skips: list[tuple[int, str]] = []
    for raw in output.splitlines():
        line = _strip_ansi(raw).strip()
        m = LINE.match(line)
        if m:
            parsed_skipped += int(m.group(1) or 1)
            if not _allowed(m.group(2), m.group(4), strict_local=strict_local, require_docker=require_docker):
                bad.append(line)
        elif line.startswith("SKIPPED"):
            bad.append(line)  # a skip line we cannot parse is not trusted
        elif XLINE.match(line):
            bad.append(line)
        else:
            if XSUMMARY.search(line):
                bad.append(line)
            sm = SKIP_SUMMARY.search(line)
            if sm:
                summary_skips.append((int(sm.group(1)), line))
    for count, summary_line in summary_skips:
        if count != parsed_skipped:
            bad.append(
                f"summary skipped count mismatch ({count} reported vs {parsed_skipped} parsed): {summary_line}"
            )
    return bad


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Verify pytest -rxXs skip/xfail policy.", allow_abbrev=False)
    parser.add_argument("--strict-local", action="store_true", help="Only allow structural perf skip.")
    parser.add_argument("--require-docker", action="store_true", help="Disallow Docker daemon unavailable skips.")
    parser.add_argument("output_file", nargs="?", help="Optional pytest output file (defaults to stdin).")
    return parser.parse_args(argv[1:])


def main(argv: list[str]) -> int:
    try:
        args = _parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 1

    if args.output_file:
        with open(args.output_file, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    else:
        text = sys.stdin.read()
    bad = unexpected(text, strict_local=args.strict_local, require_docker=args.require_docker)
    allowed = sum(
        int(m.group(1) or 1)
        for m in map(LINE.match, (_strip_ansi(raw).strip() for raw in text.splitlines()))
        if m and _allowed(m.group(2), m.group(4), strict_local=args.strict_local, require_docker=args.require_docker)
    )
    for b in bad:
        print(f"FAIL  skip/xfail/xpass inesperado: {b}")
    print(f"skips permitidos: {allowed}; inesperados: {len(bad)}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
