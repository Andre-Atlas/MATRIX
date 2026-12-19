"""One place that decides whether a live-Ollama test runs or skips (audit T-14).

Two distinct, exact skip reasons, both listed in `scripts/check_skips.py`:
- "Ollama not available": the local model server does not answer;
- "Ollama model not available": it answers, but a model the test needs is not pulled.

The skip is reported at the calling test's location, not at this helper (Z1 do Ciclo 5, AND-83):
`scripts/check_skips.py` matches (file, reason), so a helper-located skip would let any file skip by
lack of Ollama under the helper's entry.
"""

from __future__ import annotations

import os

import pytest

DEFAULT_URL = "http://127.0.0.1:11434"


def pulled_models(url: str, *, timeout: float = 3.0) -> set[str]:
    import httpx

    try:
        resp = httpx.get(f"{url}/api/tags", timeout=timeout, trust_env=False)
        return {m["name"] for m in resp.json().get("models", [])}
    except Exception:  # noqa: BLE001 - an unreachable or non-Ollama server means "no models"
        return set()


def model_pulled(model: str, names: set[str]) -> bool:
    if model in names or f"{model}:latest" in names:
        return True
    return ":" not in model and any(n.split(":")[0] == model for n in names)


def _skip_at_test(reason: str) -> None:
    """`pytest.skip`, reported at the test item's location instead of this file's (as pytest does for a
    skip raised in a fixture)."""
    raise pytest.skip.Exception(reason, _use_item_location=True)


def require_ollama(monkeypatch, models: tuple[str, ...] = (), *, timeout: float = 3.0) -> str:
    """Point the local-model settings at Ollama, skip if it (or a needed model) is missing; return its URL."""
    from matrix_server import egress

    url = os.environ.get("MATRIX_LOCAL_LLM_URL") or os.environ.get("MATRIX_TEST_OLLAMA_URL") or DEFAULT_URL
    monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", os.environ.get("MATRIX_LOCAL_MODEL_ENDPOINTS") or url)
    monkeypatch.setenv("MATRIX_LOCAL_LLM_URL", url)
    if not egress.local_llm_available(timeout=timeout):
        _skip_at_test("Ollama not available")
    if models:
        names = pulled_models(url, timeout=timeout)
        missing = [m for m in models if not model_pulled(m, names)]
        if missing:
            print(f"Ollama model not available: {', '.join(missing)} (ollama pull ...)")
            _skip_at_test("Ollama model not available")
    return url
