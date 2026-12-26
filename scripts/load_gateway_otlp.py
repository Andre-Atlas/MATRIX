"""Load test of the gateway and of OTLP ingestion over real HTTP (C1, ciclo 7).

The API runs in a child process (uvicorn, one process, like `matrix-api`) with the gateway's mock
provider (`simulated_latency_ms=0`, no network; `--provider/--model` pick another one, for the V1 round
with a local model on the Mac), so the numbers are MATRIX's own cost: auth, rate
limits, cache, request log, span decoding and storage. The load comes from this process: `concurrency`
clients in a closed loop (each sends its next request as soon as the last one answers) for `duration`
seconds per scenario, after a short warm-up that is not counted.

Scenarios:
    chat-miss  : `POST /api/v1/gateway/chat/completions`, a new prompt each time (cache miss)
    chat-hit   : the same prompt every time (exact cache hit after the first request)
    stream     : `stream: true`, a new prompt each time; latency to the end of the stream and to the
                 first chunk (TTFB)
    otlp       : `POST /v1/traces`, protobuf, a batch of OTLP_SPANS spans with new trace ids each time
                 (in the ingestion mode of `MATRIX_OTLP_INGEST_MODE`: sync by default, or queued)

A request counts in the scenario's window when it ends inside it (R2 of ciclo 8, C1-02): requests that started
during the warm-up and end after it count, those still running when the window closes do not, and requests/s is
the count over the window's length. Counting by start time used to drop the first ones and stretch the window to
the last answer, which undercounted when a request takes longer than the warm-up (a local model). A failed request
is an error of the scenario whenever it ends after the window opens, also past its end.

Report: requests/s, n (requests measured), p50/p95/p99 and errors per scenario and concurrency, as Markdown on
stdout and,
with --json, as JSON. `--smoke` is the short CI run (a few seconds per scenario) that fails on any
error, on a cache-hit rate under 90 % in chat-hit, or on a scenario with no request.

    uv run --project server python scripts/load_gateway_otlp.py --concurrency 1,16 --duration 20
    uv run --project server python scripts/load_gateway_otlp.py --smoke

The database and span store come from the usual settings (`MATRIX_DATABASE_URL`, `MATRIX_SPAN_STORE`,
`MATRIX_CLICKHOUSE_URL`, `MATRIX_CLICKHOUSE_DATABASE`); with no database URL a temporary SQLite file is
used. Only for a throwaway database: the run creates a project and leaves its rows there. The server
listens on 127.0.0.1 only; nothing leaves the machine.

Cloud numbers compare cycles with each other; they are not absolute figures for a real install.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import signal
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SCENARIOS = ("chat-miss", "chat-hit", "stream", "otlp")
CHAT_ROUTE = "/api/v1/gateway/chat/completions"
OTLP_ROUTE = "/v1/traces"
OTLP_SPANS = int(os.environ.get("LOAD_OTLP_SPANS", "10"))
CHAT_PROVIDER = "mock"
CHAT_MODEL = "gpt-4o-mini"
SMOKE_DURATION = 3.0
SMOKE_WARMUP = 0.5
SMOKE_CONCURRENCY = (4,)
MIN_HIT_RATE = 0.9
# Below this many measured requests p95 and p99 are a handful of the slowest answers, not a tail: the report says so
# (R2 of ciclo 8, C1-01: 13 to 15 samples per Ollama row on the Mac).
MIN_TAIL_SAMPLES = 100
SERVER_START_TIMEOUT = 60.0


# --------------------------------------------------------------------------------------------------
# Statistics and report (pure; covered by server/tests/test_c1_load_report.py)


def percentile(sorted_values: list[float], q: float) -> float:
    """Nearest-rank percentile of an ascending list (q in 0..100); 0.0 for an empty list."""
    if not sorted_values:
        return 0.0
    if q <= 0:
        return sorted_values[0]
    rank = -(-q * len(sorted_values) // 100)  # ceil(q/100 * n)
    return sorted_values[min(int(rank), len(sorted_values)) - 1]


@dataclass
class Samples:
    latencies_ms: list[float] = field(default_factory=list)
    first_byte_ms: list[float] = field(default_factory=list)
    errors: dict[str, int] = field(default_factory=dict)
    cache: dict[str, int] = field(default_factory=dict)
    spans: int = 0
    # The measured window, by `time.perf_counter()`: a request counts when it ends inside it (C1-02).
    window_start: float | None = None
    window_end: float = float("inf")

    def error(self, kind: str) -> None:
        self.errors[kind] = self.errors.get(kind, 0) + 1

    def counts(self, ended_at: float) -> bool:
        """Whether a request that ended at `ended_at` is measured: inside the window, never before it opens."""
        return self.window_start is not None and self.window_start <= ended_at <= self.window_end

    def counts_error(self, ended_at: float) -> bool:
        """Whether a request that failed at `ended_at` is an error of the scenario: any failure after the window opens,
        also past its end. A request that hangs until the client's timeout ends after the window; leaving it out let
        `--smoke` pass with part of the clients stuck (Z1 of ciclo 8, R2-01)."""
        return self.window_start is not None and ended_at >= self.window_start


def summarize(scenario: str, concurrency: int, seconds: float, samples: Samples) -> dict[str, Any]:
    lat = sorted(samples.latencies_ms)
    ok = len(lat)
    row: dict[str, Any] = {
        "scenario": scenario,
        "concurrency": concurrency,
        "seconds": round(seconds, 2),
        "requests": ok,
        "errors": sum(samples.errors.values()),
        "error_kinds": dict(sorted(samples.errors.items())),
        "rps": round(ok / seconds, 1) if seconds > 0 else 0.0,
        "tail_low_n": ok < MIN_TAIL_SAMPLES,
        "p50_ms": round(percentile(lat, 50), 2),
        "p95_ms": round(percentile(lat, 95), 2),
        "p99_ms": round(percentile(lat, 99), 2),
        "max_ms": round(lat[-1], 2) if lat else 0.0,
    }
    if samples.first_byte_ms:
        fb = sorted(samples.first_byte_ms)
        row["ttfb_p50_ms"] = round(percentile(fb, 50), 2)
        row["ttfb_p99_ms"] = round(percentile(fb, 99), 2)
    if samples.cache:
        total = sum(samples.cache.values())
        row["cache"] = dict(sorted(samples.cache.items()))
        row["cache_hit_rate"] = round(samples.cache.get("HIT", 0) / total, 3) if total else 0.0
    if samples.spans:
        row["spans_per_s"] = round(samples.spans / seconds, 1) if seconds > 0 else 0.0
    return row


def smoke_failures(rows: list[dict[str, Any]], max_otlp_p50_ms: float | None = None) -> list[str]:
    """Why a smoke run fails (empty when it passes). `max_otlp_p50_ms` also bounds the p50 of the otlp rows
    (O1: the queued ingestion mode in CI)."""
    problems: list[str] = []
    for row in rows:
        name = f"{row['scenario']}@{row['concurrency']}"
        if max_otlp_p50_ms is not None and row["scenario"] == "otlp" and row["p50_ms"] > max_otlp_p50_ms:
            problems.append(f"{name}: p50 {row['p50_ms']} ms > {max_otlp_p50_ms} ms")
        if row["requests"] == 0:
            problems.append(f"{name}: no successful request")
        if row["errors"]:
            problems.append(f"{name}: {row['errors']} error(s) {row['error_kinds']}")
        if row["scenario"] == "chat-hit" and row.get("cache_hit_rate", 0.0) < MIN_HIT_RATE:
            problems.append(f"{name}: cache hit rate {row.get('cache_hit_rate', 0.0)} < {MIN_HIT_RATE}")
        if row["scenario"] == "chat-miss" and row.get("cache", {}).get("HIT", 0):
            problems.append(f"{name}: {row['cache']['HIT']} cache hit(s) in the miss scenario")
    return problems


def render_markdown(meta: dict[str, Any], rows: list[dict[str, Any]]) -> str:
    lines = [
        (
            f"backend `{meta['database']}` · spans `{meta['span_store']}` · {meta['cpus']} CPUs · "
            f"Python {meta['python']} · {meta['duration_s']} s per scenario after {meta['warmup_s']} s of warm-up · "
            f"OTLP batch of {meta['otlp_spans']} spans, ingestion `{meta.get('otlp_ingest_mode', 'sync')}`"
        ),
        "",
        "| Cenário | Concorrência | Req/s | n | p50 (ms) | p95 (ms) | p99 (ms) | Máx (ms) | Erros | Observação |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    low_n = False
    for r in rows:
        note = []
        if r["requests"] < MIN_TAIL_SAMPLES:
            low_n = True
            note.append(f"p95/p99 de n < {MIN_TAIL_SAMPLES}")
        if "cache_hit_rate" in r:
            note.append(f"hit {r['cache_hit_rate']:.0%}")
        if "ttfb_p50_ms" in r:
            note.append(f"TTFB p50 {r['ttfb_p50_ms']} / p99 {r['ttfb_p99_ms']} ms")
        if "spans_per_s" in r:
            note.append(f"{r['spans_per_s']} spans/s")
        lines.append(
            f"| {r['scenario']} | {r['concurrency']} | {r['rps']} | {r['requests']} | {r['p50_ms']} | {r['p95_ms']} | "
            f"{r['p99_ms']} | {r['max_ms']} | {r['errors']} | {'; '.join(note)} |"
        )
    if low_n:
        lines += [
            "",
            f"Aviso: nas linhas com n < {MIN_TAIL_SAMPLES} requisições medidas, p95 e p99 são as poucas respostas mais "
            "lentas (com n = 15, o p95 já é a segunda maior), não uma cauda. Para comparar caudas, aumente `--duration`.",
        ]
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------------------------------
# Server (child process)


def _otlp_body(spans: int) -> bytes:
    from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
    from opentelemetry.proto.common.v1.common_pb2 import AnyValue, InstrumentationScope, KeyValue
    from opentelemetry.proto.resource.v1.resource_pb2 import Resource
    from opentelemetry.proto.trace.v1.trace_pb2 import ResourceSpans, ScopeSpans, Span

    def kv(key: str, value: Any) -> KeyValue:
        if isinstance(value, int):
            return KeyValue(key=key, value=AnyValue(int_value=value))
        return KeyValue(key=key, value=AnyValue(string_value=str(value)))

    trace_id = uuid.uuid4().bytes
    now = time.time_ns()
    root_id = os.urandom(8)
    out: list[Span] = []
    for i in range(spans):
        span_id = root_id if i == 0 else os.urandom(8)
        out.append(
            Span(
                trace_id=trace_id,
                span_id=span_id,
                parent_span_id=b"" if i == 0 else root_id,
                name="agent" if i == 0 else f"llm {i}",
                kind=Span.SPAN_KIND_INTERNAL if i == 0 else Span.SPAN_KIND_CLIENT,
                start_time_unix_nano=now + i * 1_000_000,
                end_time_unix_nano=now + (i + 1) * 1_000_000,
                attributes=[
                    kv("openinference.span.kind", "AGENT" if i == 0 else "LLM"),
                    kv("llm.model_name", "gpt-4o-mini"),
                    kv("llm.token_count.prompt", 120),
                    kv("llm.token_count.completion", 40),
                    kv("input.value", f"question {i} " + "lorem ipsum " * 20),
                    kv("output.value", f"answer {i} " + "dolor sit amet " * 10),
                ],
            )
        )
    request = ExportTraceServiceRequest(
        resource_spans=[
            ResourceSpans(
                resource=Resource(attributes=[kv("service.name", "load-c1")]),
                scope_spans=[ScopeSpans(scope=InstrumentationScope(name="load-c1", version="1"), spans=out)],
            )
        ]
    )
    return request.SerializeToString()


def serve(port: int, ready_file: Path) -> int:
    import uvicorn

    from matrix_server.app import create_app
    from matrix_server.auth import create_project
    from matrix_server.config import Settings
    from matrix_server.gateway.router import MockProvider

    tmp = None
    if not os.environ.get("MATRIX_DATABASE_URL"):
        tmp = tempfile.TemporaryDirectory()
        os.environ["MATRIX_DATABASE_URL"] = f"sqlite:///{tmp.name}/load_c1.db"
    settings = Settings()
    app = create_app(settings)
    gw = app.state.gateway_router
    gw.bind_session_factory(app.state.session_factory)
    gw.register_provider(MockProvider(name="mock", simulated_latency_ms=0))
    with app.state.session_factory() as db:
        project, write_key = create_project(db, f"load-c1-{uuid.uuid4().hex[:8]}")
        db.commit()
        pid = project.id
    # The load measures the request path, not the limiter's refusals: limits far above what the run sends.
    gw.rate_limiter.set_project_limits(pid, rpm=10**7, tpm=10**10)
    meta = {
        "project_id": pid,
        "write_key": write_key,
        "database": app.state.db_engine.dialect.name,
        "span_store": settings.span_store,
        "otlp_ingest_mode": settings.otlp_ingest_mode,
    }
    tmp_ready = ready_file.with_suffix(".tmp")
    tmp_ready.write_text(json.dumps(meta))
    tmp_ready.replace(ready_file)  # atomic: the parent never reads a half-written file
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", access_log=False)
    try:
        uvicorn.Server(config).run()
    except KeyboardInterrupt:  # newer uvicorn re-raises the captured signal after a graceful shutdown
        pass
    if tmp is not None:
        tmp.cleanup()
    return 0


def _scrape_trace_spans(base: str) -> dict[str, float]:
    """`matrix_gateway_trace_spans_total` by outcome, read from the server's /metrics (only with MATRIX_METRICS_TOKEN
    set, which turns the endpoint on); the trace thread is given a moment to drain first."""
    import re
    import time

    import httpx

    token = os.environ.get("MATRIX_METRICS_TOKEN")
    if not token:
        return {}
    time.sleep(3.0)
    try:
        text = httpx.get(f"{base}/metrics", headers={"Authorization": f"Bearer {token}"}, timeout=10).text
    except httpx.HTTPError:
        return {}
    out: dict[str, float] = {}
    for m in re.finditer(r'^matrix_gateway_trace_spans_total\{[^}]*outcome="([^"]+)"[^}]*\} ([0-9.e+-]+)$', text, re.MULTILINE):
        out[m.group(1)] = out.get(m.group(1), 0.0) + float(m.group(2))
    return out


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_server() -> tuple[subprocess.Popen, str, dict[str, Any], tempfile.TemporaryDirectory]:
    import httpx

    port = _free_port()
    work = tempfile.TemporaryDirectory()
    ready = Path(work.name) / "ready.json"
    proc = subprocess.Popen(
        [
            sys.executable,
            os.path.abspath(__file__),
            "--serve",
            "--port",
            str(port),
            "--ready-file",
            str(ready),
        ],
        env=os.environ.copy(),
    )
    base = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + SERVER_START_TIMEOUT
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise SystemExit(f"server exited early with code {proc.returncode}")
        if ready.exists():
            try:
                if httpx.get(f"{base}/health", timeout=1.0).status_code == 200:
                    return proc, base, json.loads(ready.read_text()), work
            except httpx.HTTPError:
                pass
        time.sleep(0.2)
    proc.kill()
    raise SystemExit("server did not start in time")


def stop_server(proc: subprocess.Popen) -> None:
    proc.send_signal(signal.SIGINT)  # uvicorn's graceful shutdown
    try:
        proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


# --------------------------------------------------------------------------------------------------
# Load generator


async def one_request(client, scenario: str, headers: dict[str, str], samples: Samples | None) -> None:
    payload = _otlp_body(OTLP_SPANS) if scenario == "otlp" else b""  # built outside the timed part
    first_byte_ms: float | None = None
    cache_status: str | None = None
    started = time.perf_counter()
    try:
        if scenario == "otlp":
            resp = await client.post(
                OTLP_ROUTE,
                content=payload,
                headers={**headers, "content-type": "application/x-protobuf"},
            )
            ok = resp.status_code == 200
        elif scenario == "stream":
            body = {
                "model": CHAT_MODEL,
                "provider": CHAT_PROVIDER,
                "stream": True,
                "messages": [{"role": "user", "content": f"stream {uuid.uuid4()}"}],
            }
            first: float | None = None
            done = False
            async with client.stream("POST", CHAT_ROUTE, json=body, headers=headers) as resp:
                ok = resp.status_code == 200
                async for line in resp.aiter_lines():
                    if first is None and line.startswith("data:"):
                        first = time.perf_counter()
                    if line.strip() == "data: [DONE]":
                        done = True
            if ok and not done:
                if samples is not None and samples.counts_error(time.perf_counter()):
                    samples.error("stream-without-done")
                return
            if ok and first is not None:
                first_byte_ms = (first - started) * 1000.0
        else:
            content = "always the same prompt" if scenario == "chat-hit" else f"miss {uuid.uuid4()}"
            body = {
                "model": CHAT_MODEL,
                "provider": CHAT_PROVIDER,
                "messages": [{"role": "user", "content": content}],
            }
            resp = await client.post(CHAT_ROUTE, json=body, headers=headers)
            ok = resp.status_code == 200
            if ok:
                cache_status = resp.headers.get("x-matrix-cache", "?")
    except Exception as exc:  # noqa: BLE001 - counted, the run goes on
        if samples is not None and samples.counts_error(time.perf_counter()):
            samples.error(type(exc).__name__)
        return
    ended = time.perf_counter()
    elapsed_ms = (ended - started) * 1000.0
    if samples is None:
        return
    if not ok:
        if samples.counts_error(ended):
            samples.error(f"http-{resp.status_code}")
        return
    if not samples.counts(ended):  # counted by the time it ended (C1-02)
        return
    samples.latencies_ms.append(elapsed_ms)
    if first_byte_ms is not None:
        samples.first_byte_ms.append(first_byte_ms)
    if cache_status is not None:
        samples.cache[cache_status] = samples.cache.get(cache_status, 0) + 1
    if scenario == "otlp":
        samples.spans += OTLP_SPANS


async def run_scenario(
    base: str,
    headers: dict[str, str],
    scenario: str,
    concurrency: int,
    warmup: float,
    duration: float,
    transport: Any = None,
) -> dict[str, Any]:
    """`concurrency` closed-loop clients for `warmup + duration` seconds; the requests that end in the last
    `duration` seconds are measured, and requests/s is their count over `duration` (C1-02). `transport` is for tests."""
    import httpx

    # One client, and so one connection, per simulated client. With a pool shared by all of them, httpx looks at every
    # idle connection on each request: once the server got faster, the generator spent its time there and held calls
    # for seconds that the server had answered in milliseconds (measured with 64 clients, 2026-12-26).
    limits = httpx.Limits(max_connections=1, max_keepalive_connections=1)
    ssl_context = httpx.create_ssl_context()  # built once: it takes longer than a request
    started = time.perf_counter()
    samples = Samples(window_end=started + warmup + duration)

    async def worker() -> None:
        async with httpx.AsyncClient(
            base_url=base, limits=limits, timeout=30.0, transport=transport, verify=ssl_context
        ) as client:
            while time.perf_counter() < samples.window_end:
                await one_request(client, scenario, headers, samples)

    tasks = [asyncio.create_task(worker()) for _ in range(concurrency)]
    await asyncio.sleep(max(0.0, started + warmup - time.perf_counter()))
    samples.window_start = time.perf_counter()
    await asyncio.gather(*tasks)
    seconds = samples.window_end - samples.window_start
    return summarize(scenario, concurrency, seconds, samples)


def _git_commit() -> str:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            check=False,
            capture_output=True,
            text=True,
            cwd=os.path.dirname(os.path.abspath(__file__)),
            timeout=5,
        )
        return out.stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def main(argv: list[str] | None = None) -> int:
    global CHAT_PROVIDER, CHAT_MODEL  # one run, one provider/model; read by one_request
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--serve", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--port", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--ready-file", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--smoke", action="store_true", help="short CI run; fails on any error")
    parser.add_argument("--concurrency", default=None, help="comma-separated levels (default 1,16)")
    parser.add_argument(
        "--duration", type=float, default=None, help="measured seconds per scenario (default 15)"
    )
    parser.add_argument(
        "--warmup", type=float, default=None, help="unmeasured seconds per scenario (default 2)"
    )
    parser.add_argument("--scenarios", default=",".join(SCENARIOS), help=f"subset of {','.join(SCENARIOS)}")
    parser.add_argument("--json", type=Path, help="also write the report as JSON here")
    parser.add_argument(
        "--max-otlp-p50-ms",
        type=float,
        default=None,
        help="with --smoke, also fail when an otlp row has a p50 above this (O1: queued ingestion)",
    )
    parser.add_argument(
        "--provider",
        default=CHAT_PROVIDER,
        help="gateway provider for the chat scenarios (default mock; V1 on the Mac: a local model provider)",
    )
    parser.add_argument(
        "--model", default=CHAT_MODEL, help=f"model for the chat scenarios (default {CHAT_MODEL})"
    )
    args = parser.parse_args(argv)
    CHAT_PROVIDER, CHAT_MODEL = args.provider, args.model

    if args.serve:
        return serve(args.port, args.ready_file)

    scenarios = [s for s in args.scenarios.split(",") if s]
    unknown = [s for s in scenarios if s not in SCENARIOS]
    if unknown:
        parser.error(f"unknown scenario(s): {', '.join(unknown)}")
    if args.smoke:
        levels = (
            [int(c) for c in args.concurrency.split(",")] if args.concurrency else list(SMOKE_CONCURRENCY)
        )
        duration = args.duration if args.duration is not None else SMOKE_DURATION
        warmup = args.warmup if args.warmup is not None else SMOKE_WARMUP
    else:
        levels = [int(c) for c in (args.concurrency or "1,16").split(",")]
        duration = args.duration if args.duration is not None else 15.0
        warmup = args.warmup if args.warmup is not None else 2.0

    proc, base, server, work = start_server()
    trace_spans: dict[str, float] = {}
    try:
        headers = {"Authorization": f"Bearer {server['write_key']}", "X-Matrix-Project": server["project_id"]}
        rows: list[dict[str, Any]] = []
        for scenario in scenarios:
            for level in levels:
                row = asyncio.run(run_scenario(base, headers, scenario, level, warmup, duration))
                rows.append(row)
                print(
                    f"{scenario:<10} c={level:<4} {row['rps']:>8} req/s  p50 {row['p50_ms']:>8} ms  "
                    f"p99 {row['p99_ms']:>8} ms  errors {row['errors']}",
                    file=sys.stderr,
                    flush=True,
                )
        trace_spans = _scrape_trace_spans(base)
        if trace_spans:
            print(f"matrix_gateway_trace_spans_total {trace_spans}", file=sys.stderr, flush=True)
    finally:
        stop_server(proc)
        work.cleanup()

    meta = {
        "trace_spans_total": trace_spans,
        "commit": _git_commit(),
        "database": server["database"],
        "span_store": server["span_store"],
        "cpus": os.cpu_count(),
        "python": platform.python_version(),
        "duration_s": duration,
        "warmup_s": warmup,
        "otlp_spans": OTLP_SPANS,
        "otlp_ingest_mode": server.get("otlp_ingest_mode", "sync"),
        "provider": "mock (simulated_latency_ms=0)" if CHAT_PROVIDER == "mock" else CHAT_PROVIDER,
        "model": CHAT_MODEL,
        "server": "uvicorn, 1 process, 127.0.0.1",
        "load": "closed loop, httpx.AsyncClient, one connection per client",
    }
    print(render_markdown(meta, rows))
    if args.json:
        args.json.write_text(json.dumps({"meta": meta, "rows": rows}, indent=2) + "\n")
    if args.smoke:
        problems = smoke_failures(rows, args.max_otlp_p50_ms)
        for problem in problems:
            print(f"SMOKE FAIL {problem}", file=sys.stderr)
        if problems:
            return 1
        print("smoke OK", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
