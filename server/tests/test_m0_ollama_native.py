"""Ciclo 9 M0 (AND-112): Ollama nativo no Mac por host.docker.internal, sem abrir saída para outro host.

deploy/compose.ollama-native.yaml troca o padrão das duas URLs do servidor de modelo de api e worker para
`http://host.docker.internal:11434`. Aqui: o arquivo é o que scripts/check_compose.py aceita, o .env.example não
fixa mais a URL do contêiner, e com o padrão nativo a exceção de saída do ADR-016 chega ao Ollama do host (o nome
resolve para o endereço privado do Docker Desktop) mas continua recusando endereço público, outro host, outra porta,
a API de administração do Ollama e o cliente de URLs de usuário. O DNS é simulado com `set_resolver_for_tests`.
"""

from __future__ import annotations

import copy
import importlib.util
import os
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from matrix_server import egress
from matrix_server.egress import (
    EgressError,
    LocalModelSettings,
    check_local_url,
    egress_client,
    local_llm_available,
    local_model_client,
    parse_local_endpoints,
    resolve_local_model_base_url,
)
from matrix_server.storage import models  # noqa: F401  (register tables)
from matrix_server.storage.db import Base, make_engine, make_session_factory
from matrix_server.storage.models import Project

yaml = pytest.importorskip("yaml")

ROOT = Path(__file__).resolve().parents[2]
NATIVE = ROOT / "deploy" / "compose.ollama-native.yaml"
_spec = importlib.util.spec_from_file_location("check_compose", ROOT / "scripts" / "check_compose.py")
check_compose = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_compose)

HOST = "host.docker.internal"
DOCKER_DESKTOP_HOST_IP = "192.168.65.254"  # what host.docker.internal resolves to in Docker Desktop for Mac


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for name in list(os.environ):
        if name.startswith(("MATRIX_EGRESS_", "MATRIX_LOCAL_")):
            monkeypatch.delenv(name)
    yield
    egress.set_resolver_for_tests(None)
    egress.set_dialer_for_tests(None)


@pytest.fixture
def native():
    return yaml.safe_load(NATIVE.read_text())


def _default(value: str) -> str:
    return value.split(":-", 1)[1].rstrip("}")


def _native_settings(native) -> LocalModelSettings:
    env = native["services"]["api"]["environment"]
    return LocalModelSettings(
        local_model_endpoints=_default(env["MATRIX_LOCAL_MODEL_ENDPOINTS"]),
        local_llm_url=_default(env["MATRIX_LOCAL_LLM_URL"]),
    )


# --- the override file -------------------------------------------------------------------------------


def test_native_override_passes_the_compose_check(native):
    assert check_compose.check_native_override(native) == []


def test_native_override_points_api_and_worker_at_the_host(native):
    for name in ("api", "worker"):
        env = native["services"][name]["environment"]
        assert env["MATRIX_LOCAL_MODEL_ENDPOINTS"] == "${MATRIX_LOCAL_MODEL_ENDPOINTS:-http://host.docker.internal:11434}"
        assert env["MATRIX_LOCAL_LLM_URL"] == "${MATRIX_LOCAL_LLM_URL:-http://host.docker.internal:11434}"
        assert native["services"][name]["extra_hosts"] == ["host.docker.internal:host-gateway"]


@pytest.mark.parametrize(
    "mutate, needle",
    [
        (lambda d: d["services"]["api"]["environment"].update(MATRIX_EGRESS_ALLOW_PRIVATE="true"), "só pode definir"),
        (lambda d: d["services"]["worker"]["environment"].update(
            MATRIX_LOCAL_MODEL_ENDPOINTS="${MATRIX_LOCAL_MODEL_ENDPOINTS:-http://host.docker.internal:11434,http://10.0.0.5:11434}"
        ), "deve ser"),
        (lambda d: d["services"]["api"]["environment"].update(
            MATRIX_LOCAL_LLM_URL="http://host.docker.internal:11434"
        ), "deve ser"),
        (lambda d: d["services"]["api"].update(extra_hosts=["host.docker.internal:203.0.113.9"]), "extra_hosts"),
        (lambda d: d["services"]["api"].update(ports=["0.0.0.0:8000:8000"]), "só pode ter"),
        (lambda d: d["services"]["worker"].update(network_mode="host"), "só pode ter"),
        (lambda d: d["services"].update(ollama={"image": "ollama/ollama:latest"}), "só api e worker"),
        (lambda d: d["services"].pop("worker"), "falta o serviço worker"),
        (lambda d: d.update(volumes={"x": {}}), "só a chave services"),
    ],
)
def test_native_override_rules_bite(native, mutate, needle):
    d = copy.deepcopy(native)
    mutate(d)
    errors = check_compose.check_native_override(d)
    assert any(needle in e for e in errors), errors


