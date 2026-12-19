"""scripts/check_compose.py: the real compose passes, and the ollama/local-model rules (ADR-016) bite."""

from __future__ import annotations

import copy
import importlib.util
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("check_compose", ROOT / "scripts" / "check_compose.py")
check_compose = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_compose)


@pytest.fixture
def doc():
    return yaml.safe_load((ROOT / "deploy" / "compose.yaml").read_text())


def test_repository_compose_passes(doc):
    assert check_compose.check(doc) == []


def test_ollama_service_shape(doc):
    ollama = doc["services"]["ollama"]
    assert ollama["profiles"] == ["llm"]
    assert ollama["ports"] == ["127.0.0.1:11434:11434"]
    api_env = doc["services"]["api"]["environment"]
    assert "http://ollama:11434" in api_env["MATRIX_LOCAL_MODEL_ENDPOINTS"]


@pytest.mark.parametrize(
    "mutate, needle",
    [
        (lambda d: d["services"]["ollama"].update(image="ollama/ollama:latest"), "tag fixa"),
        (lambda d: d["services"]["ollama"].update(image="ollama/ollama"), "tag fixa"),
        (lambda d: d["services"]["ollama"].pop("profiles"), "profiles"),
        (lambda d: d["services"]["ollama"].update(ports=["11434:11434"]), "127.0.0.1"),
        (lambda d: d["services"]["ollama"].update(volumes=["/tmp/x:/root/.ollama"]), "ollama-data"),
        (lambda d: d["services"]["ollama"].pop("healthcheck"), "healthcheck"),
        (lambda d: d["services"]["ollama"]["environment"].update(OLLAMA_KEEP_ALIVE="5m"), "ambiente"),
        (lambda d: d["services"]["api"]["environment"].pop("MATRIX_LOCAL_MODEL_ENDPOINTS"), "MATRIX_LOCAL_MODEL"),
        (lambda d: d["services"]["worker"].update(depends_on=["ollama"]), "depender de ollama"),
    ],
)
def test_ollama_rules(doc, mutate, needle):
    d = copy.deepcopy(doc)
    mutate(d)
    errors = check_compose.check(d)
    assert any(needle in e for e in errors), errors


# --- R3: operator variables reach the containers and are documented (audit P-4), pins report (S-7) ---


@pytest.fixture
def env_example():
    return (ROOT / "deploy" / ".env.example").read_text()


def test_repository_compose_and_env_example_agree(doc, env_example):
    assert check_compose.check(doc, env_example) == []


@pytest.mark.parametrize("var", check_compose.OPERATOR_VARS)
@pytest.mark.parametrize("service", ["api", "worker"])
def test_operator_variable_missing_from_a_service_fails(doc, var, service):
    d = copy.deepcopy(doc)
    d["services"][service]["environment"].pop(var)
    assert any(var in e and service in e for e in check_compose.check(d)), var


def test_operator_variable_with_a_literal_value_fails(doc):
    d = copy.deepcopy(doc)
    d["services"]["api"]["environment"]["MATRIX_GATEWAY_LOCAL_MODELS"] = "qwen3:8b"
    assert any("MATRIX_GATEWAY_LOCAL_MODELS" in e for e in check_compose.check(d))


def test_variable_not_documented_in_env_example_fails(doc, env_example):
    stripped = "\n".join(line for line in env_example.splitlines() if "MATRIX_GATEWAY_LOCAL_MODELS" not in line)
    assert any("MATRIX_GATEWAY_LOCAL_MODELS" in e for e in check_compose.check(doc, stripped))


def test_every_operator_variable_is_in_the_readme(doc):
    readme = (ROOT / "README.md").read_text()
    missing = [v for v in check_compose.OPERATOR_VARS if v not in readme]
    assert not missing, missing


def test_compose_operator_defaults_match_the_code(doc):
    from matrix_server.config import Settings
    from matrix_server.gateway.local_catalog import GatewayLocalSettings

    env = doc["services"]["api"]["environment"]

    def default(var: str) -> str:
        return env[var].split(":-", 1)[1].rstrip("}")

    fields = Settings.model_fields  # the class defaults: the test environment overrides some by variable
    assert int(default("MATRIX_DATA_SET_MAX_FILES")) == fields["data_set_max_files"].default
    assert int(default("MATRIX_DATA_SET_MAX_PROJECT_FILES")) == fields["data_set_max_project_files"].default
    assert float(default("MATRIX_VECTOR_CACHE_SECONDS")) == fields["vector_cache_seconds"].default
    assert float(default("MATRIX_GATEWAY_LOCAL_TIMEOUT_SECONDS")) == GatewayLocalSettings().local_timeout_seconds
    assert float(default("MATRIX_GATEWAY_LOCAL_STREAM_IDLE_SECONDS")) == GatewayLocalSettings().local_stream_idle_seconds
    assert default("MATRIX_API_DOCS") == "false"  # the stack keeps /docs off


def test_unpinned_images_report(doc):
    unpinned = check_compose.unpinned_images(doc)
    assert "rustfs/rustfs:latest" in unpinned and "pgvector/pgvector:pg16" in unpinned
    pinned = copy.deepcopy(doc)
    pinned["services"]["postgres"]["image"] = "pgvector/pgvector:pg16@sha256:" + "a" * 64
    assert "pgvector/pgvector:pg16@sha256:" + "a" * 64 not in check_compose.unpinned_images(pinned)
    assert not any("@sha256:" in i for i in check_compose.unpinned_images(pinned))
