#!/usr/bin/env python3
"""Falha se a saída do `pytest -rxXs` tiver skips fora da lista permitida, ou xfail/xpass não previsto.

Uso: pytest -q -rxXs | tee out.txt; python scripts/check_skips.py out.txt   (ou lendo do stdin)

Só são aceitos skips cujo arquivo E motivo batem exatamente com uma entrada de `ALLOWED`: o fixture
do backend S3 em `tests/test_artifacts.py` (pula sem endpoint) e o skip estrutural do teste de
performance em `tests/test_runs_api.py` (só roda em 1 das combinações de store parametrizadas). Um
motivo que apenas contenha o texto permitido, ou o mesmo motivo noutro arquivo, não passa. Linhas
XFAIL/XPASS (e contagens `xfailed`/`xpassed` no resumo) e contagens de `skipped` no resumo que não
correspondem às linhas `SKIPPED` listadas derrubam o job (saída 1). A única exceção são os xfail de
bugs conhecidos em `KNOWN_XFAILS`; uma entrada de `KNOWN_XFAILS` sem nenhuma linha XFAIL na saída
(o bug foi corrigido e o `xfail` saiu do teste) também derruba o job, para a lista não guardar exceções
velhas. Por isso a checagem vale para a suíte inteira, como no CI.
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
        # B1: the code benchmark runs its tests in the Docker sandbox.
        ("tests/test_b1_own_fixtures.py", "Docker daemon not available"),
        # N2: the `code` node of the decision graph runs its check in the Docker sandbox.
        ("tests/test_n2_agent_metrics.py", "Docker daemon not available"),
        ("tests/test_benchmarks_real_ollama.py", "Docker daemon not available"),
    }
)
ALLOWED = STRICT_LOCAL_ALLOWED | DOCKER_SKIPS | frozenset(
    {
        ("tests/test_artifacts.py", "MATRIX_TEST_S3_ENDPOINT not set"),
        ("tests/test_egress.py", "openssl not available"),  # the TLS pinning fixture needs the openssl CLI
        ("tests/test_vectors_drift.py", "Ollama not available"),
        ("tests/test_vectors_drift.py", "vectors-engines extra not installed"),
        # R5 (audit T-10): the real RandomForest needs scikit-learn, shipped in the same extra.
        ("tests/test_r5_sweeps_importance.py", "scikit-learn is not installed (uv sync --extra vectors-engines)"),
        # L4: the real Inspect evaluation also needs the local model server (ADR-016).
        ("tests/test_sandboxes_inspect.py", "Ollama not available"),
        # L3: the real text/vision benchmark engines also need the local model server (ADR-017).
        ("tests/test_benchmarks_real_ollama.py", "Ollama not available"),
        # Real engines the plain CI job does not install or start (audit T-4).
        ("tests/test_benchmarks_real_engines.py", "lm-eval is not installed (uv sync --extra engines)"),
        # B1: the harness tasks on the own fixtures (the `engines-fixtures` job runs them with the extra).
        ("tests/test_b1_own_fixtures.py", "lm-eval is not installed (uv sync --extra engines)"),
        # A1: the default evaluation of a served version runs the harness tasks (same job, with the extra).
        ("tests/test_a1_version_evaluation.py", "lm-eval is not installed (uv sync --extra engines)"),
        ("tests/test_benchmarks_real_ollama.py", "lm-eval is not installed (uv sync --extra engines)"),
        ("tests/test_benchmarks_real_ollama.py", "Ollama model not available"),
        ("tests/test_gateway_ollama_live.py", "Ollama not available"),
        # A pulled-model check separate from "server down" (audit T-14, tests/ollama_helpers.py).
        ("tests/test_gateway_ollama_live.py", "Ollama model not available"),
        ("tests/test_vectors_drift.py", "Ollama model not available"),
        # L6: the safety scan against the real local model (ADR-016).
        ("tests/test_safety_real_ollama.py", "Ollama not available"),
        ("tests/test_safety_real_ollama.py", "Ollama model not available"),
        # E1: the LLM judge against the real local model (ADR-018).
        ("tests/test_evals_ollama_judge_live.py", "Ollama not available"),
        ("tests/test_evals_ollama_judge_live.py", "Ollama model not available"),
        # E2: an experiment judged end to end by the real local model.
        ("tests/test_e2_ollama_live.py", "Ollama not available"),
        ("tests/test_e2_ollama_live.py", "Ollama model not available"),
        # D1 of ciclo 10: the synthetic dataset from the real `qwen2.5:7b` (measured on the Mac in V1).
        ("tests/test_d1c10_synthetic_live.py", "Ollama not available"),
        ("tests/test_d1c10_synthetic_live.py", "Ollama model not available"),
        # P1 (ciclo 10): the playground against the real local model.
        ("tests/test_p1_playground_live.py", "Ollama not available"),
        ("tests/test_p1_playground_live.py", "Ollama model not available"),
        # `tests/ollama_helpers.py::require_ollama` reports its skip at the calling test (Z1 do ciclo 5):
        # no entry for the helper itself, so only the files listed above may skip by lack of Ollama.
    }
)
# Bugs conhecidos da auditoria, marcados `xfail(strict=True)` até a tarefa que os corrige (ciclo 4: R1,
# R2 e R3). Só passam por (arquivo, ID do achado); corrigido o bug, o teste vira XPASS, o pytest falha
# e a entrada sai daqui. XPASS nunca é aceito.
KNOWN_XFAILS = frozenset(
    {
    }
)
XFAIL_LINE = re.compile(r"^XFAIL (.*?)::\S+ - ([A-Z]-\d+(?:/[A-Z]-\d+)*): ")
XFAIL_SUMMARY = re.compile(r"\b(\d+)\s+xfailed\b")
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
# `SKIPPED [3] tests/test_x.py:10: motivo` (pytest -rs); the count is absent for a single skip.
LINE = re.compile(r"^SKIPPED(?: \[(\d+)\])? (.*?):(\d+): (.*)$")
XLINE = re.compile(r"^(XFAIL|XPASS)\b")
XPASS_SUMMARY = re.compile(r"\b\d+\s+xpassed\b")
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


def _known_xfail(line: str) -> tuple[str, str] | None:
    """The `KNOWN_XFAILS` entry that this XFAIL line matches, if any."""
    m = XFAIL_LINE.match(line)
    if not m:
        return None
    path = m.group(1).replace("\\", "/")
    for f, bug in KNOWN_XFAILS:
        if (path == f or path.endswith("/" + f)) and m.group(2) == bug:
            return f, bug
    return None


def unexpected(output: str, *, strict_local: bool = False, require_docker: bool = False) -> list[str]:
    bad: list[str] = []
    parsed_skipped = 0
    summary_skips: list[tuple[int, str]] = []
    known_xfails = 0
    seen_known: set[tuple[str, str]] = set()
    summary_xfails: list[tuple[int, str]] = []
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
            entry = _known_xfail(line)
            if entry is not None:
                known_xfails += 1
                seen_known.add(entry)
            else:
                bad.append(line)
        else:
            if XPASS_SUMMARY.search(line):
                bad.append(line)
            xm = XFAIL_SUMMARY.search(line)
            if xm:
                summary_xfails.append((int(xm.group(1)), line))
            sm = SKIP_SUMMARY.search(line)
            if sm:
                summary_skips.append((int(sm.group(1)), line))
    for count, summary_line in summary_skips:
        if count != parsed_skipped:
            bad.append(
                f"summary skipped count mismatch ({count} reported vs {parsed_skipped} parsed): {summary_line}"
            )
    for count, summary_line in summary_xfails:
        if count != known_xfails and summary_line not in bad:  # already listed for an xpass
            bad.append(
                f"summary xfailed count mismatch ({count} reported vs {known_xfails} known): {summary_line}"
                if known_xfails
                else summary_line
            )
    for f, bug in sorted(KNOWN_XFAILS - seen_known):
        bad.append(f"stale KNOWN_XFAILS entry (no XFAIL line for it; remove it): {f} {bug}")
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
