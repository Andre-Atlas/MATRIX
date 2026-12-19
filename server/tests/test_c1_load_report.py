"""C1 (ciclo 7): the pure parts of `scripts/load_gateway_otlp.py` (percentiles, summary, smoke gate, report).

The load run itself is the CI smoke step; here only what decides its numbers and its verdict.
"""

import importlib.util
import sys
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "load_gateway_otlp", Path(__file__).resolve().parents[2] / "scripts" / "load_gateway_otlp.py"
)
assert SPEC is not None and SPEC.loader is not None
load = importlib.util.module_from_spec(SPEC)
sys.modules["load_gateway_otlp"] = load  # dataclasses resolve annotations through the module
SPEC.loader.exec_module(load)


def test_percentile_is_nearest_rank():
    values = [float(v) for v in range(1, 101)]  # 1..100
    assert load.percentile(values, 50) == 50.0
    assert load.percentile(values, 95) == 95.0
    assert load.percentile(values, 99) == 99.0
    assert load.percentile(values, 100) == 100.0
    assert load.percentile(values, 0) == 1.0
    assert load.percentile([7.0], 99) == 7.0
    assert load.percentile([], 50) == 0.0
    # small samples round the rank up: p99 of 10 values is the largest, never an interpolated value
    assert load.percentile([float(v) for v in range(10)], 99) == 9.0


def _samples(latencies, **kw):
    s = load.Samples(latencies_ms=list(latencies))
    for k, v in kw.items():
        setattr(s, k, v)
    return s


def test_summarize_counts_rate_percentiles_and_extras():
    s = _samples([10.0, 20.0, 30.0, 40.0], cache={"HIT": 3, "MISS": 1}, spans=40, first_byte_ms=[1.0, 2.0])
    s.error("http-503")
    row = load.summarize("chat-hit", 8, 2.0, s)
    assert row["requests"] == 4 and row["errors"] == 1 and row["error_kinds"] == {"http-503": 1}
    assert row["rps"] == 2.0
    assert (row["p50_ms"], row["p99_ms"], row["max_ms"]) == (20.0, 40.0, 40.0)
    assert row["cache_hit_rate"] == 0.75
    assert row["spans_per_s"] == 20.0
    assert row["ttfb_p50_ms"] == 1.0
    assert row["concurrency"] == 8


def test_summarize_with_nothing_measured():
    row = load.summarize("otlp", 4, 0.0, load.Samples())
    assert row["requests"] == 0 and row["rps"] == 0.0 and row["p99_ms"] == 0.0


def _row(scenario, **kw):
    base = {"scenario": scenario, "concurrency": 4, "requests": 10, "errors": 0, "error_kinds": {}}
    base.update(kw)
    return base


def test_smoke_passes_clean_rows():
    rows = [
        _row("chat-miss", cache={"MISS": 10}, cache_hit_rate=0.0),
        _row("chat-hit", cache={"HIT": 10}, cache_hit_rate=1.0),
        _row("stream"),
        _row("otlp"),
    ]
    assert load.smoke_failures(rows) == []


def test_smoke_fails_on_errors_empty_scenarios_and_cache_mistakes():
    problems = load.smoke_failures(
        [
            _row("otlp", errors=2, error_kinds={"http-503": 2}),
            _row("stream", requests=0),
            _row("chat-hit", cache={"HIT": 5, "MISS": 5}, cache_hit_rate=0.5),
            _row("chat-miss", cache={"HIT": 1, "MISS": 9}, cache_hit_rate=0.1),
        ]
    )
    assert len(problems) == 4
    assert any("otlp@4" in p and "http-503" in p for p in problems)
    assert any("stream@4: no successful request" in p for p in problems)
    assert any("chat-hit@4: cache hit rate 0.5" in p for p in problems)
    assert any("chat-miss@4: 1 cache hit" in p for p in problems)


def test_markdown_report_has_every_row_and_the_declared_setup():
    meta = {
        "database": "postgresql",
        "span_store": "clickhouse",
        "cpus": 4,
        "python": "3.13",
        "duration_s": 15,
        "warmup_s": 2,
        "otlp_spans": 10,
    }
    rows = [
        load.summarize("chat-miss", 1, 1.0, _samples([5.0], cache={"MISS": 1})),
        load.summarize("stream", 16, 1.0, _samples([5.0], first_byte_ms=[2.0])),
        load.summarize("otlp", 64, 1.0, _samples([5.0], spans=10)),
    ]
    md = load.render_markdown(meta, rows)
    assert "`postgresql`" in md and "`clickhouse`" in md and "15 s per scenario" in md
    assert "| chat-miss | 1 |" in md and "| stream | 16 |" in md and "| otlp | 64 |" in md
    assert "TTFB p50 2.0" in md and "10.0 spans/s" in md


def test_smoke_bounds_the_otlp_p50_only_when_asked():
    rows = [_row("otlp", p50_ms=6.0), _row("chat-miss", cache={"MISS": 10}, cache_hit_rate=0.0, p50_ms=90.0)]
    assert load.smoke_failures(rows) == []
    assert load.smoke_failures(rows, max_otlp_p50_ms=20) == []  # only otlp rows are bounded
    problems = load.smoke_failures(rows, max_otlp_p50_ms=5)
    assert len(problems) == 1 and problems[0].startswith("otlp@4: p50")


def test_markdown_report_names_the_ingestion_mode():
    meta = {
        "database": "postgresql",
        "span_store": "clickhouse",
        "cpus": 4,
        "python": "3.13",
        "duration_s": 15,
        "warmup_s": 2,
        "otlp_spans": 10,
        "otlp_ingest_mode": "queued",
    }
    assert "ingestion `queued`" in load.render_markdown(meta, [])
