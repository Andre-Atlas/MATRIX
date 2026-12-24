"""Prometheus metrics of the platform itself (M1, ciclo 7).

A small registry of counters, gauges and histograms written out in the Prometheus text format (0.0.4), with
no new dependency. The API and the worker each serve their own `/metrics` (`metrics_http`); both are off
without `MATRIX_METRICS_TOKEN`. The names, labels and meaning of every metric are listed in
`docs/metrics.md`, and a test keeps that list and this module in step.

Labels stay low-cardinality by construction (decision 2 of the cycle 7 plan): a metric refuses label names
that would carry a project, a key, a user, a model name or a raw path (`FORBIDDEN_LABELS`), every label
value the code passes comes from a fixed set (`bounded`), and a metric keeps at most `MAX_SERIES` label
sets; past that, new ones are counted under the value `other` for every label.
"""

from __future__ import annotations

import math
import re
import threading
import time
from collections.abc import Callable, Iterable

CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"

# Seconds; requests and judge calls.
DEFAULT_BUCKETS: tuple[float, ...] = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0)
# Seconds; worker jobs run from under a second (online scoring) to an hour (benchmarks).
JOB_BUCKETS: tuple[float, ...] = (0.1, 0.5, 1.0, 5.0, 10.0, 30.0, 60.0, 300.0, 900.0, 1800.0, 3600.0)

# Label names a metric may never have: their values are per project, per user, per key or free text.
FORBIDDEN_LABELS = frozenset({
    "project", "project_id", "project_name", "key", "key_id", "api_key", "virtual_key", "user", "user_id",
    "email", "model", "model_name", "trace_id", "span_id", "job_id", "run_id", "path", "url", "query", "error",
})
# Label sets one metric keeps; past it every new set is folded into `other` (a guard, not a target).
MAX_SERIES = 2000
OVERFLOW = "other"

_NAME_RE = re.compile(r"^[a-zA-Z_:][a-zA-Z0-9_:]*$")
_LABEL_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")


