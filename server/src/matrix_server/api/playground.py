"""Side-by-side playground API (P1, ciclo 10; AND-122). The logic is in `matrix_server.playground`.

- `POST /api/v1/playground/runs` (member): runs one request on up to four local models through the gateway and
  stores the run. The request comes from `span` (the messages of a real span; its prompt variables are kept),
  `prompt` (a prompt version by `version` or `label`, latest when neither, rendered with `variables` merged over
  the span's), or `messages` (given as they are; with `span`, they are the span's messages edited and the run
  stays linked to the span). `temperature` and `max_tokens` fall back to the prompt's `config`, then to the
  span's invocation parameters. `timeout_seconds` is per model, capped by the operator setting. The answer
  (201) has one result per model in the order asked; a model that failed or timed out has `status` `error` or
  `timeout` and does not stop the others.
- `GET /api/v1/playground/runs` (viewer): the project's runs, newest first; `trace_id` and `span_id` filter by
  the source span.
- `GET /api/v1/playground/runs/{id}` (viewer).
- `POST /api/v1/playground/runs/{id}/cases` (member): saves the run as an item of a dataset of the project
  (`dataset_id`), linked to the run's source span. `result_index` makes that model's answer the expected output
  (it must have answered); `expected_output` gives one by hand; with neither the item has none.

Only local models are accepted (see `matrix_server.playground`). The route holds no database session while the
models answer: the reads before and the write after each use a short session of their own.
"""

from __future__ import annotations

import re
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from matrix_server import playground as pg
from matrix_server import prompts as prompt_helpers
from matrix_server.api.datasets import (
    _retrieved_context,
    get_dataset_or_404,
    iso_utc,
    item_out,
    parse_body,
)
from matrix_server.api.gateway import get_gateway
from matrix_server.auth import Principal, Role, require
from matrix_server.storage.db import get_db, utcnow
from matrix_server.storage.models import DatasetItem, PlaygroundRun, PromptLabel, PromptVersion

DbSession = Annotated[Session, Depends(get_db)]
ViewerAuth = Annotated[Principal, Depends(require(Role.VIEWER))]
MemberAuth = Annotated[Principal, Depends(require(Role.MEMBER))]

router = APIRouter(prefix="/api/v1/playground", tags=["playground"])

MAX_MESSAGES = 200
MAX_MESSAGE_CHARS = 100_000
MAX_TOTAL_CHARS = 400_000
MAX_VARIABLES = 100
DEFAULT_TEMPERATURE = 0.7
MAX_TOKENS_CAP = 8192
DEFAULT_LIST_LIMIT = 20
MAX_LIST_LIMIT = 100
_NO_CONTROL = r"^[^\x00-\x1f\x7f-\x9f]*$"
# The placeholder names a prompt template accepts (`prompts.VARIABLE_RE`), `user.name` and `order-id` included.
_VARIABLE_NAME = re.compile(r"^[\w.-]{1,100}$")


class SpanRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    trace_id: str = Field(min_length=1, max_length=64, pattern=_NO_CONTROL)
    span_id: str = Field(min_length=1, max_length=32, pattern=_NO_CONTROL)


class PromptRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    version: int | None = Field(default=None, ge=1)
    label: str | None = Field(default=None, min_length=1, max_length=100)

    @model_validator(mode="after")
    def _one_pointer(self) -> PromptRef:
        if self.version is not None and self.label is not None:
            raise ValueError("give version or label, not both")
        return self


class ModelSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: str = Field(min_length=1, max_length=200, pattern=_NO_CONTROL)
    provider: str | None = Field(default=None, min_length=1, max_length=50, pattern=_NO_CONTROL)
    label: str | None = Field(default=None, min_length=1, max_length=100, pattern=_NO_CONTROL)


class MessageIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["system", "user", "assistant", "tool"]
    content: str = Field(max_length=MAX_MESSAGE_CHARS)


class RunCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    span: SpanRef | None = None
    prompt: PromptRef | None = None
    variables: dict[str, str | int | float | bool] = Field(default_factory=dict, max_length=MAX_VARIABLES)
    messages: list[MessageIn] | None = Field(default=None, min_length=1, max_length=MAX_MESSAGES)
    models: list[ModelSpec] = Field(min_length=1, max_length=pg.MAX_MODELS)
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    max_tokens: int | None = Field(default=None, ge=1, le=MAX_TOKENS_CAP)
    timeout_seconds: float | None = Field(default=None, gt=0, le=pg.MAX_TIMEOUT_SECONDS)

    @model_validator(mode="after")
    def _source(self) -> RunCreate:
        if self.span is None and self.prompt is None and self.messages is None:
            raise ValueError("give a source: span, prompt or messages")
        if self.prompt is not None and self.messages is not None:
            raise ValueError("give prompt or messages, not both")
        for name in self.variables:
            if not _VARIABLE_NAME.match(name):
                raise ValueError(f"invalid variable name {name[:100]!r}")
        return self


class CaseCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset_id: str = Field(min_length=1, max_length=32)
    result_index: int | None = Field(default=None, ge=0, le=pg.MAX_MODELS - 1)
    expected_output: str | None = Field(default=None, max_length=MAX_MESSAGE_CHARS)

    @model_validator(mode="after")
    def _one_expected(self) -> CaseCreate:
        if self.result_index is not None and self.expected_output is not None:
            raise ValueError("give result_index or expected_output, not both")
        return self


def _bad(message: str, status: int = 422) -> HTTPException:
    return HTTPException(status_code=status, detail=message)


def _creator(principal: Principal) -> str:
    return f"{principal.kind}:{principal.actor_id}"


def _prompt_version(db: Session, project_id: str, ref: PromptRef) -> PromptVersion:
    version = ref.version
    if ref.label is not None:
        version = db.scalar(select(PromptLabel.version).where(
            PromptLabel.project_id == project_id, PromptLabel.name == ref.name, PromptLabel.label == ref.label
        ))
        if version is None:
            raise _bad("prompt label not found", 404)
    stmt = select(PromptVersion).where(PromptVersion.project_id == project_id, PromptVersion.name == ref.name)
    stmt = stmt.where(PromptVersion.version == version) if version is not None else stmt.order_by(
        PromptVersion.version.desc()
    )
    row = db.scalars(stmt.limit(1)).first()
    if row is None:
        raise _bad("prompt version not found", 404)
    return row


def _prepare(request: Request, project_id: str, body: RunCreate) -> dict[str, Any]:
    """Resolve the source into the messages, variables and parameters of the run (short DB session)."""
    span = None
    if body.span is not None:
        span = request.app.state.span_store.get_span(project_id, body.span.trace_id, body.span.span_id)
        if span is None:
            raise _bad("span not found", 404)
    variables: dict[str, Any] = {**(pg.span_variables(span) if span is not None else {}), **body.variables}
    prompt_row = None
    if body.prompt is not None:
        with request.app.state.session_factory() as db:
            prompt_row = _prompt_version(db, project_id, body.prompt)
            db.expunge(prompt_row)
    if prompt_row is not None:
        try:
            rendered = prompt_helpers.render(prompt_row.template, variables)
        except KeyError as exc:
            raise _bad(f"prompt variable {exc.args[0]!r} has no value: pass it in variables") from exc
        messages = (
            [{"role": "user", "content": rendered}]
            if isinstance(rendered, str)
            else [{"role": str(m.get("role", "user")), "content": str(m.get("content", ""))} for m in rendered]
        )
        kind = "span_prompt" if span is not None else "prompt"
    elif body.messages is not None:
        messages = [m.model_dump() for m in body.messages]
        kind = "messages"
    else:
        assert span is not None
        messages = pg.span_messages(span)
        if not messages:
            raise _bad("the span has no input messages to replay: pass messages or a prompt")
        kind = "span"
    if len(messages) > MAX_MESSAGES:
        raise _bad(f"at most {MAX_MESSAGES} messages")
    if sum(len(m["content"]) for m in messages) > MAX_TOTAL_CHARS:
        raise _bad(f"the messages exceed {MAX_TOTAL_CHARS} characters")

    config = prompt_row.config if prompt_row is not None and isinstance(prompt_row.config, dict) else {}
    invocation = span.invocation_parameters if span is not None else {}
    temperature = pg.number_param(body.temperature, config.get("temperature"), invocation.get("temperature"))
    temperature = DEFAULT_TEMPERATURE if temperature is None or not 0.0 <= temperature <= 2.0 else temperature
    max_tokens_f = pg.number_param(body.max_tokens, config.get("max_tokens"), invocation.get("max_tokens"))
    max_tokens = None if max_tokens_f is None else max(1, min(int(max_tokens_f), MAX_TOKENS_CAP))
    settings = pg.PlaygroundSettings()
    timeout = min(body.timeout_seconds or settings.timeout_seconds, settings.timeout_seconds)
    return {
        "kind": kind,
        "span": span,
        "prompt": prompt_row,
        "messages": messages,
        "variables": variables,
        "params": {"temperature": temperature, "max_tokens": max_tokens, "timeout_seconds": timeout},
        "max_parallel": settings.max_parallel,
    }


def run_out(row: PlaygroundRun) -> dict[str, Any]:
    prompt = None if row.prompt_name is None else {"name": row.prompt_name, "version": row.prompt_version}
    return {
        "id": row.id,
        "source": {
            "kind": row.source_kind,
            "trace_id": row.source_trace_id,
            "span_id": row.source_span_id,
            "prompt": prompt,
        },
        "messages": row.messages,
        "variables": row.variables,
        "params": row.params,
        "results": row.results,
        "created_by": row.created_by,
        "created_at": iso_utc(row.created_at),
    }


