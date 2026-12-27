"""The tools that create something. Registered only with `--write`, and only additions: nothing here deletes, overwrites,
promotes or changes what already exists, and every model call goes to the Ollama of this machine (ADR-023)."""

from __future__ import annotations

from typing import Annotated, Any

from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field

from matrix_mcp.api import MatrixApi, render, seg, shorten
from matrix_mcp.toolbox import Toolbox

ADD = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False)
LOCAL_PROVIDER = "ollama"
MODEL_TIMEOUT_SECONDS = 120


class Variant(BaseModel):
    """One prompt on one local model."""

    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1, max_length=100, description="short name shown in the results")
    model: str = Field(min_length=1, max_length=200, description="local Ollama tag, such as qwen2.5:7b")
    template: str | None = Field(default=None, description="prompt text with {{variables}} of the dataset's input")
    prompt_name: str | None = Field(default=None, description="or a registered prompt...")
    prompt_version: int | None = Field(default=None, ge=1, description="...and its version")
    params: dict[str, Any] = Field(default_factory=dict, description="model parameters, such as temperature")

    def to_api(self) -> dict[str, Any]:
        if (self.template is None) == (self.prompt_name is None):
            raise ToolError(f"variant {self.label!r}: give either template or prompt_name")
        if self.template is not None:
            prompt: dict[str, Any] = {"template": self.template, "type": "text"}
        elif self.prompt_version is None:
            raise ToolError(f"variant {self.label!r}: prompt_name needs prompt_version")
        else:
            prompt = {"name": self.prompt_name, "version": self.prompt_version}
        model = {"provider": LOCAL_PROVIDER, "name": self.model, "params": self.params}
        return {"label": self.label, "prompt": prompt, "model": model}


