"""Which local models the gateway may call (ADR-016, C3 review LOW 8, L2).

Model names are checked against the operator's configuration (C3 review, LOW 8): the configured chat,
embedding and vision models (`MATRIX_LOCAL_*_MODEL`) plus `MATRIX_GATEWAY_LOCAL_MODELS` (comma
separated). Ollama `*-cloud` models, which forward to ollama.com, are always refused. `local` (or
`ollama/local`) means the configured chat model for chat and the embedding model for embeddings, and
`ollama/<name>` selects the provider explicitly.
"""

from __future__ import annotations

import re
from contextvars import ContextVar
from typing import Literal

from fastapi import HTTPException
from pydantic_settings import BaseSettings, SettingsConfigDict

from matrix_server.egress.local_models import get_local_model_settings

LOCAL_ENDPOINTS_ENV = "MATRIX_LOCAL_MODEL_ENDPOINTS"
OLLAMA_PREFIX = "ollama/"
LOCAL_ALIAS = "local"
_MODEL_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}$")

# Project of the request being served, for the `egress.request` audit rows of the local client.
current_project_id: ContextVar[str | None] = ContextVar("gateway_current_project_id", default=None)


class GatewayLocalSettings(BaseSettings):
    """Operator settings of the gateway's local provider. Never derived from request data."""

    model_config = SettingsConfigDict(env_prefix="MATRIX_GATEWAY_")

    local_models: str = ""  # extra allowed local model names, comma separated
    local_timeout_seconds: float = 300.0  # CPU inference is slow: generous total deadline
    local_stream_idle_seconds: float = 120.0  # max wait between two stream chunks
    served_ref_cache_seconds: float = 2.0  # `matrix/<model>@<alias>` resolutions (G1, ciclo 9); 0 = no cache


def _strip_latest(name: str) -> str:
    return name.removesuffix(":latest")


def is_cloud_model(name: str) -> bool:
    """Ollama cloud models (`gpt-oss:120b-cloud`, `deepseek-v3.1:671b-cloud`, `foo:cloud`) run on
    ollama.com: prompts would leave the machine."""
    lowered = name.lower()
    base, _, tag = lowered.partition(":")
    return base.endswith("-cloud") or tag == "cloud" or tag.endswith("-cloud")


def local_model_names() -> list[str]:
    """Allowed local model names: the configured chat, embedding and vision models plus extras."""
    s = get_local_model_settings()
    extras = [m.strip() for m in GatewayLocalSettings().local_models.split(",") if m.strip()]
    names = [s.local_chat_model, s.local_embed_model, s.local_vision_model, *extras]
    out: list[str] = []
    for n in names:
        n = n.strip()
        if n and _MODEL_NAME_RE.match(n) and not is_cloud_model(n) and n not in out:
            out.append(n)
    return out


def is_local_model_request(model: str) -> bool:
    """True when `model` names the local provider: `ollama/...`, `local`, or an allowed local name."""
    if not model:
        return False
    if model.startswith(OLLAMA_PREFIX) or model == LOCAL_ALIAS:
        return True
    allowed = {_strip_latest(n) for n in local_model_names()}
    return _strip_latest(model) in allowed


def resolve_local_model(model: str, kind: Literal["chat", "embedding"] = "chat") -> str:
    """The local model name to send upstream, or HTTP 400 `model_not_allowed`."""
    name = (model or "").strip()
    name = name.removeprefix(OLLAMA_PREFIX)
    if name in ("", LOCAL_ALIAS):
        s = get_local_model_settings()
        name = s.local_embed_model if kind == "embedding" else s.local_chat_model
    if not _MODEL_NAME_RE.match(name) or is_cloud_model(name):
        raise _not_allowed(name)
    allowed = {_strip_latest(n) for n in local_model_names()}
    if _strip_latest(name) not in allowed:
        raise _not_allowed(name)
    return name


def _not_allowed(name: str) -> HTTPException:
    shown = name if _MODEL_NAME_RE.match(name or "") else "(invalid)"
    return HTTPException(
        status_code=400,
        detail={
            "code": "model_not_allowed",
            "message": (
                f"Local model '{shown}' is not allowed. Allowed: {', '.join(local_model_names())}. "
                "The operator adds models with MATRIX_GATEWAY_LOCAL_MODELS; '*-cloud' models are refused."
            ),
        },
    )


