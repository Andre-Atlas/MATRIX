"""MLX-LM fine-tuning integration (T1, ciclo 9) against a fake `mlx_lm` package.

CI runs on Linux, where MLX does not exist, so `mlx_lm` is replaced by a small in-memory package with
the same surface the integration uses (`lora.CONFIG_DEFAULTS`, `build_parser`, `load`, `load_dataset`,
`train_model`, `tuner.callbacks.TrainingCallback`). Its `train_model` reports like the real trainer and
writes `adapters.safetensors` + `adapter_config.json`. HTTP goes to the conftest fake server plus the
registry routes below. The real run on the MacBook is `test_mlx_live.py` (marker `mlx_live`).
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import io
import json
import os
import sys
import types
import zipfile
from pathlib import Path

import httpx
import pytest

import matrix_sdk as mx
from matrix_sdk import tracking

RUN = "/api/v1/runs/r1"
MODULE = "matrix_sdk.integrations.mlx"


# -- fake mlx_lm --------------------------------------------------------------------------------------


class FakeTrainer:
    """State shared with the fake `train_model`: what it was called with and how it behaves."""

    def __init__(self):
        self.calls: list[dict] = []
        self.fail: Exception | None = None
        self.loaded: list[tuple] = []


def _fake_mlx_lm(trainer: FakeTrainer) -> dict[str, types.ModuleType]:
    pkg = types.ModuleType("mlx_lm")
    pkg.__path__ = []  # a package
    tuner = types.ModuleType("mlx_lm.tuner")
    tuner.__path__ = []
    callbacks = types.ModuleType("mlx_lm.tuner.callbacks")

    class TrainingCallback:
        def on_train_loss_report(self, train_info: dict):
            pass

        def on_val_loss_report(self, val_info: dict):
            pass

    callbacks.TrainingCallback = TrainingCallback
    lora = types.ModuleType("mlx_lm.lora")
    lora.CONFIG_DEFAULTS = {
        "model": "Qwen/Qwen3-0.6b", "train": False, "fine_tune_type": "lora", "optimizer": "adam",
        "optimizer_config": {"adam": {}, "adamw": {}}, "data": "mlx-community/WikiSQL", "seed": 0,
        "num_layers": 16, "batch_size": 4, "iters": 1000, "val_batches": 25, "learning_rate": 1e-5,
        "steps_per_report": 10, "steps_per_eval": 200, "resume_adapter_file": None, "adapter_path": "adapters",
        "save_every": 100, "test": False, "test_batches": 500, "max_seq_length": 2048, "config": None,
        "grad_checkpoint": False, "grad_accumulation_steps": 1, "clear_cache_threshold": 0, "lr_schedule": None,
        "lora_parameters": {"rank": 8, "dropout": 0.0, "scale": 20.0}, "mask_prompt": False,
        "report_to": None, "project_name": None, "trust_remote_code": False,
    }

    def build_parser():
        parser = argparse.ArgumentParser()
        parser.add_argument("--model")
        parser.add_argument("--hf-dataset", dest="hf_dataset")
        return parser

    def load(path, tokenizer_config=None, trust_remote_code=False):
        trainer.loaded.append((path, tokenizer_config, trust_remote_code))
        return "MODEL", "TOKENIZER"

    def load_dataset(args, tokenizer):
        assert tokenizer == "TOKENIZER"
        return ["train"], ["valid"], []

    def train_model(args, model, train_set, valid_set, training_callback=None):
        trainer.calls.append({"args": vars(args).copy(), "model": model, "callback": training_callback})
        adapter = Path(args.adapter_path)
        adapter.mkdir(parents=True, exist_ok=True)
        (adapter / "adapter_config.json").write_text(json.dumps(vars(args), default=str))
        training_callback.on_val_loss_report({"iteration": 0, "val_loss": 2.5, "val_time": 0.4})
        if trainer.fail is not None:
            raise trainer.fail
        for it, loss in ((10, 2.0), (20, 1.5)):
            training_callback.on_train_loss_report({
                "iteration": it, "train_loss": loss, "learning_rate": 1e-5, "iterations_per_second": 3.0,
                "tokens_per_second": 900.0, "trained_tokens": it * 300, "peak_memory": 1.25,
            })
        training_callback.on_val_loss_report({"iteration": 19, "val_loss": 1.75, "val_time": 0.5})
        (adapter / "0000010_adapters.safetensors").write_bytes(b"checkpoint")
        (adapter / "adapters.safetensors").write_bytes(b"lora-weights-" + str(args.iters).encode())

    lora.build_parser = build_parser
    lora.load = load
    lora.load_dataset = load_dataset
    lora.train_model = train_model
    pkg.lora = lora
    pkg.tuner = tuner
    tuner.callbacks = callbacks
    return {"mlx_lm": pkg, "mlx_lm.tuner": tuner, "mlx_lm.tuner.callbacks": callbacks, "mlx_lm.lora": lora}


@pytest.fixture
def trainer():
    return FakeTrainer()


@pytest.fixture
def mlx(monkeypatch, trainer):
    for name, module in _fake_mlx_lm(trainer).items():
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.delitem(sys.modules, MODULE, raising=False)
    module = importlib.import_module(MODULE)
    yield module
    sys.modules.pop(MODULE, None)


# -- fake registry on top of the conftest server -----------------------------------------------------


class RegistryServer:
    def __init__(self, base):
        self.base = base
        self.models: list[dict] = []
        self.versions: list[dict] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        m, p = request.method, request.url.path
        if p.startswith("/api/v1/mlops/models"):
            body = json.loads(request.read() or b"{}")
            self.base.requests.append((m, p, dict(request.headers), body))
            if m == "POST" and p == "/api/v1/mlops/models":
                if any(x["name"] == body["name"] for x in self.models):
                    return httpx.Response(409, json={"detail": "exists"})
                model = {"id": f"mod_{len(self.models) + 1}", **body}
                self.models.append(model)
                return httpx.Response(201, json=model)
            if m == "GET" and p == "/api/v1/mlops/models":
                return httpx.Response(200, json={"items": self.models})
            if m == "POST" and p.endswith("/versions"):
                model_id = p.split("/")[-2]
                version = 1 + sum(1 for v in self.versions if v["model_id"] == model_id)
                mv = {"id": f"mv_{len(self.versions) + 1}", "model_id": model_id, "version": version, **body}
                self.versions.append(mv)
                return httpx.Response(201, json=mv)
        return self.base.handler(request)


@pytest.fixture
def registry(server):
    return RegistryServer(server)


@pytest.fixture
def rclient(registry):
    c = mx.MatrixClient("mx_k", "http://m.test", transport=httpx.MockTransport(registry.handler))
    yield c
    c._http.close()
    tracking._current = None


def _no_telemetry(monkeypatch):
    """`finetune` starts its own run: keep it free of git/env capture and system telemetry."""
    original = tracking.start_run

    def start_run(*args, **kwargs):
        kwargs.update(system_metrics=False, capture_git=False, capture_env=False, backoff_base=0.01)
        return original(*args, **kwargs)

    monkeypatch.setattr(tracking, "start_run", start_run)


def by_key(server):
    out: dict[str, list] = {}
    for p in server.points():
        out.setdefault(p["key"], []).append((p["step"], p["value"]))
    return out


# -- without the extra --------------------------------------------------------------------------------


def test_missing_extra_names_it_and_creates_no_run(monkeypatch, server, client):
    monkeypatch.setitem(sys.modules, "mlx_lm", None)
    monkeypatch.delitem(sys.modules, MODULE, raising=False)
    with pytest.raises(ImportError, match=r"matrix-sdk\[mlx\]"):
        importlib.import_module(MODULE)
    monkeypatch.delitem(sys.modules, MODULE, raising=False)
    assert server.requests == []  # the import fails before anything can start a run


def test_extra_declared_only_for_apple_silicon():
    import tomllib

    pyproject = tomllib.loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text())
    extra = pyproject["project"]["optional-dependencies"]["mlx"]
    assert {req.split(">=")[0].split("[")[0] for req in extra} == {"mlx", "mlx-lm"}
    assert all("sys_platform == 'darwin'" in req and "platform_machine == 'arm64'" in req for req in extra)


# -- metric mapping and params ------------------------------------------------------------------------


def test_report_to_metrics_train_and_val(mlx):
    step, metrics = mlx.report_to_metrics({
        "iteration": 20, "train_loss": 1.5, "learning_rate": 2e-5, "iterations_per_second": 3.0,
        "tokens_per_second": 900.0, "trained_tokens": 6000, "peak_memory": 1.25, "note": "ignored",
        "custom": 7,
    })
    assert step == 20
    assert metrics["train/loss"] == 1.5 and metrics["mlx/peak_memory_gb"] == 1.25
    assert metrics["train/tokens_per_second"] == 900.0 and metrics["train/iterations_per_second"] == 3.0
    assert metrics["train/trained_tokens"] == 6000.0 and metrics["train/learning_rate"] == 2e-5
    assert metrics["train/custom"] == 7.0 and "train/note" not in metrics
    assert metrics["train/perplexity"] == pytest.approx(2.718281828 ** 1.5)

    step, metrics = mlx.report_to_metrics({"iteration": 0, "val_loss": 1000.0, "val_time": 0.5}, "val")
    assert step == 0 and metrics == {"val/loss": 1000.0, "val/time_s": 0.5, "val/perplexity": "inf"}
    with pytest.raises(ValueError):
        mlx.report_to_metrics({}, "test")


def test_training_params_records_lora_config_and_drops_reporting_args(mlx):
    args = mlx.build_args("/models/base", "data/sft", "adapters/x", iters=5,
                          lora_parameters={"rank": 16}, optimizer="adamw")
    params = mlx.training_params(args)
    assert params["framework"] == "mlx-lm"
    assert params["lora_config"] == {"rank": 16, "dropout": 0.0, "scale": 20.0}  # merged with the defaults
    assert "lora_parameters" not in params
    assert params["iters"] == 5 and params["model"] == "/models/base" and params["data"] == "data/sft"
    assert "optimizer_config" not in params  # adamw has no options: nothing to record
    for dropped in ("report_to", "project_name", "config", "train", "test", "resume_adapter_file"):
        assert dropped not in params


def test_build_args_rejects_unknown_names_before_any_request(mlx, server):
    with pytest.raises(TypeError, match="iterz"):
        mlx.finetune("/models/base", "data", iterz=3)
    assert server.requests == []
    assert mlx.build_args("/m", "d", "a", hf_dataset=True).hf_dataset is True  # parser-only args pass


def test_callback_logs_params_wraps_and_uses_current_run(mlx, server, make_run):
    seen = []

    class Wrapped:
        def on_train_loss_report(self, info):
            seen.append(("train", info["iteration"]))

        def on_val_loss_report(self, info):
            seen.append(("val", info["iteration"]))

    run = make_run()  # current run
    cb = mlx.MatrixCallback(config={"iters": 3, "lora_parameters": {"rank": 4}}, wrapped=Wrapped())
    cb.on_val_loss_report({"iteration": 0, "val_loss": 3.0, "val_time": 0.1})
    cb.on_train_loss_report({"iteration": 1, "train_loss": 2.0, "peak_memory": 0.5})
    cb.on_val_loss_report({"iteration": 1, "val_loss": 2.5, "val_time": 0.1})
    run.finish()
    assert seen == [("val", 0), ("train", 1), ("val", 1)]
    assert server.params["lora_config"] == {"rank": 4} and server.params["iters"] == 3
    assert by_key(server)["mlx/peak_memory_gb"] == [(1, 0.5)]
    assert cb.summary()["val/best_loss"] == 2.5 and cb.summary()["train/loss"] == 2.0


# -- adapter packaging --------------------------------------------------------------------------------


def _adapter(tmp_path: Path, name: str = "adapter", weights: bytes = b"w") -> Path:
    d = tmp_path / name
    d.mkdir()
    (d / "adapters.safetensors").write_bytes(weights)
    (d / "adapter_config.json").write_text(json.dumps({
        "model": "/models/base", "fine_tune_type": "lora", "num_layers": 8,
        "lora_parameters": {"rank": 8, "dropout": 0.0, "scale": 20.0},
    }))
    (d / "0000100_adapters.safetensors").write_bytes(b"ckpt")
    return d


def test_pack_adapter_is_reproducible_and_skips_checkpoints(mlx, tmp_path):
    a = _adapter(tmp_path, "a")
    b = _adapter(tmp_path, "b")
    os.utime(b / "adapters.safetensors", (1_000_000, 1_000_000))
    za = mlx.pack_adapter(a, tmp_path / "a.zip")
    zb = mlx.pack_adapter(b, tmp_path / "b.zip")
    assert hashlib.sha256(za.read_bytes()).hexdigest() == hashlib.sha256(zb.read_bytes()).hexdigest()
    assert zipfile.ZipFile(za).namelist() == ["adapter_config.json", "adapters.safetensors"]
    with_ckpt = mlx.pack_adapter(a, tmp_path / "c.zip", include_checkpoints=True)
    assert "0000100_adapters.safetensors" in zipfile.ZipFile(with_ckpt).namelist()
    (a / "adapters.safetensors").unlink()
    with pytest.raises(FileNotFoundError, match="adapters.safetensors"):
        mlx.pack_adapter(a, tmp_path / "d.zip")


def test_lora_config_from_adapter_config(mlx, tmp_path):
    cfg = mlx.read_adapter_config(_adapter(tmp_path))
    assert mlx.lora_config(cfg) == {"framework": "mlx-lm", "fine_tune_type": "lora", "num_layers": 8,
                                    "rank": 8, "dropout": 0.0, "scale": 20.0, "base_model": "/models/base"}
    with pytest.raises(FileNotFoundError, match="adapter_config.json"):
        mlx.read_adapter_config(tmp_path)


# -- finetune end to end ------------------------------------------------------------------------------


def test_finetune_tracks_metrics_artifact_and_lineage(mlx, monkeypatch, server, registry, rclient, trainer,
                                                      tmp_path):
    _no_telemetry(monkeypatch)
    adapter_dir = tmp_path / "adapters" / "sft-v1"
    result = mlx.finetune(
        "/models/qwen-mlx", tmp_path / "data", adapter_path=adapter_dir, client=rclient,
        run_name="sft-v1", tags=["sft"], dataset_version="dsv_7", register_as="qwen-sft",
        iters=20, learning_rate=2e-5, lora_parameters={"rank": 16},
    )

    # the run: dataset lineage, tags and hyperparameters
    create = server.calls("POST", "/api/v1/runs")[0][3]
    assert create["dataset_version_id"] == "dsv_7"
    assert create["name"] == "sft-v1" and set(create["tags"]) == {"mlx-lm", "sft"}
    assert create["params"]["lora_config"] == {"rank": 16, "dropout": 0.0, "scale": 20.0}
    assert create["params"]["iters"] == 20 and create["params"]["learning_rate"] == 2e-5
    assert trainer.loaded == [("/models/qwen-mlx", {"trust_remote_code": False}, False)]
    assert trainer.calls[0]["args"]["report_to"] is None  # MLX-LM's own reporters stay off

    # metrics at the MLX-LM iterations
    m = by_key(server)
    assert m["train/loss"] == [(10, 2.0), (20, 1.5)]
    assert m["val/loss"] == [(0, 2.5), (19, 1.75)]
    assert m["mlx/peak_memory_gb"] == [(10, 1.25), (20, 1.25)]
    assert m["train/tokens_per_second"][-1] == (20, 900.0)
    assert m["train/iterations_per_second"][-1] == (20, 3.0)

    # the adapter: content-addressed upload, linked to the run as a model
    (_, _, headers, raw), = server.calls("POST", "/api/v1/artifacts")
    assert headers["x-owner-kind"] == "run" and headers["x-owner-id"] == "r1"
    assert headers["x-sha256"] == hashlib.sha256(raw).hexdigest()
    names = zipfile.ZipFile(io.BytesIO(raw)).namelist()
    assert names == ["adapter_config.json", "adapters.safetensors"]
    link = server.calls("POST", f"{RUN}/artifacts")[0][3]
    assert link == {"artifact_id": "a1", "name": "qwen-sft", "kind": "model"}

    # the registry version: run -> version, LoRA config and final metrics
    assert registry.models[0]["name"] == "qwen-sft" and registry.models[0]["model_type"] == "lora"
    assert registry.models[0]["base_model"] == "/models/qwen-mlx"
    assert "mlx-lm" in registry.models[0]["tags"]
    mv = registry.versions[0]
    assert mv["run_id"] == "r1" and mv["artifact_id"] == "a1"
    assert mv["lora_config"]["rank"] == 16 and mv["lora_config"]["framework"] == "mlx-lm"
    assert mv["lora_config"]["base_model"] == "/models/qwen-mlx"
    assert mv["metrics_snapshot"]["train/loss"] == 1.5 and mv["metrics_snapshot"]["val/best_loss"] == 1.75

    # the run is finished, and the result says where everything went
    assert server.calls("PATCH", RUN)[-1][3]["status"] == "finished"
    assert result.run_id == "r1" and result.adapter_path == adapter_dir
    assert result.model_version["version"] == 1 and result.artifact["id"] == "a1"
    assert result.metrics["val/best_loss"] == 1.75


def test_finetune_without_register_logs_the_adapter_on_the_run(mlx, monkeypatch, server, client, tmp_path):
    _no_telemetry(monkeypatch)
    result = mlx.finetune("/models/base", tmp_path / "data", adapter_path=tmp_path / "ad", client=client)
    assert server.calls("POST", f"{RUN}/artifacts")[0][3] == {"artifact_id": "a1", "name": "adapter",
                                                              "kind": "model"}
    assert result.model_version is None and result.lora_config["framework"] == "mlx-lm"


def test_finetune_failure_marks_the_run_failed(mlx, monkeypatch, server, client, trainer, tmp_path):
    _no_telemetry(monkeypatch)
    trainer.fail = RuntimeError("metal out of memory")
    with pytest.raises(RuntimeError, match="metal out of memory"):
        mlx.finetune("/models/base", tmp_path / "data", adapter_path=tmp_path / "ad", client=client)
    patch = server.calls("PATCH", RUN)[-1][3]
    assert patch["status"] == "failed" and "metal out of memory" in patch["error"]
    assert server.calls("POST", "/api/v1/artifacts") == []  # no adapter from a failed run


def test_finetune_on_an_existing_run(mlx, server, make_run, tmp_path):
    run = make_run()
    with pytest.raises(ValueError, match="dataset_version"):
        mlx.finetune("/models/base", tmp_path / "data", run=run, dataset_version="dsv_1")
    result = mlx.finetune("/models/base", tmp_path / "data", adapter_path=tmp_path / "ad", run=run, iters=20)
    assert result.run_id == "r1"
    assert server.calls("PATCH", RUN) == []  # not ours to finish
    run.finish()
    assert server.params["iters"] == 20


# -- Ollama export ------------------------------------------------------------------------------------


def _fake_fuse(gguf_ok: bool = True):
    calls = []

    def runner(cmd):
        calls.append(cmd)
        save = Path(cmd[cmd.index("--save-path") + 1])
        save.mkdir(parents=True, exist_ok=True)
        (save / "model.safetensors").write_bytes(b"fused")
        (save / "config.json").write_text("{}")
        if "--export-gguf" in cmd and gguf_ok:
            (save / "ggml-model-f16.gguf").write_bytes(b"gguf")

    return runner, calls


def test_export_fused_writes_modelfile_and_command(mlx, tmp_path):
    adapter = _adapter(tmp_path)
    runner, calls = _fake_fuse()
    out = mlx.export_for_ollama(adapter, tag="qwen-sft:v1", out_dir=tmp_path / "ollama", runner=runner)
    cmd = calls[0]
    assert cmd[:4] == [sys.executable, "-m", "mlx_lm", "fuse"]
    assert cmd[cmd.index("--model") + 1] == "/models/base"  # from adapter_config.json
    assert cmd[cmd.index("--adapter-path") + 1] == str(adapter.resolve())
    assert "--dequantize" in cmd and "--export-gguf" not in cmd
    assert out.mode == "fused" and out.source == (tmp_path / "ollama" / "model").resolve()
    assert out.modelfile.read_text() == f"FROM {out.source}\n"
    assert out.create_command == ["ollama", "create", "qwen-sft:v1", "-f", str(out.modelfile)]


def test_export_gguf_only_for_supported_families(mlx, tmp_path):
    adapter = _adapter(tmp_path)
    runner, _ = _fake_fuse()
    with pytest.raises(ValueError, match="GGUF"):
        mlx.export_for_ollama(adapter, tag="x", out_dir=tmp_path / "o1", mode="gguf", model_type="qwen2",
                              runner=runner)
    out = mlx.export_for_ollama(adapter, tag="x", out_dir=tmp_path / "o2", mode="gguf", model_type="llama",
                                runner=runner)
    assert out.modelfile.read_text() == f"FROM {out.source}\n" and str(out.source).endswith(".gguf")


def test_export_adapter_mode_checks_family_and_base(mlx, tmp_path):
    adapter = _adapter(tmp_path)
    with pytest.raises(ValueError, match="ollama_base"):
        mlx.export_for_ollama(adapter, tag="x", out_dir=tmp_path / "o", mode="adapter", model_type="llama")
    with pytest.raises(ValueError, match="qwen2"):
        mlx.export_for_ollama(adapter, tag="x", out_dir=tmp_path / "o", mode="adapter", model_type="qwen2",
                              ollama_base="qwen2.5:0.5b")
    base = tmp_path / "base"
    base.mkdir()
    (base / "config.json").write_text(json.dumps({"model_type": "llama"}))
    out = mlx.export_for_ollama(adapter, tag="llama-sft", out_dir=tmp_path / "o", mode="adapter",
                                base_model=str(base), ollama_base="llama3.2:1b-instruct-fp16")
    assert out.modelfile.read_text() == f"FROM llama3.2:1b-instruct-fp16\nADAPTER {adapter.resolve()}\n"


def test_export_rejects_bad_tags_and_paths(mlx, tmp_path):
    adapter = _adapter(tmp_path)
    runner, calls = _fake_fuse()
    for tag in ("", "a b", "x:y:z", "-lead", "name\nFROM evil"):
        with pytest.raises(ValueError, match="tag"):
            mlx.export_for_ollama(adapter, tag=tag, out_dir=tmp_path / "o", runner=runner)
    with pytest.raises(ValueError, match="Modelfile"):
        mlx.export_for_ollama(adapter, tag="x", out_dir=tmp_path / "o", mode="adapter", model_type="llama",
                              ollama_base="llama3\nADAPTER /etc")
    assert calls == []
    with pytest.raises(ValueError, match="mode"):
        mlx.export_for_ollama(adapter, tag="x", out_dir=tmp_path / "o", mode="push")