class Metric(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: str = Field(description="such as exact_match, contains, answer_relevancy; an unknown one lists those available")
    name: str | None = None
    params: dict[str, Any] | None = None
    threshold: float | None = None


def register(box: Toolbox, api: MatrixApi) -> None:
    def tool(title: str) -> Any:
        return box.add(title, ADD)

    @tool("Create a dataset")
    def create_dataset(name: str, description: str | None = None) -> str:
        """Create an empty evaluation dataset. Add cases with add_dataset_item or add_trace_to_dataset."""
        return render(api.post("/api/v1/datasets", {"name": name, "description": description}))

    @tool("Add a case to a dataset")
    def add_dataset_item(
        dataset_id: str,
        input: Annotated[dict[str, Any], Field(description='such as {"question": "..."}')],
        expected_output: str | None = None,
        context: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> str:
        """Add one case to a dataset."""
        body = {
            "input": input, "expected_output": expected_output, "context": context or [], "metadata": metadata or {}
        }
        return render(shorten(api.post(f"/api/v1/datasets/{seg(dataset_id)}/items", body), 500))

    @tool("Turn a trace into a dataset case")
    def add_trace_to_dataset(dataset_id: str, trace_id: str, span_id: str | None = None) -> str:
        """Save a real call as a dataset case (the root span, or `span_id`): its input, its output as the expected answer
        and the documents it retrieved. Useful to turn a production failure into a regression test. The case expects
        what the model answered, right or wrong: tell the person when that answer is the wrong one."""
        body = {"trace_id": trace_id, "span_id": span_id}
        return render(shorten(api.post(f"/api/v1/datasets/{seg(dataset_id)}/items/from-span", body), 500))

    @tool("Score a trace")
    def score_trace(
        trace_id: str,
        name: Annotated[str, Field(description="what is being judged, such as correctness")],
        value: float,
        comment: str | None = None,
        span_id: str | None = None,
    ) -> str:
        """Attach a score to a trace, recorded as given by a language model. It may fire the project's alert rules."""
        body = {
            "trace_id": trace_id, "span_id": span_id, "name": name, "value": value, "comment": comment, "source": "llm"
        }
        return render(api.post("/api/v1/scores", body))

    @tool("Create a prompt version")
    def create_prompt_version(
        name: str,
        template: Annotated[str | None, Field(description="text of the prompt, with {{variables}}")] = None,
        messages: Annotated[
            list[dict[str, str]] | None, Field(description="or, for a chat prompt, its messages [{role, content}]")
        ] = None,
        commit_message: Annotated[str | None, Field(description="what changed and why")] = None,
        config: Annotated[dict[str, Any] | None, Field(description="such as model and temperature")] = None,
    ) -> str:
        """Register a new version of a prompt (or its first). It gets no label, so what is in production does not change:
        promoting it is done by the person, in the web."""
        if (template is None) == (messages is None):
            raise ToolError("give either template or messages")
        body = {
            "name": name,
            "type": "text" if messages is None else "chat",
            "template": template if messages is None else messages,
            "config": config or {},
            "commit_message": commit_message,
        }
        return render(api.post("/api/v1/prompts", body))

    @tool("Run an experiment on local models")
    def create_experiment(
        name: str,
        dataset_id: str,
        variants: Annotated[list[Variant], Field(min_length=1, max_length=10)],
        metrics: Annotated[list[Metric], Field(min_length=1, max_length=20)],
        baseline_experiment_id: Annotated[
            str | None, Field(description="finished experiment on the same dataset to compare with")
        ] = None,
    ) -> str:
        """Run prompts and models over a dataset and score the answers, in the background, on this machine's Ollama. It uses
        the machine for as long as cases x variants take. Follow it with get_experiment."""
        body = {
            "name": name,
            "dataset_id": dataset_id,
            "variants": [v.to_api() for v in variants],
            "metrics": [m.model_dump(exclude_none=True) for m in metrics],
            "baseline_experiment_id": baseline_experiment_id,
        }
        return render(api.post("/api/v1/experiments", body))

    @tool("Try a prompt on local models")
    def run_playground(
        models: Annotated[list[str], Field(min_length=1, max_length=4, description="local Ollama tags")],
        message: Annotated[str | None, Field(description="what to ask; or use prompt_name, or a span")] = None,
        system: str | None = None,
        prompt_name: str | None = None,
        prompt_version: Annotated[int | None, Field(ge=1)] = None,
        variables: dict[str, str] | None = None,
        trace_id: Annotated[str | None, Field(description="with span_id: replay that LLM call")] = None,
        span_id: str | None = None,
        temperature: Annotated[float | None, Field(ge=0, le=2)] = None,
        max_tokens: Annotated[int | None, Field(ge=1, le=8192)] = None,
    ) -> str:
        """Ask up to 4 local models the same thing and wait for the answers, side by side with time and tokens: a message, a
        registered prompt with its variables, or a past LLM call. The run stays in the playground's history."""
        if message is not None and prompt_name is not None:
            raise ToolError("give message or prompt_name, not both")
        if (trace_id is None) != (span_id is None):
            raise ToolError("to replay a call give both trace_id and span_id")
        if system is not None and message is None:
            raise ToolError("system goes with message")
        body: dict[str, Any] = {
            "models": [{"model": m, "provider": LOCAL_PROVIDER} for m in models],
            "variables": variables or {},
            "temperature": temperature,
            "max_tokens": max_tokens,
            "timeout_seconds": MODEL_TIMEOUT_SECONDS,
        }
        if message is not None:
            head = [{"role": "system", "content": system}] if system is not None else []
            body["messages"] = [*head, {"role": "user", "content": message}]
        if prompt_name is not None:
            body["prompt"] = {"name": prompt_name, "version": prompt_version}
        if trace_id is not None:
            body["span"] = {"trace_id": trace_id, "span_id": span_id}
        # The server may run the models one after another, so the wait covers all of them.
        found = api.post("/api/v1/playground/runs", body, timeout=MODEL_TIMEOUT_SECONDS * len(models) + 30)
        return render({"id": found["id"], "params": found["params"], "results": shorten(found["results"], 8_000)})

    @tool("Judge an experiment again")
    def rejudge_experiment(experiment_id: str, name: str | None = None) -> str:
        """Score the stored answers of a finished experiment again with the current judge, as a new experiment. The original
        stays as it is. Use it when get_experiment says the baseline cannot be compared because the judge changed."""
        body = {"name": name} if name else {}
        return render(api.post(f"/api/v1/experiments/{seg(experiment_id)}/rejudge", body))