def test_env_example_leaves_the_platform_default_in_place():
    # A value here would win over both defaults (container on Linux, native on the Mac): the two stay empty.
    example = (ROOT / "deploy" / ".env.example").read_text().splitlines()
    for key in ("MATRIX_LOCAL_MODEL_ENDPOINTS", "MATRIX_LOCAL_LLM_URL"):
        assert f"{key}=" in example, key


def test_base_compose_still_defaults_to_the_container():
    # Linux (and CI) unchanged: without the override, api/worker still reach the ollama service.
    doc = yaml.safe_load((ROOT / "deploy" / "compose.yaml").read_text())
    for name in ("api", "worker"):
        env = doc["services"][name]["environment"]  # the worker's merges the api's (`<<: *server-env`)
        assert _default(env["MATRIX_LOCAL_MODEL_ENDPOINTS"]) == "http://ollama:11434"
        assert _default(env["MATRIX_LOCAL_LLM_URL"]) == "http://ollama:11434"


def test_makefile_defaults_to_native_on_macos_only():
    makefile = (ROOT / "Makefile").read_text()
    assert "MATRIX_OLLAMA ?= $(if $(filter Darwin,$(UNAME_S)),native,container)" in makefile
    assert "-f deploy/compose.ollama-native.yaml" in makefile