def _store(request: Request, project_id: str, principal: Principal, prepared: dict[str, Any],
           results: list[dict[str, Any]]) -> dict[str, Any]:
    span, prompt_row = prepared["span"], prepared["prompt"]
    with request.app.state.session_factory() as db, db.begin():
        row = PlaygroundRun(
            project_id=project_id,
            source_kind=prepared["kind"],
            source_trace_id=span.trace_id if span is not None else None,
            source_span_id=span.span_id if span is not None else None,
            prompt_name=prompt_row.name if prompt_row is not None else None,
            prompt_version=prompt_row.version if prompt_row is not None else None,
            messages=prepared["messages"],
            variables=prepared["variables"],
            params=prepared["params"],
            results=results,
            created_by=_creator(principal),
            created_at=utcnow(),
        )
        db.add(row)
        db.flush()
        return run_out(row)


@router.post("/runs", status_code=201)
async def create_run(
    request: Request, principal: MemberAuth, payload: Annotated[dict[str, Any], Body()]
) -> dict[str, Any]:
    project_id = principal.project_id
    body = parse_body(RunCreate, payload)
    gateway = get_gateway(request)
    targets = pg.resolve_targets(gateway, [m.model_dump() for m in body.models])
    prepared = await run_in_threadpool(_prepare, request, project_id, body)
    params = prepared["params"]
    results = await pg.run_models(
        gateway,
        project_id,
        targets,
        prepared["messages"],
        temperature=params["temperature"],
        max_tokens=params["max_tokens"],
        timeout_seconds=params["timeout_seconds"],
        max_parallel=prepared["max_parallel"],
    )
    return await run_in_threadpool(_store, request, project_id, principal, prepared, results)


def _run(db: Session, project_id: str, run_id: str) -> PlaygroundRun:
    row = db.scalars(
        select(PlaygroundRun).where(PlaygroundRun.id == run_id, PlaygroundRun.project_id == project_id)
    ).first()
    if row is None:
        raise _bad("playground run not found", 404)
    return row


@router.get("/runs")
def list_runs(
    db: DbSession,
    principal: ViewerAuth,
    trace_id: Annotated[str | None, Query(max_length=64)] = None,
    span_id: Annotated[str | None, Query(max_length=32)] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LIST_LIMIT)] = DEFAULT_LIST_LIMIT,
) -> dict[str, Any]:
    stmt = select(PlaygroundRun).where(PlaygroundRun.project_id == principal.project_id)
    if trace_id is not None:
        stmt = stmt.where(PlaygroundRun.source_trace_id == trace_id)
    if span_id is not None:
        stmt = stmt.where(PlaygroundRun.source_span_id == span_id)
    rows = db.scalars(stmt.order_by(PlaygroundRun.created_at.desc(), PlaygroundRun.id.desc()).limit(limit)).all()
    return {"runs": [run_out(r) for r in rows], "total": len(rows)}


@router.get("/runs/{run_id}")
def get_run(run_id: str, db: DbSession, principal: ViewerAuth) -> dict[str, Any]:
    return run_out(_run(db, principal.project_id, run_id))


@router.post("/runs/{run_id}/cases", status_code=201)
def save_case(
    run_id: str, request: Request, db: DbSession, principal: MemberAuth, payload: Annotated[dict[str, Any], Body()]
) -> dict[str, Any]:
    project_id = principal.project_id
    body = parse_body(CaseCreate, payload)
    row = _run(db, project_id, run_id)
    ds = get_dataset_or_404(db, project_id, body.dataset_id)
    expected = body.expected_output
    metadata: dict[str, Any] = {"source": "playground", "playground_run_id": row.id}
    if body.result_index is not None:
        if body.result_index >= len(row.results):
            raise _bad("result_index is out of range")
        result = row.results[body.result_index]
        if result.get("status") != "ok":
            raise _bad("that model has no answer to save")
        expected = result.get("output") or ""
        metadata["model"] = result.get("model")
        metadata["simulated"] = bool(result.get("simulated"))
    messages = list(row.messages or [])
    item_input: dict[str, Any] = {**(row.variables or {}), "messages": messages}
    question = next((m["content"] for m in reversed(messages) if m.get("role") == "user" and m.get("content")), None)
    if question is not None:
        item_input["question"] = question
    context: list[str] = []
    if row.source_trace_id is not None and row.source_span_id is not None:
        found = request.app.state.span_store.get_trace(project_id, row.source_trace_id)
        if found is not None:
            _, spans = found
            span = next((s for s in spans if s.span_id == row.source_span_id), None)
            if span is not None:
                context = _retrieved_context(span, spans)
    item = DatasetItem(
        dataset_id=ds.id,
        project_id=project_id,
        input=item_input,
        expected_output=expected,
        context=context,
        metadata_=metadata,
        source_trace_id=row.source_trace_id,
        source_span_id=row.source_span_id,
    )
    db.add(item)
    db.flush()
    return item_out(item)