def bounded(value: object, allowed: Iterable[str], default: str = OVERFLOW) -> str:
    """`value` when it is one of `allowed`, else `default`: the way every label value is chosen."""
    text = str(value) if value is not None else ""
    return text if text in allowed else default


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def _escape_help(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n")


def format_value(value: float) -> str:
    if math.isnan(value):
        return "NaN"
    if math.isinf(value):
        return "+Inf" if value > 0 else "-Inf"
    if float(value).is_integer() and abs(value) < 1e15:
        return str(int(value))
    return repr(float(value))


def labels_text(names: tuple[str, ...], values: tuple[str, ...], extra: tuple[tuple[str, str], ...] = ()) -> str:
    pairs = [*zip(names, values, strict=True), *extra]
    if not pairs:
        return ""
    return "{" + ",".join(f'{n}="{_escape(v)}"' for n, v in pairs) + "}"


class Metric:
    type = "untyped"

    # Labels kept as they are when the series cap folds a new label set into `other` (e.g. the HTTP status, so
    # a burst of odd requests can never hide a later 5xx).
    keep_on_overflow: tuple[str, ...] = ()

    def __init__(self, name: str, documentation: str, labelnames: tuple[str, ...] = ()) -> None:
        if not _NAME_RE.match(name):
            raise ValueError(f"invalid metric name {name!r}")
        for label in labelnames:
            if not _LABEL_RE.match(label) or label.startswith("__") or label == "le":
                raise ValueError(f"invalid label name {label!r} on {name}")
            if label in FORBIDDEN_LABELS:
                raise ValueError(f"label {label!r} on {name} would be high-cardinality or identifying")
        self.name = name
        self.documentation = documentation
        self.labelnames = tuple(labelnames)
        self._lock = threading.Lock()

    def _key(self, labels: dict[str, object], series: dict) -> tuple[str, ...]:
        if set(labels) != set(self.labelnames):
            raise ValueError(f"{self.name} takes labels {self.labelnames}, got {tuple(labels)}")
        key = tuple(str(labels[n]) for n in self.labelnames)
        if key not in series and len(series) >= MAX_SERIES:
            return tuple(v if n in self.keep_on_overflow else OVERFLOW for n, v in zip(self.labelnames, key, strict=True))
        return key

    def header(self) -> list[str]:
        return [f"# HELP {self.name} {_escape_help(self.documentation)}", f"# TYPE {self.name} {self.type}"]

    def render(self) -> list[str]:
        raise NotImplementedError


class Counter(Metric):
    type = "counter"

    def __init__(
        self, name: str, documentation: str, labelnames: tuple[str, ...] = (), keep_on_overflow: tuple[str, ...] = ()
    ) -> None:
        if not name.endswith("_total"):
            raise ValueError(f"counter {name!r} must end in _total")
        super().__init__(name, documentation, labelnames)
        self.keep_on_overflow = tuple(keep_on_overflow)
        self._values: dict[tuple[str, ...], float] = {}

    def inc(self, amount: float = 1.0, **labels: object) -> None:
        if amount < 0:
            raise ValueError("a counter only goes up")
        with self._lock:
            key = self._key(labels, self._values)
            self._values[key] = self._values.get(key, 0.0) + amount

    def value(self, **labels: object) -> float:
        with self._lock:
            return self._values.get(tuple(str(labels[n]) for n in self.labelnames), 0.0)

    def render(self) -> list[str]:
        with self._lock:
            items = sorted(self._values.items())
        return [*self.header(), *(f"{self.name}{labels_text(self.labelnames, k)} {format_value(v)}" for k, v in items)]


class Gauge(Metric):
    type = "gauge"

    def __init__(self, name: str, documentation: str, labelnames: tuple[str, ...] = ()) -> None:
        super().__init__(name, documentation, labelnames)
        self._values: dict[tuple[str, ...], float] = {}

    def set(self, value: float, **labels: object) -> None:
        with self._lock:
            self._values[self._key(labels, self._values)] = float(value)

    def inc(self, amount: float = 1.0, **labels: object) -> None:
        with self._lock:
            key = self._key(labels, self._values)
            self._values[key] = self._values.get(key, 0.0) + amount

    def dec(self, amount: float = 1.0, **labels: object) -> None:
        self.inc(-amount, **labels)

    def value(self, **labels: object) -> float:
        with self._lock:
            return self._values.get(tuple(str(labels[n]) for n in self.labelnames), 0.0)

    def render(self) -> list[str]:
        with self._lock:
            items = sorted(self._values.items())
        return [*self.header(), *(f"{self.name}{labels_text(self.labelnames, k)} {format_value(v)}" for k, v in items)]


class CallbackGauge(Metric):
    """A gauge read when `/metrics` is scraped: `collect()` returns `{label values tuple: value}`. A collect
    that fails leaves the gauge without samples for that scrape and is counted in
    `matrix_metrics_collector_errors_total` (the cause is never written out)."""

    type = "gauge"

    def __init__(
        self,
        name: str,
        documentation: str,
        labelnames: tuple[str, ...],
        collect: Callable[[], dict[tuple[str, ...], float]],
        collector: str,
    ) -> None:
        super().__init__(name, documentation, labelnames)
        self._collect = collect
        self.collector = collector

    def render(self) -> list[str]:
        try:
            samples = self._collect()
        except Exception:  # noqa: BLE001 - one broken collector must not take the whole scrape down
            COLLECTOR_ERRORS.inc(collector=self.collector)
            return self.header()
        lines = self.header()
        for key, value in sorted(samples.items())[:MAX_SERIES]:
            lines.append(f"{self.name}{labels_text(self.labelnames, tuple(key))} {format_value(value)}")
        return lines


class Histogram(Metric):
    type = "histogram"

    def __init__(
        self,
        name: str,
        documentation: str,
        labelnames: tuple[str, ...] = (),
        buckets: tuple[float, ...] = DEFAULT_BUCKETS,
    ) -> None:
        super().__init__(name, documentation, labelnames)
        if list(buckets) != sorted(buckets) or not buckets:
            raise ValueError("buckets must be sorted and not empty")
        self.buckets = tuple(float(b) for b in buckets if not math.isinf(b))
        # per label set: [count per bucket (non-cumulative, last is +Inf), sum]
        self._values: dict[tuple[str, ...], tuple[list[int], list[float]]] = {}

    def observe(self, value: float, **labels: object) -> None:
        value = float(value)
        if math.isnan(value):
            return
        with self._lock:
            key = self._key(labels, self._values)
            counts, total = self._values.setdefault(key, ([0] * (len(self.buckets) + 1), [0.0]))
            for i, bound in enumerate(self.buckets):
                if value <= bound:
                    counts[i] += 1
                    break
            else:
                counts[-1] += 1
            total[0] += value

    def count(self, **labels: object) -> int:
        with self._lock:
            entry = self._values.get(tuple(str(labels[n]) for n in self.labelnames))
            return sum(entry[0]) if entry else 0

    def render(self) -> list[str]:
        with self._lock:
            items = sorted((k, (list(c), s[0])) for k, (c, s) in self._values.items())
        lines = self.header()
        for key, (counts, total) in items:
            running = 0
            for bound, n in zip((*self.buckets, math.inf), counts, strict=True):
                running += n
                le = (("le", format_value(bound)),)
                lines.append(f"{self.name}_bucket{labels_text(self.labelnames, key, le)} {running}")
            lines.append(f"{self.name}_sum{labels_text(self.labelnames, key)} {format_value(total)}")
            lines.append(f"{self.name}_count{labels_text(self.labelnames, key)} {running}")
        return lines


class Registry:
    def __init__(self) -> None:
        self._metrics: dict[str, Metric] = {}
        self._lock = threading.Lock()

    def register(self, metric: Metric) -> Metric:
        with self._lock:
            if metric.name in self._metrics:
                raise ValueError(f"metric {metric.name} already registered")
            self._metrics[metric.name] = metric
        return metric

    def metrics(self) -> list[Metric]:
        with self._lock:
            return list(self._metrics.values())


def render(*sources: Registry | Iterable[Metric]) -> str:
    """The exposition of every metric of `sources`, in order, as one text body."""
    lines: list[str] = []
    for source in sources:
        for metric in source.metrics() if isinstance(source, Registry) else source:
            lines.extend(metric.render())
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- the platform's metrics
# COMMON: served by both processes (the gateway and the judge run wherever they are called). API: the HTTP
# layer. WORKER: the job slots. The job queue gauges are built per app (`metrics_http.job_queue_metrics`),
# since they read the database the app talks to.

COMMON = Registry()
API = Registry()
WORKER = Registry()

COLLECTOR_ERRORS = COMMON.register(Counter(
    "matrix_metrics_collector_errors_total",
    "Scrapes in which a collector read at scrape time (e.g. the job queue) failed; its gauges were left out.",
    ("collector",),
))
PROCESS_START = COMMON.register(Gauge(
    "matrix_process_start_time_seconds", "Start time of the process since the Unix epoch, in seconds.",
))
PROCESS_START.set(time.time())

# --- HTTP (API) ---
HTTP_METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"})
HTTP_REQUESTS = API.register(Counter(
    "matrix_http_requests_total",
    "HTTP requests answered by the API, by method, route template (`unmatched` when no route matched) "
    "and status code.",
    ("method", "route", "status"),
    keep_on_overflow=("method", "status"),
))
HTTP_DURATION = API.register(Histogram(
    "matrix_http_request_duration_seconds",
    "Time from the request reaching the API to the last byte of its answer (a stream counts until it ends).",
    ("method", "route"),
))
HTTP_IN_FLIGHT = API.register(Gauge(
    "matrix_http_requests_in_flight", "HTTP requests the API is handling right now.",
))

# --- OTLP ingestion queue (API, only in MATRIX_OTLP_INGEST_MODE=queued; O1, ciclo 8) ---
OTLP_QUEUE_SPANS = API.register(Gauge(
    "matrix_otlp_queue_spans",
    "Spans accepted by `POST /v1/traces` in queued mode and not yet written to the span store (the flush under "
    "way included). Lost if the process dies.",
))
OTLP_QUEUE_CAPACITY = API.register(Gauge(
    "matrix_otlp_queue_capacity_spans",
    "Most spans the OTLP ingestion queue holds (MATRIX_OTLP_QUEUE_MAX_SPANS); a batch that does not fit gets 503.",
))
OTLP_QUEUE_REJECTED = API.register(Counter(
    "matrix_otlp_queue_rejected_spans_total",
    "Spans refused with 503 because the OTLP ingestion queue was full (the exporter retries them).",
))
OTLP_FLUSH_OUTCOMES = frozenset({"ok", "error"})
OTLP_QUEUE_FLUSHES = API.register(Counter(
    "matrix_otlp_queue_flushes_total",
    "Writes of the OTLP ingestion queue to the span store, by outcome: ok or error (retried with backoff).",
    ("outcome",),
))
OTLP_QUEUE_FLUSH_DURATION = API.register(Histogram(
    "matrix_otlp_queue_flush_duration_seconds",
    "Duration of one write of the OTLP ingestion queue to the span store.",
))
OTLP_DROP_REASONS = frozenset({"store_error", "shutdown"})
OTLP_QUEUE_DROPPED = API.register(Counter(
    "matrix_otlp_queue_dropped_spans_total",
    "Spans the OTLP ingestion queue accepted (200) and never wrote, by reason: store_error (every retry "
    "failed) or shutdown (still queued when the drain time ran out).",
    ("reason",),
))

# --- Gateway (where `GatewayRouter` runs: the API) ---
GATEWAY_TRACE_OUTCOMES = frozenset({"written", "dropped"})
GATEWAY_TRACE_SPANS = API.register(Counter(
    "matrix_gateway_trace_spans_total",
    "Spans of gateway chat calls (X1, ciclo 10) by outcome: written to the span store, or dropped (queue full, "
    "span store failing after a retry, or still queued at shutdown). A dropped span never fails the call.",
    ("outcome",),
))
SANDBOX_TRACE_OUTCOMES = frozenset({"written", "dropped"})
SANDBOX_TRACE_SPANS = WORKER.register(Counter(
    "matrix_sandbox_trace_spans_total",
    "Spans of sandbox samples recorded as traces (I1, ciclo 10) by outcome: written to the span store, or dropped "
    "(span build or store failure after a retry). A dropped span never fails the run.",
    ("outcome",),
))
GATEWAY_ENDPOINTS = frozenset({"chat", "embeddings"})
GATEWAY_PROVIDERS = frozenset({"openai", "anthropic", "ollama", "mock", "cache"})
GATEWAY_OUTCOMES = frozenset({"direct", "fallback", "cache_hit", "error", "cancelled"})
GATEWAY_REQUESTS = COMMON.register(Counter(
    "matrix_gateway_requests_total",
    "Gateway requests by endpoint, provider that answered (`other` for one outside the built-in set) and "
    "outcome: direct, fallback (answered after another provider failed), cache_hit, error, cancelled.",
    ("endpoint", "provider", "outcome"),
))
GATEWAY_ATTEMPT_ERRORS = COMMON.register(Counter(
    "matrix_gateway_attempt_errors_total",
    "Failed provider attempts inside a fallback cascade (the request may still have been answered).",
    ("endpoint", "provider"),
))
GATEWAY_DURATION = COMMON.register(Histogram(
    "matrix_gateway_request_duration_seconds",
    "Gateway request latency as the gateway logs it, by endpoint and outcome.",
    ("endpoint", "outcome"),
))

# --- Judge (experiments, online evals and calibrations: mostly the worker) ---
JUDGE_PROVIDERS = frozenset({"ollama", "openai_compatible", "anthropic", "fake"})
JUDGE_OUTCOMES = frozenset({"ok", "provider_error", "parse_error"})
JUDGE_CALLS = COMMON.register(Counter(
    "matrix_judge_calls_total",
    "Model calls made by the LLM judge, by provider kind and outcome: ok, provider_error (the call failed) "
    "or parse_error (it answered but the output did not parse; it may be asked again).",
    ("provider", "outcome"),
))
JUDGE_DURATION = COMMON.register(Histogram(
    "matrix_judge_call_duration_seconds",
    "Duration of one model call of the LLM judge, by provider kind.",
    ("provider",),
))
NOT_EVALUATED_REASONS = frozenset({"parse_error", "timeout", "no_output"})
JUDGE_NOT_EVALUATED = COMMON.register(Counter(
    "matrix_judge_not_evaluated_total",
    "Metric results left not evaluated (no score invented), by metric type and reason: parse_error, "
    "timeout (judge time budget) or no_output (the judge found nothing to grade in a non-empty answer).",
    ("metric", "reason"),
))

# --- Worker ---
WORKER_OUTCOMES = frozenset({"done", "retry", "failed", "lost"})
WORKER_LANES = frozenset({"general", "system"})
WORKER_JOBS = WORKER.register(Counter(
    "matrix_worker_jobs_total",
    "Jobs this worker finished an attempt of, by kind and outcome: done, retry (failed, will run again), "
    "failed (for good) or lost (the lease went to another worker).",
    ("kind", "outcome"),
))
WORKER_JOB_DURATION = WORKER.register(Histogram(
    "matrix_worker_job_duration_seconds", "Duration of one job attempt in this worker, by kind.", ("kind",),
    buckets=JOB_BUCKETS,
))
WORKER_SLOTS = WORKER.register(Gauge(
    "matrix_worker_slots", "Job slots this worker runs, by lane (general, system).", ("lane",),
))


def _busy_slots() -> dict[tuple[str, ...], float]:
    from matrix_server.workers.runner import busy_slots_by_lane  # the runner imports this module

    return {(lane,): float(n) for lane, n in busy_slots_by_lane().items()}


WORKER_SLOTS_BUSY = WORKER.register(CallbackGauge(
    "matrix_worker_slots_busy", "Job slots of this worker running a job right now, by lane.", ("lane",),
    _busy_slots, collector="worker_slots",
))

# Job kinds are written by the server's own code, but the label still takes only names shaped like one
# (`benchmark.run`) and at most `MAX_JOB_KINDS` of them per scrape.
_JOB_KIND_RE = re.compile(r"^[a-z][a-z0-9_]{0,24}(\.[a-z0-9_]{1,24}){1,2}$")
MAX_JOB_KINDS = 64


def job_kind_label(kind: object, seen: set[str] | None = None) -> str:
    text = str(kind) if kind is not None else ""
    if not _JOB_KIND_RE.match(text):
        return OVERFLOW
    if seen is not None:
        if text not in seen and len(seen) >= MAX_JOB_KINDS:
            return OVERFLOW
        seen.add(text)
    return text


_worker_kinds_seen: set[str] = set()
_worker_kinds_lock = threading.Lock()


def worker_kind_label(kind: object) -> str:
    with _worker_kinds_lock:
        return job_kind_label(kind, _worker_kinds_seen)


# --------------------------------------------------------------------------- recording helpers


def never_raise(fn: Callable[..., None]) -> Callable[..., None]:
    """Recording runs inside requests and jobs: a bug in it must never fail them."""

    def wrapper(*args: object, **kwargs: object) -> None:
        try:
            fn(*args, **kwargs)
        except Exception:  # noqa: BLE001 - a lost sample is the lesser loss
            return

    wrapper.__name__ = getattr(fn, "__name__", "recorder")
    wrapper.__doc__ = fn.__doc__
    return wrapper


def gateway_endpoint(route: str) -> str:
    if route.endswith("/chat/completions"):
        return "chat"
    if route.endswith("/embeddings"):
        return "embeddings"
    return OVERFLOW


@never_raise
def record_gateway_log(route: str, provider: str, status: str, latency_ms: float) -> None:
    """One gateway log entry (`GatewayRouter._remember_log`): every request, and every failed attempt of a
    cascade (`ATTEMPT_ERROR`), is logged exactly once."""
    endpoint = gateway_endpoint(route)
    provider_label = bounded(provider, GATEWAY_PROVIDERS)
    if status == "ATTEMPT_ERROR":
        GATEWAY_ATTEMPT_ERRORS.inc(endpoint=endpoint, provider=provider_label)
        return
    outcome = bounded(str(status).lower(), GATEWAY_OUTCOMES)
    GATEWAY_REQUESTS.inc(endpoint=endpoint, provider=provider_label, outcome=outcome)
    GATEWAY_DURATION.observe(max(float(latency_ms), 0.0) / 1000.0, endpoint=endpoint, outcome=outcome)


def judge_provider_kind(provider: object) -> str:
    name = type(provider).__name__
    return {
        "OllamaProvider": "ollama",
        "OpenAICompatibleProvider": "openai_compatible",
        "AnthropicProvider": "anthropic",
        "FakeProvider": "fake",
    }.get(name, OVERFLOW)


@never_raise
def record_otlp_queue_rejected(spans: int) -> None:
    OTLP_QUEUE_REJECTED.inc(spans)


@never_raise
def record_otlp_queue_flush(outcome: str, seconds: float) -> None:
    OTLP_QUEUE_FLUSHES.inc(outcome=bounded(outcome, OTLP_FLUSH_OUTCOMES))
    OTLP_QUEUE_FLUSH_DURATION.observe(max(seconds, 0.0))


@never_raise
def record_gateway_trace_spans(outcome: str, spans: int = 1) -> None:
    GATEWAY_TRACE_SPANS.inc(spans, outcome=bounded(outcome, GATEWAY_TRACE_OUTCOMES))


@never_raise
def record_sandbox_trace_spans(outcome: str, spans: int = 1) -> None:
    SANDBOX_TRACE_SPANS.inc(spans, outcome=bounded(outcome, SANDBOX_TRACE_OUTCOMES))


def record_otlp_queue_dropped(spans: int, reason: str) -> None:
    OTLP_QUEUE_DROPPED.inc(spans, reason=bounded(reason, OTLP_DROP_REASONS))
