"""MatrixClient: init(), scores, prompts (with SWR cache) and datasets."""

from __future__ import annotations

import logging
import os
import threading
import time
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

import httpx
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor

from . import tracing
from ._net import client_kwargs
from .prompts import Prompt

if TYPE_CHECKING:
    from .benchmarks import BenchmarksClient
    from .blind import BlindComparisonsClient
    from .calibration import CalibrationsClient
    from .data_sets import DataSetsClient
    from .datasets import DatasetsClient
    from .drift import DriftClient
    from .experiments import ExperimentsClient, Score
    from .mlops import MLOpsClient
    from .registry import RegistryClient
    from .routes import RoutesClient
    from .safety import SafetyClient
    from .sandboxes import SandboxesClient

DEFAULT_ENDPOINT = "http://localhost:8000"

log = logging.getLogger("matrix_sdk")
_default_client: MatrixClient | None = None  # set by init(set_global=True); used by start_run()
_clock = time.monotonic  # monkeypatched in tests


class MatrixError(RuntimeError):
    pass


def _seg(value: Any) -> str:
    """One URL path segment: `/`, `?`, `#`, `%` and spaces in ids or names stay inside it.

    `.` and `..` survive quoting and httpx resolves them (`experiments.get("..")` → GET /api/v1), so they
    are refused instead of calling another endpoint (Z1, ciclo 4)."""
    text = str(value)
    if text in (".", ".."):
        raise ValueError(f"invalid path segment: {text!r}")
    return quote(text, safe="")


