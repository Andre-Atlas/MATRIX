"""S1 (ciclo 9): RegistryClient.serve/unserve/resolve and the operator command `serve-version`.

`ollama create` is a recorded fake (the command runs on the operator's Mac; the V1 proves it there), the MATRIX
server and the local Ollama are `httpx.MockTransport`s.
"""

from __future__ import annotations

import hashlib
import io
import json
import subprocess
import zipfile
from pathlib import Path
from typing import Any

import httpx
import pytest

import matrix_sdk as mx
from matrix_sdk import serving
from matrix_sdk.client import MatrixError

DIGEST = "d" * 64


def _client(handler: Any) -> mx.MatrixClient:
    return mx.MatrixClient(api_key="mx_test", endpoint="https://matrix.local", transport=httpx.MockTransport(handler))


def test_registry_serve_unserve_resolve_requests() -> None:
    calls: list[tuple[str, str, Any, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        calls.append((request.method, request.url.raw_path.decode().split("?")[0], body, request.url.query.decode()))
        return httpx.Response(200, json={"ok": True})

    c = _client(handler)
    c.registry.serve("mod 1", 2, "matrix-demo:v2", digest=DIGEST)
    c.registry.unserve("mod 1", 2)
    c.registry.resolve("demo@champion")
    assert calls == [
        ("PUT", "/api/v1/models/mod%201/versions/2/serving", {"provider": "ollama", "model": "matrix-demo:v2", "digest": DIGEST}, ""),
        ("DELETE", "/api/v1/models/mod%201/versions/2/serving", None, ""),
        ("GET", "/api/v1/serving/resolve", None, "ref=demo%40champion"),
    ]


def test_default_tag() -> None:
    assert serving.default_tag("My Model (QA)", 3) == "matrix-my-model-qa:v3"
    assert serving.default_tag("***", 1) == "matrix-model:v1"
    assert serving.TAG_RE.match(serving.default_tag("Qwen2.5 LoRA", 12))


def test_build_modelfile_for_each_artifact_shape(tmp_path: Path) -> None:
    adapter = tmp_path / "adapter"
    adapter.mkdir()
    (adapter / "adapters.safetensors").write_bytes(b"x")
    mf = serving.build_modelfile(adapter, base="qwen2.5:0.5b", is_adapter=None)
    assert mf.kind == "adapter"
    assert mf.text == f"FROM qwen2.5:0.5b\nADAPTER {adapter.resolve()}\n"

    with pytest.raises(MatrixError, match="pass the base model"):
        serving.build_modelfile(adapter, base=None, is_adapter=None)
    for bad in ("qwen\nSYSTEM evil", 'qw"en', "gpt-oss:120b-cloud", "  "):
        with pytest.raises(MatrixError):
            serving.build_modelfile(adapter, base=bad, is_adapter=None)

    fused = tmp_path / "fused model"
    fused.mkdir()
    (fused / "config.json").write_text("{}")
    (fused / "model.safetensors").write_bytes(b"x")
    mf = serving.build_modelfile(fused, base=None, is_adapter=None)
    assert mf.kind == "model"
    assert mf.text == f'FROM "{fused.resolve()}"\n'  # a path with a space is quoted

    gguf = tmp_path / "m-v1.bin"
    gguf.write_bytes(b"GGUF" + b"\0" * 8)
    mf = serving.build_modelfile(gguf, base=None, is_adapter=None)
    assert mf.kind == "model" and mf.source.suffix == ".gguf"

    lora_gguf = tmp_path / "lora.gguf"
    lora_gguf.write_bytes(b"GGUF" + b"\0" * 8)
    assert serving.build_modelfile(lora_gguf, base="llama3.2:1b", is_adapter=None, lora_hint=True).kind == "adapter"

    st = tmp_path / "a-v1.bin"
    st.write_bytes(b"{}")
    mf = serving.build_modelfile(st, base="llama3.2:1b", is_adapter=None)
    assert mf.kind == "adapter" and mf.source.suffix == ".safetensors"

    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(MatrixError, match="neither an adapter nor model weights"):
        serving.build_modelfile(empty, base=None, is_adapter=False)
    other = tmp_path / "notes.txt"
    other.write_text("hi")
    with pytest.raises(MatrixError, match="unsupported artifact"):
        serving.build_modelfile(other, base="x", is_adapter=None)


def _zip(entries: dict[str, bytes], *, link: str | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
        if link is not None:
            info = zipfile.ZipInfo(link)
            info.external_attr = (0o120777 << 16)
            zf.writestr(info, "/etc/passwd")
    return buf.getvalue()


def test_safe_extract_refuses_escapes_and_links(tmp_path: Path) -> None:
    good = tmp_path / "good.zip"
    good.write_bytes(_zip({"adapter/adapters.safetensors": b"x", "adapter/adapter_config.json": b"{}"}))
    root = serving._safe_extract(good, tmp_path / "out")
    assert root.name == "adapter" and (root / "adapters.safetensors").exists()

    evil = tmp_path / "evil.zip"
    evil.write_bytes(_zip({"../../escape.txt": b"x"}))
    with pytest.raises(MatrixError, match="escapes"):
        serving._safe_extract(evil, tmp_path / "out2")
    assert not (tmp_path / "escape.txt").exists()

    linked = tmp_path / "link.zip"
    linked.write_bytes(_zip({"a.safetensors": b"x"}, link="passwd"))
    with pytest.raises(MatrixError, match="link"):
        serving._safe_extract(linked, tmp_path / "out3")


class _Fakes:
    """MATRIX server (registry + download) and the operator's Ollama, both as MockTransports."""

    def __init__(self, artifact: bytes, *, lora: dict[str, Any] | None) -> None:
        self.artifact = artifact
        self.lora = lora
        self.calls: list[tuple[str, str, Any]] = []
        self.ollama_models: list[dict[str, Any]] = []
        self.commands: list[list[str]] = []
        self.create_rc = 0

    def server(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        p, m = request.url.path, request.method
        self.calls.append((m, p, body))
        if m == "GET" and p == "/api/v1/mlops/models/mod_1":
            return httpx.Response(200, json={
                "id": "mod_1", "name": "Demo LoRA", "base_model": None, "aliases": {},
                "versions": [{"version": 1, "lora_config": self.lora}],
            })
        if m == "GET" and p == "/api/v1/models/mod_1/versions/1/files":
            sha = hashlib.sha256(self.artifact).hexdigest()
            return httpx.Response(200, json={"files": [{"url": "/api/v1/artifacts/a1/download", "sha256": sha}]})
        if m == "GET" and p == "/api/v1/artifacts/a1/download":
            return httpx.Response(200, content=self.artifact)
        if m == "PUT" and p == "/api/v1/models/mod_1/versions/1/serving":
            return httpx.Response(200, json={"version": 1, "serving": {"provider": "ollama", **body}})
        raise AssertionError(f"unexpected {m} {p}")

    def ollama(self, request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/tags"
        return httpx.Response(200, json={"models": self.ollama_models})

    def runner(self, cmd):
        self.commands.append(list(cmd))
        modelfile = Path(cmd[cmd.index("-f") + 1]).read_text()
        self.modelfile = modelfile
        if self.create_rc == 0:
            self.ollama_models.append({"name": cmd[2], "digest": DIGEST})
        return subprocess.CompletedProcess(cmd, self.create_rc, stdout="", stderr="Error: invalid adapter")


def test_serve_version_creates_on_this_machine_and_binds(tmp_path: Path) -> None:
    fakes = _Fakes(_zip({"adapters.safetensors": b"w", "adapter_config.json": b"{}"}), lora={"base_model": "qwen2.5:0.5b", "r": 8})
    out = serving.serve_version(
        "mod_1", 1, client=_client(fakes.server), runner=fakes.runner, ollama="ollama-test",
        ollama_transport=httpx.MockTransport(fakes.ollama), workdir=tmp_path,
    )
    assert out["tag"] == "matrix-demo-lora:v1"
    assert out["kind"] == "adapter" and out["base"] == "qwen2.5:0.5b"
    assert out["digest"] == DIGEST
    assert fakes.commands[0][:3] == ["ollama-test", "create", "matrix-demo-lora:v1"]
    assert fakes.modelfile.startswith("FROM qwen2.5:0.5b\nADAPTER ")
    put = [c for c in fakes.calls if c[0] == "PUT"]
    assert put == [("PUT", "/api/v1/models/mod_1/versions/1/serving",
                    {"provider": "ollama", "model": "matrix-demo-lora:v1", "digest": DIGEST})]
    assert list(tmp_path.iterdir()) == []  # downloads and Modelfile removed


def test_serve_version_stops_when_ollama_create_fails(tmp_path: Path) -> None:
    fakes = _Fakes(_zip({"adapters.safetensors": b"w"}), lora={"base_model": "qwen2.5:0.5b"})
    fakes.create_rc = 1
    with pytest.raises(MatrixError, match="invalid adapter"):
        serving.serve_version(
            "mod_1", 1, tag="mine:v1", client=_client(fakes.server), runner=fakes.runner,
            ollama_transport=httpx.MockTransport(fakes.ollama), workdir=tmp_path,
        )
    assert not [c for c in fakes.calls if c[0] == "PUT"]


def test_serve_version_refuses_a_bad_tag_before_downloading(tmp_path: Path) -> None:
    fakes = _Fakes(b"GGUF", lora=None)
    with pytest.raises(MatrixError, match="invalid Ollama tag"):
        serving.serve_version("mod_1", 1, tag="Bad Tag", client=_client(fakes.server), runner=fakes.runner, workdir=tmp_path)
    assert not fakes.commands


def test_main_reports_errors(monkeypatch, capsys) -> None:
    def boom(*args, **kwargs):
        raise MatrixError("the artifact is a LoRA adapter: pass the base model")

    monkeypatch.setattr(serving, "serve_version", boom)
    assert serving.main(["mod_1", "1"]) == 1
    assert "pass the base model" in capsys.readouterr().err

    monkeypatch.setattr(serving, "serve_version", lambda *a, **k: {
        "model_id": "mod_1", "version": 1, "tag": "t:v1", "kind": "adapter", "digest": DIGEST,
    })
    assert serving.main(["mod_1", "1", "--tag", "t:v1", "--adapter"]) == 0
    assert "served: mod_1 v1 -> t:v1" in capsys.readouterr().out


def test_registry_evaluate_and_evaluation_requests() -> None:
    """A1 (ciclo 9): the real evaluation of a served version and the read of its results."""
    calls: list[tuple[str, str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        path = request.url.raw_path.decode()
        calls.append((request.method, path, body))
        if path.endswith("/evaluate"):
            return httpx.Response(202, json={
                "status": "queued", "mode": "real", "model_id": "m1", "version": 2,
                "served": {"provider": "ollama", "model": "matrix-demo:v2", "digest": DIGEST, "version": 2},
                "benchmark_run_id": "b1", "experiment_id": "e1", "job_id": "j1", "experiment_job_id": "j2",
            })
        if path.startswith("/api/v1/benchmarks/"):
            return httpx.Response(200, json={"id": "b1", "status": "completed", "simulated": False})
        return httpx.Response(200, json={"experiment": {"id": "e1", "status": "running"}, "results": []})

    c = _client(handler)
    handle = c.registry.evaluate("m1", 2, dataset_id="ds1", tasks=["gsm8k"], limit=5)
    state = c.registry.evaluation(handle)
    assert calls[0] == ("POST", "/api/v1/models/m1/versions/2/evaluate",
                        {"dataset_id": "ds1", "tasks": ["gsm8k"], "limit": 5})
    assert [call[1] for call in calls[1:]] == ["/api/v1/benchmarks/runs/b1", "/api/v1/experiments/e1"]
    assert state["served"]["model"] == "matrix-demo:v2" and state["benchmark"]["simulated"] is False
    assert state["done"] is False  # the experiment still runs

    calls.clear()
    c.registry.evaluate("m1", 2, demo=True)
    assert calls == [("POST", "/api/v1/models/m1/versions/2/evaluate", {"demo": True})]
    with pytest.raises(ValueError):
        c.registry.evaluate("m1", 2, metrics=[{"type": "latency", "threshold": float("nan")}])


def test_registry_evaluate_of_an_unserved_version_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(409, json={"detail": "version 1 of 'm' is not served"})

    with pytest.raises(httpx.HTTPStatusError) as err:
        _client(handler).registry.evaluate("m1", 1)
    assert err.value.response.status_code == 409 and "not served" in err.value.response.json()["detail"]
