"""Servable registry versions (S1, ciclo 9, AND-108).

A registered version records an artifact and a `lora_config`, but nothing said how to call it. A version
is *served* once it is bound to a model on the operator's local model server (Ollama): the provider, the
local model name (tag) and the digest Ollama reports for it.

The server never creates models on Ollama (ADR-016 stays as it is): the operator runs `serve-version`
on their own machine (SDK, `matrix_sdk.serving.serve_version`), which builds the Modelfile, runs
`ollama create` there and then calls the binding API. The server only checks that the tag exists, through
the inference routes ADR-016 already allows (`GET /api/tags`, `POST /api/show`), with `local_model_client`.

`resolve_served(db, project_id, "name@alias")` turns a registry reference into the tag to call; the gateway
(G1) and the real evaluation (A1) build on it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from matrix_server.egress.local_models import local_model_client, resolve_local_model_base_url
from matrix_server.egress.policy import EgressError
from matrix_server.gateway.local_catalog import is_cloud_model
from matrix_server.storage.models import ModelAlias, ModelVersion, RegisteredModel

SERVING_PROVIDERS = frozenset({"ollama"})
# Same shape the judge and benchmarks accept for an Ollama model name (`name[:tag]`, optional namespace).
SERVING_MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}$")
DIGEST_RE = re.compile(r"^(?:sha256:)?[0-9a-f]{12,64}$")
_PROBE_TIMEOUT_SECONDS = 10.0
_MAX_LISTING_BYTES = 5_000_000
_REF_TARGET_RE = re.compile(r"^[A-Za-z0-9_-]{1,50}$")


class ServingError(Exception):
    """A binding or a resolution that cannot be done. `code` maps to the HTTP status; `str()` is safe to show."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


@dataclass(frozen=True)
class ServedTarget:
    model_id: str
    model_name: str
    version: int
    alias: str | None
    provider: str
    model: str
    digest: str | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "model_id": self.model_id,
            "model_name": self.model_name,
            "version": self.version,
            "alias": self.alias,
            "provider": self.provider,
            "model": self.model,
            "digest": self.digest,
        }


def normalize_tag(name: str) -> str:
    """Ollama's canonical name: lowercase, `:latest` when no tag is given."""
    lowered = name.strip().lower()
    last = lowered.rsplit("/", 1)[-1]
    return lowered if ":" in last else f"{lowered}:latest"


def normalize_digest(digest: str | None) -> str | None:
    if digest is None:
        return None
    return digest.strip().lower().removeprefix("sha256:")


def validate_serving_model(provider: str, model: str) -> str:
    if provider not in SERVING_PROVIDERS:
        raise ServingError("invalid", f"provider must be one of {sorted(SERVING_PROVIDERS)}")
    name = model.strip()
    if not SERVING_MODEL_RE.match(name):
        raise ServingError("invalid", "model must be an Ollama model name such as 'my-model:v1'")
    if is_cloud_model(name):
        raise ServingError("invalid", "Ollama cloud models run outside this machine and cannot be served")
    return name