class MatrixClient:
    def __init__(
        self,
        api_key: str,
        endpoint: str = DEFAULT_ENDPOINT,
        project_name: str | None = None,
        tracer_provider: TracerProvider | None = None,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 10.0,
        *,
        owns_provider: bool = True,
        span_processors: list[SpanProcessor] | None = None,
    ) -> None:
        self.api_key = api_key
        self.endpoint = endpoint.rstrip("/")
        self.project_name = project_name
        self.tracer_provider = tracer_provider
        # When init() attached to an application's provider, only MATRIX's processors are ours.
        self._owns_provider = owns_provider
        self._span_processors = list(span_processors or [])
        self._http = httpx.Client(
            base_url=self.endpoint,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=timeout,
            # proxy env honoured without rewriting NO_PROXY in the caller's process (see _net)
            **client_kwargs(transport),
        )
        self._cache: dict[tuple, tuple[Prompt, float]] = {}
        self._refreshing: set[tuple] = set()
        self._threads: list[threading.Thread] = []
        self._lock = threading.Lock()
        self._mlops: MLOpsClient | None = None
        self._registry: RegistryClient | None = None
        self._benchmarks: BenchmarksClient | None = None
        self._sandboxes: SandboxesClient | None = None
        self._routes: RoutesClient | None = None
        self._datasets: DatasetsClient | None = None
        self._data_sets: DataSetsClient | None = None
        self._experiments: ExperimentsClient | None = None
        self._calibrations: CalibrationsClient | None = None
        self._blind_comparisons: BlindComparisonsClient | None = None
        self._drift: DriftClient | None = None
        self._safety: SafetyClient | None = None

    # -- lifecycle
    def shutdown(self) -> None:
        if self.tracer_provider is not None:
            if self._owns_provider:
                self.tracer_provider.force_flush()
                self.tracer_provider.shutdown()
            else:
                for processor in self._span_processors:
                    processor.force_flush()
                    processor.shutdown()
        if self._data_sets is not None:
            self._data_sets.close()
        self._http.close()

    def flush(self) -> None:
        if self.tracer_provider is not None:
            self.tracer_provider.force_flush()

    # -- http
    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        resp = self._http.request(method, path, **kwargs)
        resp.raise_for_status()
        return resp.json() if resp.content else None

    # -- scores
    def score(
        self,
        trace_id: str,
        name: str,
        value: float,
        span_id: str | None = None,
        comment: str | None = None,
        source: str = "sdk",
        label: str | None = None,
    ) -> Score:
        """Post a score. The result is the server's response (still a `dict`) with `judge_kind`,
        `judge_model` and `simulated` as attributes: who judged the value, if anyone."""
        from .experiments import Score

        body = {"trace_id": trace_id, "name": name, "value": value, "source": source}
        if span_id is not None:
            body["span_id"] = span_id
        if label is not None:
            body["label"] = label
        if comment is not None:
            body["comment"] = comment
        return Score(self._request("POST", "/api/v1/scores", json=body))

    # -- prompts
    def _fetch_prompt(self, name: str, label: str, version: int | None) -> Prompt:
        params = {"version": version} if version is not None else {"label": label}
        return Prompt.from_api(self._request("GET", f"/api/v1/prompts/{_seg(name)}", params=params))

    def get_prompt(self, name: str, label: str = "production", version: int | None = None,
                   cache_ttl: float = 60) -> Prompt:
        key = (name, label, version)
        with self._lock:
            hit = self._cache.get(key)
        if hit is None:
            prompt = self._fetch_prompt(name, label, version)
            with self._lock:
                self._cache[key] = (prompt, _clock())
            return prompt
        prompt, fetched_at = hit
        if _clock() - fetched_at >= cache_ttl:
            self._refresh_async(key)
        return prompt

    def _refresh_async(self, key: tuple) -> None:
        with self._lock:
            if key in self._refreshing:
                return
            self._refreshing.add(key)

        def run() -> None:
            try:
                prompt = self._fetch_prompt(*key)
                with self._lock:
                    self._cache[key] = (prompt, _clock())
            except httpx.HTTPError as exc:  # keep serving the stale value; retried on next stale read
                log.warning("prompt refresh failed for %s: %s", key, exc)
            finally:
                with self._lock:
                    self._refreshing.discard(key)

        t = threading.Thread(target=run, daemon=True, name="matrix-prompt-refresh")
        with self._lock:
            # Only live refreshes are kept, so a long-running process does not accumulate threads.
            self._threads = [x for x in self._threads if x.is_alive()]
            self._threads.append(t)
        t.start()

    def wait_for_refreshes(self, timeout: float = 5.0) -> None:
        with self._lock:
            threads = list(self._threads)
        for t in threads:
            t.join(timeout)
        with self._lock:
            self._threads = [t for t in self._threads if t.is_alive()]

    # -- datasets
    def create_dataset_item(
        self,
        dataset_id: str,
        input: dict | Any,
        expected_output: str | None = None,
        context: list[str] | None = None,
        media: list[dict[str, Any]] | None = None,
        metadata: dict | None = None,
        conversation: list[dict[str, Any]] | None = None,
        expected_tool_calls: list[dict[str, Any]] | None = None,
    ) -> dict:
        body: dict[str, Any] = {"input": input}
        if expected_output is not None:
            body["expected_output"] = expected_output
        if context is not None:
            body["context"] = context
        if media is not None:
            body["media"] = media
        if metadata is not None:
            body["metadata"] = metadata
        if conversation is not None:
            body["conversation"] = conversation
        if expected_tool_calls is not None:
            body["expected_tool_calls"] = expected_tool_calls
        return self._request("POST", f"/api/v1/datasets/{_seg(dataset_id)}/items", json=body)

    # -- training runs & sweeps
    def start_run(self, *args: Any, **kwargs: Any):
        """Same as `matrix_sdk.start_run(...)`, bound to this client."""
        from .tracking import start_run

        return start_run(*args, client=self, **kwargs)

    def sweep(self, config: Any, name: str, **kwargs: Any) -> str:
        """Same as `matrix_sdk.sweep(...)`, bound to this client."""
        from .sweeps import sweep

        return sweep(config, name, client=self, **kwargs)

    def agent(self, sweep_id: str, function: Any, count: int | None = None, agent_id: str | None = None,
              **kwargs: Any) -> int:
        """Same as `matrix_sdk.agent(...)`, bound to this client."""
        from .sweeps import agent

        return agent(sweep_id, function, count=count, agent_id=agent_id, client=self, **kwargs)

    # -- datasets (versioning, from main)
    @property
    def datasets(self) -> DatasetsClient:
        if self._datasets is None:
            with self._lock:
                if self._datasets is None:
                    from .datasets import DatasetsClient

                    self._datasets = DatasetsClient(self)
        return self._datasets

    # -- experiments & online evals, with judge provenance
    @property
    def experiments(self) -> ExperimentsClient:
        if self._experiments is None:
            with self._lock:
                if self._experiments is None:
                    from .experiments import ExperimentsClient

                    self._experiments = ExperimentsClient(self)
        return self._experiments

    # -- judge calibration (cycle 5, J1/J4)
    @property
    def calibrations(self) -> CalibrationsClient:
        if self._calibrations is None:
            with self._lock:
                if self._calibrations is None:
                    from .calibration import CalibrationsClient

                    self._calibrations = CalibrationsClient(self)
        return self._calibrations

    # -- blind pairwise comparison (ciclo 10, C1)
    @property
    def blind_comparisons(self) -> BlindComparisonsClient:
        if self._blind_comparisons is None:
            with self._lock:
                if self._blind_comparisons is None:
                    from .blind import BlindComparisonsClient

                    self._blind_comparisons = BlindComparisonsClient(self)
        return self._blind_comparisons

    # -- drift reports (ciclo 11, D1)
    @property
    def drift(self) -> DriftClient:
        if self._drift is None:
            with self._lock:
                if self._drift is None:
                    from .drift import DriftClient

                    self._drift = DriftClient(self)
        return self._drift

    # -- red-team scans (ciclo 11, R3)
    @property
    def safety(self) -> SafetyClient:
        if self._safety is None:
            with self._lock:
                if self._safety is None:
                    from .safety import SafetyClient

                    self._safety = SafetyClient(self)
        return self._safety

    # -- file data-sets (G3 section 2)
    @property
    def data_sets(self) -> DataSetsClient:
        if self._data_sets is None:
            with self._lock:
                if self._data_sets is None:
                    from .data_sets import DataSetsClient

                    self._data_sets = DataSetsClient(self)
        return self._data_sets

    # -- benchmarks
    @property
    def benchmarks(self) -> BenchmarksClient:
        if self._benchmarks is None:
            with self._lock:
                if self._benchmarks is None:
                    from .benchmarks import BenchmarksClient

                    self._benchmarks = BenchmarksClient(self)
        return self._benchmarks

    # -- sandboxes
    @property
    def sandboxes(self) -> SandboxesClient:
        if self._sandboxes is None:
            with self._lock:
                if self._sandboxes is None:
                    from .sandboxes import SandboxesClient

                    self._sandboxes = SandboxesClient(self)
        return self._sandboxes

    # -- gateway A/B routes (G1, ciclo 11)
    @property
    def routes(self) -> RoutesClient:
        if self._routes is None:
            with self._lock:
                if self._routes is None:
                    from .routes import RoutesClient

                    self._routes = RoutesClient(self)
        return self._routes

    # -- registry & lineage (canonical T6)
    @property
    def registry(self) -> RegistryClient:
        if self._registry is None:
            with self._lock:
                if self._registry is None:
                    from .registry import RegistryClient

                    self._registry = RegistryClient(self)
        return self._registry

    def lineage(
        self,
        node: str,
        *,
        direction: str = "both",
        depth: int = 3,
        max_nodes: int | None = None,
    ) -> dict[str, Any]:
        """Same as `matrix_sdk.lineage(...)`, bound to this client."""
        return self.registry.lineage(node, direction=direction, depth=depth, max_nodes=max_nodes)

    # -- mlops (deprecated compatibility shim)
    @property
    def mlops(self) -> MLOpsClient:
        if self._mlops is None:
            with self._lock:
                if self._mlops is None:
                    from .mlops import MLOpsClient

                    self._mlops = MLOpsClient(self)
        return self._mlops

    def register_model(self, name: str, **kwargs: Any) -> dict[str, Any]:
        if "task_type" in kwargs and "model_type" not in kwargs:
            kwargs["model_type"] = kwargs.pop("task_type")
        return self.registry.register(name, **kwargs)

    @staticmethod
    def current_trace_id() -> str | None:
        return tracing.current_trace_id()


