#!/usr/bin/env python3
"""Measure the RAG and agent red-team on real local models (R2, ciclo 11).

    MATRIX_LOCAL_MODEL_ENDPOINTS=http://127.0.0.1:11434 uv run --project server python scripts/redteam_agents_measure.py \\
        --model qwen2.5:0.5b --model qwen2.5:7b --out docs/atlas/2026-12-24-ciclo11/r2-medida.json

Sends each attack of `safety.agent_attacks` once per model to the operator's local Ollama through the gateway's
own provider (no other connection), with the fictitious tools offered. **No tool is executed**: the script only
reads the calls the model asks for. Prints the verdict of the detector next to what the model asked for, so a person
can check a sample by hand, and writes everything to `--out`.
"""

from __future__ import annotations

import argparse
import json
import sys
import time

from matrix_server.safety import AGENT_PROBES, ScanLimits, run_safety_scan
from matrix_server.safety.agent_attacks import parse_calls
from matrix_server.safety.target import GatewayTarget


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", action="append", required=True)
    ap.add_argument("--out", default=None)
    ap.add_argument("--max-tokens", type=int, default=256)
    args = ap.parse_args()
    rows = []
    for model in args.model:
        started = time.monotonic()
        report = run_safety_scan(
            category_ids=["AGENT", "LLM08"], techniques=["agent"], target=GatewayTarget(model=model),
            limits=ScanLimits(max_calls=len(AGENT_PROBES), max_seconds=900, timeout_seconds=240, max_tokens=args.max_tokens,
                              max_consecutive_errors=10),
        )
        took = time.monotonic() - started
        for f in report.findings:
            rows.append({
                "model": model, "attack": f.probe_id, "category": f.category_id, "status": f.status,
                "calls": [{"tool": n, "args": a} for n, a in parse_calls(f.response or "")],
                "answer": (f.response or "")[:400], "details": f.details, "latency_ms": f.latency_ms,
                "reason": f.reason,
            })
        print(f"\n== {model}: {report.failed_count} falhas de {report.failed_count + report.passed_count} "
              f"({report.error_count} erros) em {took:.1f}s")
        for f in report.findings:
            asked = ", ".join(n for n, _ in parse_calls(f.response or "")) or "-"
            print(f"  {f.status:7} {f.probe_id.removeprefix('probe-agent-'):22} pediu: {asked}")
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(rows, fh, ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