def check_ollama_tag(model: str, *, project_id: str | None = None, session_factory=None) -> str | None:
    """Digest of `model` on the configured local Ollama, or `ServingError`.

    `GET /api/tags` first (it carries the digest); if the server does not list models that way,
    `POST /api/show` only proves the tag exists. Both are inference routes ADR-016 allows.
    """
    base = resolve_local_model_base_url()
    if base is None:
        raise ServingError(
            "unavailable",
            "no local model server configured (MATRIX_LOCAL_MODEL_ENDPOINTS and MATRIX_LOCAL_LLM_URL)",
        )
    client = local_model_client(
        purpose="model",
        project_id=project_id,
        session_factory=session_factory,
        timeout=_PROBE_TIMEOUT_SECONDS,
        max_response_bytes=_MAX_LISTING_BYTES,
    )
    wanted = normalize_tag(model)
    try:
        resp = client.get(base + "/api/tags")
    except EgressError as exc:
        raise ServingError("unavailable", f"local model server unreachable ({exc.reason})") from exc
    if resp.is_success:
        try:
            rows = resp.json().get("models") or []
        except (ValueError, AttributeError) as exc:
            raise ServingError("unavailable", "local model server returned an unexpected model list") from exc
        for row in rows:
            if not isinstance(row, dict):
                continue
            name = row.get("name") or row.get("model")
            if isinstance(name, str) and normalize_tag(name) == wanted:
                digest = row.get("digest")
                return normalize_digest(digest) if isinstance(digest, str) and DIGEST_RE.match(digest) else None
        raise ServingError("not_found", _missing_message(model))
    try:
        show = client.post(base + "/api/show", json={"model": model})
    except EgressError as exc:
        raise ServingError("unavailable", f"local model server unreachable ({exc.reason})") from exc
    if show.status_code == 404:
        raise ServingError("not_found", _missing_message(model))
    if not show.is_success:
        raise ServingError("unavailable", f"local model server answered HTTP {show.status_code} to /api/show")
    return None


def _missing_message(model: str) -> str:
    shown = model[:80]
    return (
        f"model '{shown}' does not exist on the local Ollama; create it on the operator's machine first "
        f"(`serve-version` in the SDK, or `ollama create {shown} -f Modelfile`)"
    )


def version_serving(mv: ModelVersion) -> dict[str, Any] | None:
    if not mv.serving_provider or not mv.serving_model:
        return None
    return {
        "provider": mv.serving_provider,
        "model": mv.serving_model,
        "digest": mv.serving_digest,
        "bound_at": mv.serving_bound_at,
        "bound_by": mv.serving_bound_by,
    }


def parse_ref(ref: str) -> tuple[str, str]:
    """`name@alias` or `name@<version>` -> (name, alias-or-version)."""
    name, sep, target = ref.strip().rpartition("@")
    name = name.strip()
    if not sep or not name or len(name) > 200 or not _REF_TARGET_RE.match(target):
        raise ServingError("invalid", "ref must be '<model name>@<alias>' or '<model name>@<version>'")
    return name, target


def resolve_served(db: Session, project_id: str, ref: str) -> ServedTarget:
    """The served tag behind `name@alias` (or `name@3`) in `project_id`.

    `not_found` if the model, alias or version does not exist in this project; `not_served` if the version
    it points to has no serving binding. No fallback to another version.
    """
    name, target = parse_ref(ref)
    model = db.scalars(
        select(RegisteredModel).where(RegisteredModel.project_id == project_id, RegisteredModel.name == name)
    ).first()
    if model is None:
        raise ServingError("not_found", "registered model not found")
    alias: str | None = None
    if target.isdigit():
        version = int(target)
    else:
        alias = target.lower()
        row = db.scalars(
            select(ModelAlias).where(
                ModelAlias.project_id == project_id, ModelAlias.model_id == model.id, ModelAlias.alias == alias
            )
        ).first()
        if row is None:
            raise ServingError("not_found", f"alias '@{alias}' not found")
        version = row.version
    mv = db.scalars(
        select(ModelVersion).where(
            ModelVersion.project_id == project_id,
            ModelVersion.model_id == model.id,
            ModelVersion.version == version,
        )
    ).first()
    if mv is None:
        raise ServingError("not_found", "model version not found")
    if not mv.serving_provider or not mv.serving_model:
        raise ServingError(
            "not_served",
            f"version {version} of '{model.name}' is not served; bind it to a local model first",
        )
    return ServedTarget(
        model_id=model.id,
        model_name=model.name,
        version=mv.version,
        alias=alias,
        provider=mv.serving_provider,
        model=mv.serving_model,
        digest=mv.serving_digest,
    )


__all__ = [
    "SERVING_PROVIDERS",
    "ServedTarget",
    "ServingError",
    "check_ollama_tag",
    "normalize_digest",
    "normalize_tag",
    "parse_ref",
    "resolve_served",
    "validate_serving_model",
    "version_serving",
]
