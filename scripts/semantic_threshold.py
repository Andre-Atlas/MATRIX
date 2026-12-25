"""Measure the semantic cache threshold on this machine (AND-138): hits and wrong hits per cosine threshold,
before and after the guards, per language, and the time of one embedding.

    uv run --project server python scripts/semantic_threshold.py [--url http://127.0.0.1:11434] [--model all-minilm]

Reads `server/tests/fixtures/semantic_cache_pairs.json` (`paraphrase` pairs must hit, `near_different` pairs,
which look alike and need another answer, must not) and embeds with the local Ollama, the same call the gateway
makes. Prints a Markdown report. No network beyond the local Ollama.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

import httpx

from matrix_server.gateway.semantic_cache import cosine, guard_signature, guards_agree

FIXTURE = Path(__file__).resolve().parents[1] / "server" / "tests" / "fixtures" / "semantic_cache_pairs.json"
THRESHOLDS = [0.70, 0.75, 0.80, 0.85, 0.88, 0.90, 0.92, 0.94, 0.95, 0.96, 0.97, 0.98, 0.99]


def unit(vec: list[float]) -> tuple[float, ...]:
    norm = sum(x * x for x in vec) ** 0.5
    return tuple(x / norm for x in vec)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:11434")
    ap.add_argument("--model", default="all-minilm")
    ap.add_argument("--json", action="store_true", help="print the raw numbers as JSON")
    args = ap.parse_args()
    pairs = json.loads(FIXTURE.read_text(encoding="utf-8"))["pairs"]
    texts = sorted({t for p in pairs for t in (p["a"], p["b"])})
    with httpx.Client(base_url=args.url, timeout=60) as client:
        client.post("/api/embed", json={"model": args.model, "input": ["warm up"]})
        vectors: dict[str, tuple[float, ...]] = {}
        times: list[float] = []
        for text in texts:  # one call per text: what the gateway does for one prompt
            t0 = time.perf_counter()
            r = client.post("/api/embed", json={"model": args.model, "input": [text]})
            r.raise_for_status()
            times.append((time.perf_counter() - t0) * 1000)
            vectors[text] = unit(r.json()["embeddings"][0])
    rows = []
    for p in pairs:
        sim = cosine(vectors[p["a"]], vectors[p["b"]])
        guarded = not guards_agree(guard_signature(p["a"]), guard_signature(p["b"]))
        rows.append({**p, "sim": round(sim, 4), "guarded": guarded})
    result = {"model": args.model, "texts": len(texts), "embed_ms_median": round(statistics.median(times), 1),
              "embed_ms_p95": round(sorted(times)[int(len(times) * 0.95) - 1], 1), "pairs": rows, "table": {}}
    for lang in ("pt", "en"):
        for th in THRESHOLDS:
            para = [r for r in rows if r["lang"] == lang and r["kind"] == "paraphrase"]
            diff = [r for r in rows if r["lang"] == lang and r["kind"] == "near_different"]
            result["table"][f"{lang}@{th}"] = {
                "hits": sum(r["sim"] >= th for r in para), "of_para": len(para),
                "wrong_raw": sum(r["sim"] >= th for r in diff),
                "wrong_guarded": sum(r["sim"] >= th and not r["guarded"] for r in diff), "of_diff": len(diff),
            }
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=1))
        return 0
    print(f"model {args.model}; {len(texts)} texts; embedding median {result['embed_ms_median']} ms, "
          f"p95 {result['embed_ms_p95']} ms\n")
    print("| limiar | pt acertos | pt errados (sem trava) | pt errados (com trava) | en acertos | en errados (sem trava) "
          "| en errados (com trava) |\n|---|---|---|---|---|---|---|")
    for th in THRESHOLDS:
        a, b = result["table"][f"pt@{th}"], result["table"][f"en@{th}"]
        print(f"| {th:.2f} | {a['hits']}/{a['of_para']} | {a['wrong_raw']}/{a['of_diff']} | {a['wrong_guarded']}/{a['of_diff']} "
              f"| {b['hits']}/{b['of_para']} | {b['wrong_raw']}/{b['of_diff']} | {b['wrong_guarded']}/{b['of_diff']} |")
    print("\nPares quase iguais que passam o limiar mesmo com as travas (pior casos):")
    worst = sorted((r for r in rows if r["kind"] == "near_different" and not r["guarded"]), key=lambda r: -r["sim"])[:12]
    for r in worst:
        print(f"- {r['lang']} {r['sim']:.3f}: {r['a']} / {r['b']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
