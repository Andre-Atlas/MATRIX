"""Audit 25/12 (AND-144): traces that keep the call as `input_messages` (every gateway span) count as texts on the
vector map and in the vector drift. Before, only `input` counted, so a project that used the gateway had no map."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from opentelemetry.proto.trace.v1.trace_pb2 import Span as PbSpan
from otlp_payloads import export_request, kvs
from test_vectors_drift import client_env, local_ollama_stub  # noqa: F401 - fixtures

QUESTIONS = ["Como faço um bolo de cenoura?", "Qual a receita de feijoada?", "Quanto tempo cozinho arroz?",
             "Como tempero frango assado?", "Como faço massa de pizza?", "Receita de molho de tomate?"]
RECENT = ["Prazo do imposto de renda?", "Como declarar aluguel?", "Quem declara imposto de renda?"]


def _ingest_messages_only(client: TestClient, auth: dict[str, str]) -> None:
    now = datetime.now(UTC)
    spans = []
    for i, (text, age) in enumerate([(q, timedelta(days=3, minutes=i)) for i, q in enumerate(QUESTIONS)]
                                    + [(q, timedelta(minutes=i)) for i, q in enumerate(RECENT)]):
        ns = int((now - age).timestamp()) * 1_000_000_000
        spans.append(PbSpan(
            trace_id=bytes.fromhex(f"{0xCC00 + i:032x}"), span_id=bytes.fromhex(f"{0xDD00 + i:016x}"), name="gateway.chat_completions",
            kind=PbSpan.SPAN_KIND_CLIENT, start_time_unix_nano=ns, end_time_unix_nano=ns + 400_000_000,
            attributes=kvs({"openinference.span.kind": "LLM", "llm.input_messages.0.message.role": "user",
                            "llm.input_messages.0.message.content": text, "output.value": "ok"})))
    resp = client.post("/v1/traces", content=export_request(spans).SerializeToString(), headers={**auth, "content-type": "application/x-protobuf"})
    assert resp.status_code in (200, 202), resp.text


@pytest.fixture
def env(client_env, local_ollama_stub, monkeypatch):  # noqa: F811
    url, _state = local_ollama_stub
    monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", url)
    monkeypatch.setenv("MATRIX_LOCAL_LLM_URL", url)
    monkeypatch.setenv("MATRIX_LOCAL_EMBED_MODEL", "all-minilm")
    client, auth = client_env
    client.app.state.settings.__dict__["vector_cache_seconds"] = 0.0
    _ingest_messages_only(client, auth)
    return client, auth


def test_gateway_style_spans_reach_the_projection(env):
    client, auth = env
    got = client.get("/api/v1/vectors/projection", headers=auth).json()
    assert not got.get("insufficient_data"), got.get("insufficient_data")
    assert len(got["points"]) >= 6 and got["metadata"]["simulated"] is False


def test_gateway_style_spans_reach_the_drift(env):
    client, auth = env
    got = client.get("/api/v1/vectors/drift?reference_window_days=7&production_window_days=1", headers=auth).json()
    assert got["status"] not in ("unavailable", "insufficient_data") and not got.get("insufficient_data")
    assert got["simulated"] is False
