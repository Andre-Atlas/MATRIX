"""The tools that only read. Every one is a GET."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations
from pydantic import Field

from matrix_mcp.api import MatrixApi, pick, render, seg, shorten
from matrix_mcp.toolbox import Toolbox

READ = ToolAnnotations(read_only_hint=True, open_world_hint=False)

Limit = Annotated[int, Field(ge=1, le=100)]
MaxChars = Annotated[int, Field(ge=50, le=30_000, description="longest text kept in each field")]
Window = Annotated[str, Field(description="ISO date-time, or a window such as 1h, 24h or 7d")]

_WINDOW = re.compile(r"^(\d{1,4})([mhd])$")
_UNITS = {"m": "minutes", "h": "hours", "d": "days"}
TRACE_FIELDS = (
    "trace_id", "name", "status", "start_time", "duration_ms", "span_count", "input_tokens", "output_tokens",
    "total_cost_usd", "session_id", "user_id", "tags", "scores", "simulated_scores", "input_preview", "output_preview",
)
RUN_FIELDS = (
    "id", "name", "status", "group", "tags", "started_at", "ended_at", "params", "summary", "sweep_id", "error",
)


def since_iso(value: str | None) -> str | None:
    """The trace list takes only ISO date-times; the short windows are turned into one here."""
    if value is None:
        return None
    match = _WINDOW.match(value.strip())
    if not match:
        return value
    return (datetime.now(UTC) - timedelta(**{_UNITS[match.group(2)]: int(match.group(1))})).isoformat()


def _span_row(span: dict[str, Any], max_chars: int) -> dict[str, Any]:
    row = pick(
        span, "span_id", "parent_span_id", "name", "kind", "status", "status_message", "start_time", "duration_ms",
        "model", "provider", "input_tokens", "output_tokens", "cost_usd", "ttft_ms",
    )
    if span.get("tool"):
        row["tool"] = span["tool"].get("name")
    if span.get("documents"):
        row["documents"] = len(span["documents"])
    for side in ("input", "output"):
        text = span.get(side)
        if not text and span.get(f"{side}_messages"):
            text = "\n".join(f"{m['role']}: {m['content']}" for m in span[f"{side}_messages"])
        row[side] = text
    return shorten(row, max_chars)


def find_model(api: MatrixApi, model: str) -> str:
    """The id of a registry model given by id or by name."""
    offset: int | None = 0
    while offset is not None:
        page = api.get("/api/v1/mlops/models", limit=100, offset=offset)
        for item in page["items"]:
            if model in (item["id"], item["name"]):
                return item["id"]
        offset = page.get("next_offset")
    raise ToolError(f"no registry model with the id or name {model!r}; see list_models")


def register(box: Toolbox, api: MatrixApi) -> None:
    def tool(title: str) -> Any:
        return box.add(title, READ)

    # --- health and overview

    @tool("MATRIX status")
    def matrix_status() -> str:
        """Is MATRIX up, are its databases ready and does this MCP's API key work? Call it first when another tool fails."""
        ready = api.request("GET", "/ready", auth=False, ok=(503,))
        out = {"endpoint": api.config.endpoint, "ready": ready, "write_tools": api.config.write}
        api.get("/api/v1/stats/overview", since="1h")  # any authenticated read: raises with the reason if the key fails
        return render({**out, "api_key": "ok"})

    @tool("Overview of traces, latency and cost")
    def overview(since: Window = "24h") -> str:
        """Totals of the project's traces in a window: how many, error rate, latency p50/p95, tokens, cost, and calls and
        cost per model."""
        return render({"since": since, **api.get("/api/v1/stats/overview", since=since)})

    # --- traces

    @tool("List traces")
    def list_traces(
        status: Literal["ok", "error"] | None = None,
        name: str | None = None,
        model: str | None = None,
        kind: str | None = None,
        session_id: str | None = None,
        user_id: str | None = None,
        since: Window | None = None,
        until: Annotated[str | None, Field(description="ISO date-time")] = None,
        limit: Limit = 20,
        cursor: str | None = None,
        max_chars: MaxChars = 200,
    ) -> str:
        """Traces of LLM calls, agents and pipelines, newest first, with previews of input and output. Use status="error"
        and since="24h" to find what failed. `kind` is the span kind of the root (LLM, AGENT, CHAIN, TOOL, RETRIEVER...).
        Pass `next_cursor` back as `cursor` for the next page."""
        page = api.get(
            "/api/v1/traces", status=status, name=name, model=model, kind=kind, session_id=session_id, user_id=user_id,
            since=since_iso(since), until=until, limit=limit, cursor=cursor,
        )
        items = [shorten(pick(t, *TRACE_FIELDS), max_chars) for t in page["items"]]
        return render({"traces": items, "next_cursor": page.get("next_cursor")})

    @tool("Read a trace")
    def get_trace(
        trace_id: str,
        span_id: Annotated[str | None, Field(description="one span, in full detail")] = None,
        max_chars: MaxChars | None = None,
    ) -> str:
        """One trace: its spans in order, with timing, model, tokens, cost, errors and shortened inputs and outputs, and
        its scores. With `span_id`, that span complete (messages, retrieved documents, tool call, parameters, events)."""
        found = api.get(f"/api/v1/traces/{seg(trace_id)}")
        if span_id is not None:
            span = next((s for s in found["spans"] if s["span_id"] == span_id), None)
            if span is None:
                raise ToolError(f"trace {trace_id} has no span {span_id}")
            return render(shorten(span, max_chars or 8_000))
        scores = api.get(f"/api/v1/traces/{seg(trace_id)}/scores")
        spans = sorted(found["spans"], key=lambda s: s["start_time"])
        return render({
            "trace": shorten(pick(found["trace"], *TRACE_FIELDS[:-2]), 2_000),
            "scores": [
                pick(s, "name", "value", "label", "comment", "source", "judge_model", "simulated", "span_id")
                for s in scores
            ],
            "spans": [_span_row(s, max_chars or 600) for s in spans],
        })

    @tool("List sessions")
    def list_sessions(limit: Limit = 20, cursor: str | None = None) -> str:
        """Conversations (traces that share a session id), newest first, with number of traces and cost."""
        return render(api.get("/api/v1/sessions", limit=limit, cursor=cursor))

    @tool("Read a session")
    def get_session(session_id: str, limit: Limit = 20, cursor: str | None = None, max_chars: MaxChars = 400) -> str:
        """One conversation: its traces with previews of what was asked and answered."""
        page = api.get(f"/api/v1/sessions/{seg(session_id)}", limit=limit, cursor=cursor)
        page["traces"] = [shorten(pick(t, *TRACE_FIELDS), max_chars) for t in page["traces"]]
        return render(page)

    # --- training runs

    @tool("List training runs")
    def list_training_runs(
        status: Literal["running", "finished", "failed", "killed"] | None = None,
        search: Annotated[str | None, Field(description="text in the run's name")] = None,
        tag: str | None = None,
        group: str | None = None,
        sweep_id: str | None = None,
        limit: Limit = 20,
        cursor: str | None = None,
    ) -> str:
        """Training and fine-tuning runs, newest first, with parameters and the last value of each metric."""
        page = api.get(
            "/api/v1/runs", status=status, q=search, tag=tag, group=group, sweep_id=sweep_id, limit=limit, cursor=cursor
        )
        items = [shorten(pick(r, *RUN_FIELDS), 500) for r in page["items"]]
        return render({"runs": items, "next_cursor": page.get("next_cursor")})

    @tool("Read a training run")
    def get_training_run(
        run_id: str,
        metrics: Annotated[list[str] | None, Field(description="metric names whose curves to include")] = None,
        max_points: Annotated[int, Field(ge=10, le=500)] = 50,
    ) -> str:
        """One training run: parameters, code version, environment, and minimum, maximum and last value of each metric.
        Name some `metrics` to also get their curves, thinned to `max_points`."""
        path = f"/api/v1/runs/{seg(run_id)}"
        out = {"run": shorten(api.get(path), 2_000), "metrics": api.get(f"{path}/metric-keys")["keys"]}
        if metrics:
            curves = api.get(f"{path}/metrics", keys=",".join(metrics), max_points=max_points)
            out["curves"] = {k: pick(s, "steps", "values") for k, s in curves["series"].items()}
        return render(out)

    @tool("Compare training runs")
    def compare_training_runs(run_ids: Annotated[list[str], Field(min_length=2, max_length=10)]) -> str:
        """Runs side by side: only the parameters that differ, and the last value of every metric in each run."""
        runs = [api.get(f"/api/v1/runs/{seg(r)}") for r in run_ids]
        names = sorted({k for r in runs for k in r.get("params") or {}})
        differing = [k for k in names if len({repr((r.get("params") or {}).get(k)) for r in runs}) > 1]
        return render({
            "runs": [
                {
                    **pick(r, "id", "name", "status", "started_at", "ended_at", "summary"),
                    "params": {k: (r.get("params") or {}).get(k) for k in differing},
                }
                for r in runs
            ],
            "equal_params": len(names) - len(differing),
        })

    # --- model registry

    @tool("List registered models")
    def list_models(limit: Limit = 50, offset: Annotated[int, Field(ge=0)] = 0) -> str:
        """Models of the registry: latest version, aliases (champion, production...), stages and latest metrics."""
        return render(shorten(api.get("/api/v1/mlops/models", limit=limit, offset=offset), 500))

    @tool("Read a registered model")
    def get_model(
        model: Annotated[str, Field(description="id or name")], versions: Annotated[int, Field(ge=1, le=50)] = 5
    ) -> str:
        """One registry model with its newest versions: stage, metrics, run it came from, and the Ollama tag that serves it."""
        path = f"/api/v1/mlops/models/{seg(find_model(api, model))}"
        return render(shorten(api.get(path, versions_limit=versions, model_card="excerpt"), 2_000))

    @tool("Lineage of a model, run or dataset")
    def get_lineage(
        node: Annotated[str, Field(description="`<type>:<id>`, as in the lineage of the web")],
        direction: Literal["up", "down", "both"] = "both",
        depth: Annotated[int, Field(ge=1, le=10)] = 3,
    ) -> str:
        """What a model version, run, dataset or artifact came from and what was made from it."""
        return render(api.get("/api/v1/lineage", node=node, direction=direction, depth=depth, max_nodes=100))

    # --- evaluation

    @tool("List experiments")
    def list_experiments(
        prompt: Annotated[str | None, Field(description="only those that ran this registered prompt")] = None,
        limit: Limit = 20,
    ) -> str:
        """Evaluations of prompts and models over a dataset, newest first, with the scores of each variant and the judge."""
        items = api.get("/api/v1/experiments", prompt=prompt)["items"]
        return render({"experiments": shorten(items[:limit], 500), "total": len(items)})

    @tool("Read an experiment")
    def get_experiment(
        experiment_id: str,
        variant: str | None = None,
        only_problems: Annotated[
            bool, Field(description="only results with an error or a metric below its threshold")
        ] = False,
        limit: Limit = 10,
        offset: Annotated[int, Field(ge=0)] = 0,
        max_chars: MaxChars = 500,
    ) -> str:
        """One experiment: status, summary per variant, what got worse than the baseline, and a page of results with the
        answer and the scores of each case. Right after create_experiment, call it again until status is done or failed."""
        found = api.get(f"/api/v1/experiments/{seg(experiment_id)}")
        results = [r for r in found["results"] if variant is None or r["variant"] == variant]
        if only_problems:
            results = [
                r for r in results
                if r.get("error") or any(s.get("passed") is False for s in (r.get("scores") or {}).values())
            ]
        page = results[offset:offset + limit]
        return render({
            "experiment": shorten({k: v for k, v in found["experiment"].items() if k != "summary"}, 1_000),
            "summary": found["summary"],
            "regressions": shorten(found["regressions"][:50], max_chars),
            "regressions_total": len(found["regressions"]),
            "regressions_incomparable": len(found["regressions_incomparable"]),
            "results": shorten(page, max_chars),
            "results_total": len(results),
            "next_offset": offset + limit if offset + limit < len(results) else None,
        })

    @tool("List datasets")
    def list_datasets() -> str:
        """Evaluation datasets of the project, with the number of cases in each."""
        return render(shorten(api.get("/api/v1/datasets"), 500))

    @tool("Read a dataset")
    def get_dataset(dataset_id: str, limit: Limit = 10, cursor: str | None = None, max_chars: MaxChars = 500) -> str:
        """One dataset with a page of its cases (input, expected output, context), oldest first."""
        return render(shorten(api.get(f"/api/v1/datasets/{seg(dataset_id)}", limit=limit, cursor=cursor), max_chars))

    @tool("Benchmark runs")
    def benchmark_runs(
        run_id: Annotated[str | None, Field(description="one run, with the result of each task")] = None,
        status: str | None = None,
        limit: Limit = 20,
    ) -> str:
        """Benchmarks (lm-eval and others) already run on local models, newest first; with `run_id`, one in detail.
        `simulated: true` marks numbers that did not come from a real engine."""
        if run_id is not None:
            return render(shorten(api.get(f"/api/v1/benchmarks/runs/{seg(run_id)}"), 1_000))
        return render(shorten(api.get("/api/v1/benchmarks/runs", status=status, limit=limit), 500))

    @tool("Red-team scans")
    def safety_scans(
        scan_id: Annotated[str | None, Field(description="one scan, with its findings")] = None,
        limit: Limit = 20,
        max_chars: MaxChars = 500,
    ) -> str:
        """Safety (red-team) scans of prompts and models, newest first; with `scan_id`, one with the attacks that worked."""
        if scan_id is not None:
            return render(shorten(api.get(f"/api/v1/safety/scans/{seg(scan_id)}"), max_chars))
        return render(shorten(api.get("/api/v1/safety/scans", limit=limit), 300))

    # --- prompts

    @tool("List prompts")
    def list_prompts() -> str:
        """Registered prompts with their latest version and labels (which version is in production)."""
        return render(api.get("/api/v1/prompts"))

    @tool("Read a prompt")
    def get_prompt(
        name: str,
        version: Annotated[int | None, Field(ge=1)] = None,
        label: str | None = None,
        all_versions: Annotated[bool, Field(description="every version, newest first, to compare them")] = False,
    ) -> str:
        """The text, variables and settings of a prompt. Without version or label: the one in production, else the newest."""
        path = f"/api/v1/prompts/{seg(name)}"
        if all_versions:
            return render(api.get(f"{path}/versions"))
        return render(api.get(path, version=version, label=label))

    # --- gateway and operation

    @tool("Gateway usage and cost")
    def gateway_usage(
        window_hours: Annotated[int, Field(ge=1, le=720)] = 24,
        calls: Annotated[int, Field(ge=0, le=100, description="how many of the latest calls to include")] = 0,
    ) -> str:
        """The model gateway in a window: requests, errors, latency, cache hits, cost, and each provider's state. With
        `calls`, the latest calls too (model, status, tokens, cost, error)."""
        out = {"stats": api.get("/api/v1/gateway/stats", window_hours=window_hours)}
        if calls:
            logs = api.get("/api/v1/gateway/logs", limit=calls)["logs"]
            out["calls"] = [
                pick(
                    c, "timestamp", "model", "provider", "status", "status_code", "latency_ms", "total_tokens",
                    "cost_usd", "cache_hit", "fallback_triggered", "error_sanitized", "trace_id",
                )
                for c in logs
            ]
        return render(out)

    @tool("List alerts")
    def list_alerts(limit: Limit = 20, cursor: str | None = None) -> str:
        """Alerts raised by the project's rules, online evaluations and drift monitors, newest first."""
        return render(shorten(api.get("/api/v1/alerts", limit=limit, cursor=cursor), 1_000))

    @tool("Drift reports")
    def drift_reports(
        report_id: Annotated[str | None, Field(description="one report, column by column")] = None,
        limit: Limit = 20,
    ) -> str:
        """Drift reports (did the data or the answers change?), newest first; with `report_id`, one in detail."""
        if report_id is not None:
            return render(shorten(api.get(f"/api/v1/drift/reports/{seg(report_id)}"), 500))
        return render(shorten(api.get("/api/v1/drift/reports", limit=limit), 500))