def init(
    api_key: str | None = None,
    endpoint: str | None = None,
    project_name: str | None = None,
    service_name: str = "app",
    batch: bool = True,
    set_global: bool = True,
) -> MatrixClient:
    key = api_key or os.environ.get("MATRIX_API_KEY")
    if not key:
        raise MatrixError("MATRIX API key missing: pass api_key= or set MATRIX_API_KEY")
    base = (endpoint or os.environ.get("MATRIX_ENDPOINT") or DEFAULT_ENDPOINT).rstrip("/")

    exporter = OTLPSpanExporter(endpoint=f"{base}/v1/traces", headers={"Authorization": f"Bearer {key}"})
    processors: list[SpanProcessor] = [
        tracing.SessionSpanProcessor(),
        BatchSpanProcessor(exporter) if batch else SimpleSpanProcessor(exporter),
    ]
    existing = trace.get_tracer_provider() if set_global else None
    if isinstance(existing, TracerProvider):
        # The app already set an SDK provider globally (OTel allows only one): export its spans
        # to MATRIX too instead of creating a second provider that would never become global.
        provider, owns = existing, False
    else:
        attrs = {"service.name": service_name}
        if project_name:
            attrs["matrix.project_name"] = project_name
        provider, owns = TracerProvider(resource=Resource.create(attrs)), True
    for processor in processors:
        provider.add_span_processor(processor)
    if set_global and owns:
        trace.set_tracer_provider(provider)
    tracing._set_provider(provider)  # helpers and instrumentations share one provider
    client = MatrixClient(
        key, base, project_name, tracer_provider=provider, owns_provider=owns, span_processors=processors
    )
    if set_global:
        global _default_client
        _default_client = client
    return client