@pytest.mark.parametrize("mode, native_file", [("native", True), ("container", False)])
def test_observability_up_keeps_the_ollama_of_make_up(tmp_path, mode, native_file):
    """Z1 of ciclo 8, P1-01: the guide called the compose without the native file, so turning Prometheus on recreated
    api and worker pointing at the container's Ollama, which does not run on the Mac."""
    (tmp_path / "deploy").mkdir()
    (tmp_path / "deploy" / ".env").write_text("")
    result = subprocess.run(
        ["make", "-n", "-C", str(tmp_path), "-f", str(ROOT / "Makefile"), "observability-up", f"MATRIX_OLLAMA={mode}"],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr
    up = [line for line in result.stdout.splitlines() if line.startswith("docker compose") and line.endswith("up -d")]
    assert len(up) == 1 and "--profile observability" in up[0]
    assert ("-f deploy/compose.ollama-native.yaml" in up[0]) is native_file
    assert "docker compose -f deploy/compose.yaml --profile observability" not in (ROOT / "docs" / "local.md").read_text()


# --- egress with the native default (ADR-016) --------------------------------------------------------


def test_native_default_is_a_listed_endpoint(native):
    settings = _native_settings(native)
    assert parse_local_endpoints(settings.local_model_endpoints) == parse_local_endpoints(f"http://{HOST}:11434")
    assert resolve_local_model_base_url(settings) == f"http://{HOST}:11434"


@pytest.mark.parametrize("path", ["/api/chat", "/api/generate", "/api/embed", "/api/tags", "/v1/chat/completions"])
def test_host_docker_internal_resolving_to_docker_desktop_is_allowed(native, path):
    egress.set_resolver_for_tests(lambda host, port: [DOCKER_DESKTOP_HOST_IP] if host == HOST else [])
    endpoints = parse_local_endpoints(_native_settings(native).local_model_endpoints)
    target = check_local_url(f"http://{HOST}:11434{path}", endpoints=endpoints, purpose="model")
    assert target.ip == DOCKER_DESKTOP_HOST_IP


@pytest.mark.parametrize("ip", ["93.184.216.34", "8.8.8.8"])
def test_host_docker_internal_resolving_to_a_public_address_is_refused(native, ip):
    # A hijacked or misconfigured name must not carry prompts off the machine.
    egress.set_resolver_for_tests(lambda host, port: [ip])
    endpoints = parse_local_endpoints(_native_settings(native).local_model_endpoints)
    with pytest.raises(EgressError) as exc:
        check_local_url(f"http://{HOST}:11434/api/chat", endpoints=endpoints, purpose="model")
    assert exc.value.reason == "public_address"


@pytest.mark.parametrize("ip", ["169.254.169.254", "0.0.0.0"])
def test_host_docker_internal_resolving_to_metadata_or_unspecified_is_refused(native, ip):
    egress.set_resolver_for_tests(lambda host, port: [ip])
    endpoints = parse_local_endpoints(_native_settings(native).local_model_endpoints)
    with pytest.raises(EgressError):
        check_local_url(f"http://{HOST}:11434/api/chat", endpoints=endpoints, purpose="model")


@pytest.mark.parametrize(
    "url, reason",
    [
        ("http://ollama:11434/api/chat", "local_endpoint_not_allowed"),
        ("http://127.0.0.1:11434/api/chat", "local_endpoint_not_allowed"),
        (f"http://{HOST}:11435/api/chat", "local_endpoint_not_allowed"),
        (f"https://{HOST}:11434/api/chat", "local_endpoint_not_allowed"),
        (f"http://{HOST}:22/", "local_endpoint_not_allowed"),
        (f"http://{HOST}:11434/api/pull", "local_path_not_allowed"),
        (f"http://{HOST}:11434/api/create", "local_path_not_allowed"),
        (f"http://{HOST}:11434/api/delete", "local_path_not_allowed"),
        (f"http://{HOST}:11434/api/blobs/sha256:abc", "local_path_not_allowed"),
    ],
)
def test_native_default_opens_no_other_host_port_or_admin_path(native, url, reason):
    egress.set_resolver_for_tests(lambda host, port: [DOCKER_DESKTOP_HOST_IP])
    endpoints = parse_local_endpoints(_native_settings(native).local_model_endpoints)
    with pytest.raises(EgressError) as exc:
        check_local_url(url, endpoints=endpoints, purpose="model")
    assert exc.value.reason == reason


def test_native_default_serves_only_model_purposes(native):
    egress.set_resolver_for_tests(lambda host, port: [DOCKER_DESKTOP_HOST_IP])
    endpoints = parse_local_endpoints(_native_settings(native).local_model_endpoints)
    with pytest.raises(EgressError) as exc:
        check_local_url(f"http://{HOST}:11434/api/chat", endpoints=endpoints, purpose="webhook")
    assert exc.value.reason == "purpose_not_allowed"


@pytest.fixture
def factory(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path}/m0.db")
    Base.metadata.create_all(engine)
    f = make_session_factory(engine)
    with f() as s:
        s.add(Project(id="p1", name="p1"))
        s.commit()
    yield f
    engine.dispose()


@pytest.mark.parametrize("purpose", ["webhook", "model"])
def test_user_url_client_still_refuses_host_docker_internal(native, factory, monkeypatch, purpose):
    # The native default only widens the local-model client; a user URL aimed at the host stays blocked.
    monkeypatch.setenv("MATRIX_LOCAL_MODEL_ENDPOINTS", _native_settings(native).local_model_endpoints)
    monkeypatch.setenv("MATRIX_EGRESS_MODE", "public")
    monkeypatch.setenv("MATRIX_EGRESS_ALLOWED_PORTS", "11434")
    egress.set_resolver_for_tests(lambda host, port: [DOCKER_DESKTOP_HOST_IP])
    client = egress_client(project_id="p1", session_factory=factory, purpose=purpose)
    with pytest.raises(EgressError) as exc:
        client.get(f"http://{HOST}:11434/api/tags")
    assert exc.value.reason == "private_address"


class _Tags(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        body = b'{"models": [{"name": "qwen2.5:7b"}]}' if self.path == "/api/tags" else b"nope"
        self.send_response(200 if self.path == "/api/tags" else 404)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def test_compose_reaches_the_native_ollama_through_host_docker_internal(native):
    # End to end: the name resolves to Docker Desktop's host address and the pinned connection lands on the
    # host's model server (played by a local HTTP server; the dialer maps the validated IP to it).
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Tags)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        port = srv.server_address[1]
        egress.set_resolver_for_tests(lambda host, p: [DOCKER_DESKTOP_HOST_IP] if host == HOST else [])
        egress.set_dialer_for_tests(lambda ip, p: ("127.0.0.1", port) if ip == DOCKER_DESKTOP_HOST_IP else (ip, p))
        settings = _native_settings(native)
        assert local_llm_available(timeout=5, settings=settings)
        client = local_model_client(purpose="model", timeout=5, settings=settings)
        assert client.get(f"http://{HOST}:11434/api/tags").json()["models"][0]["name"] == "qwen2.5:7b"
    finally:
        srv.shutdown()
        srv.server_close()
