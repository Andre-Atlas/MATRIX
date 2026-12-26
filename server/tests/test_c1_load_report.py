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


# --- R2 of ciclo 8 (AND-130): n beside the percentiles (C1-01) and throughput by end time (C1-02) ---------------

_META = {"database": "sqlite", "span_store": "memory", "cpus": 2, "python": "3.13", "duration_s": 20,
         "warmup_s": 2, "otlp_spans": 10}


def test_markdown_report_shows_n_and_warns_when_the_tail_has_few_samples():
    """C1-01: p95 and p99 of Ollama came from 13 to 15 samples, and the table did not show it."""
    few = load.summarize("chat-miss", 1, 20.0, _samples([float(v) for v in range(15)], cache={"MISS": 15}))
    many = load.summarize("otlp", 4, 1.0, _samples([1.0] * 200, spans=2000))
    assert few["tail_low_n"] is True and many["tail_low_n"] is False
    md = load.render_markdown(_META, [few, many])
    assert "| Req/s | n |" in md
    assert "| chat-miss | 1 | 0.8 | 15 |" in md and "| otlp | 4 | 200.0 | 200 |" in md
    assert md.count("p95/p99 de n < 100") == 1  # only the row with few samples
    assert "Aviso: nas linhas com n < 100" in md
    assert "Aviso" not in load.render_markdown(_META, [many])


def test_a_request_counts_by_the_time_it_ended():
    s = load.Samples(window_end=10.0)
    assert not s.counts(5.0)  # the window has not opened (warm-up)
    s.window_start = 2.0
    assert s.counts(2.0) and s.counts(7.5) and s.counts(10.0)
    assert not s.counts(1.9) and not s.counts(10.1)


def test_throughput_counts_requests_by_end_time_when_latency_outlasts_the_warm_up():
    """C1-02: with each request taking 0.25 s and 0.4 s of warm-up, one client ends a request at 0.5, 0.75, 1.0 and
    1.25 s inside the 1 s window (0.4 to 1.4 s): 4 req/s. Counting by start time dropped the request that started
    in the warm-up and stretched the window to the last answer (1.5 s): 4 requests over 1.1 s, 3.6 req/s."""
    import asyncio

    import httpx

    async def slow(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0.25)
        return httpx.Response(200, json={}, headers={"x-matrix-cache": "MISS"})

    row = asyncio.run(
        load.run_scenario("http://load.test", {}, "chat-miss", 1, 0.4, 1.0, transport=httpx.MockTransport(slow))
    )
    assert row["requests"] == 4
    assert row["rps"] == 4.0
    assert row["cache"] == {"MISS": 4}


def test_a_request_that_fails_after_the_window_closes_is_still_an_error():
    """Z1 of ciclo 8, R2-01: one of two clients hangs until its timeout, after the window. The smoke must fail."""
    import asyncio

    import httpx

    calls = 0

    async def one_hangs(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            await asyncio.sleep(0.6)
            raise httpx.ReadTimeout("stuck", request=request)
        await asyncio.sleep(0.02)
        return httpx.Response(200, json={}, headers={"x-matrix-cache": "MISS"})

    row = asyncio.run(
        load.run_scenario("http://load.test", {}, "chat-miss", 2, 0.1, 0.3, transport=httpx.MockTransport(one_hangs))
    )
    assert row["requests"] > 0
    assert row["error_kinds"] == {"ReadTimeout": 1}
    assert load.smoke_failures([row])


def test_each_simulated_client_keeps_one_connection_of_its_own():
    """With one httpx pool shared by 64 clients, the generator scanned every idle connection on each request and, once
    the gateway got faster, held calls for seconds that the server had answered in milliseconds (2026-12-26)."""
    import asyncio

    served: list[int] = []  # requests answered on each connection

    async def answer(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        me = len(served)
        served.append(0)
        try:
            while True:
                head = (await reader.readuntil(b"\r\n\r\n")).lower()
                await reader.readexactly(int(head.split(b"content-length: ")[1].split(b"\r\n")[0]))
                served[me] += 1
                writer.write(b"HTTP/1.1 200 OK\r\ncontent-type: application/json\r\ncontent-length: 2\r\n\r\n{}")
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionResetError):
            writer.close()

    async def run() -> dict:
        async with await asyncio.start_server(answer, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            return await load.run_scenario(f"http://127.0.0.1:{port}", {}, "chat-miss", 8, 0.1, 0.5)

    row = asyncio.run(run())
    assert row["errors"] == 0 and row["requests"] > 0
    assert len(served) == 8 and min(served) > 1
