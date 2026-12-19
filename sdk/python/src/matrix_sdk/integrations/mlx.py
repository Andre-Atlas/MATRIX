"""Apple MLX-LM fine-tuning (LoRA, DoRA or full) on Apple Silicon: `pip install 'matrix-sdk[mlx]'`.

One call trains, tracks and registers::

    from matrix_sdk.integrations import mlx as mx_mlx

    result = mx_mlx.finetune(
        model="/models/qwen2.5-0.5b-instruct-mlx",   # local MLX model dir or HF repo id
        data="data/sft",                               # dir with train.jsonl / valid.jsonl
        adapter_path="adapters/sft-v1",
        iters=200, learning_rate=1e-5, lora_parameters={"rank": 8, "scale": 20.0, "dropout": 0.0},
        dataset_version="<dataset version id>",        # lineage: dataset -> run
        register_as="qwen-sft",                        # lineage: run -> model version
    )
    export = mx_mlx.export_for_ollama(result.adapter_path, tag="qwen-sft:v1", out_dir="ollama/qwen-sft")
    print(" ".join(export.create_command))             # the operator runs it on the Mac

Or plug the callback into your own `mlx_lm.lora.train_model(...)` / `mlx_lm.tuner.trainer.train(...)`::

    callback = mx_mlx.MatrixCallback(run, config=args)

Logged metrics (step = MLX-LM iteration): `train/loss`, `train/perplexity`, `train/learning_rate`,
`train/iterations_per_second`, `train/tokens_per_second`, `train/trained_tokens`, `mlx/peak_memory_gb`
(peak Metal memory reported by MLX), `val/loss`, `val/perplexity`, `val/time_s`.

Without the extra this module fails to import with the `pip install` hint, before any run exists.
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from .. import tracking
from ..tracking import Run, jsonable, resolve_run, safe_key, to_metric_value
from . import require

_mlx_lm = require("mlx_lm", "mlx")
_callbacks = require("mlx_lm.tuner.callbacks", "mlx")


def _lora() -> Any:
    """`mlx_lm.lora` (imports MLX itself): loaded on first use, not at import."""
    return require("mlx_lm.lora", "mlx")

ADAPTER_WEIGHTS = "adapters.safetensors"
ADAPTER_CONFIG = "adapter_config.json"
FRAMEWORK = "mlx-lm"

# Families whose safetensors adapters Ollama documents as importable with `ADAPTER`. MLX-LM writes its
# own adapter layout, so the fused model (the default) is the safe path; `mode="adapter"` is opt-in.
OLLAMA_ADAPTER_FAMILIES = frozenset({"llama", "mistral", "mixtral", "gemma", "gemma2"})
# `mlx_lm fuse --export-gguf` only supports these.
GGUF_FAMILIES = frozenset({"llama", "mistral", "mixtral"})

# Arguments that only drive MLX-LM's own reporting or config loading: never sent as run params.
_PARAM_SKIP = frozenset({"config", "report_to", "project_name", "train", "test", "test_batches"})

_TRAIN_KEYS = {
    "train_loss": "train/loss",
    "learning_rate": "train/learning_rate",
    "iterations_per_second": "train/iterations_per_second",
    "tokens_per_second": "train/tokens_per_second",
    "trained_tokens": "train/trained_tokens",
    "peak_memory": "mlx/peak_memory_gb",
}
_VAL_KEYS = {"val_loss": "val/loss", "val_time": "val/time_s"}


def _perplexity(loss: float) -> float:
    try:
        return math.exp(loss)
    except OverflowError:
        return math.inf


def report_to_metrics(info: Mapping[str, Any], kind: str = "train") -> tuple[int | None, dict[str, Any]]:
    """Maps one MLX-LM report (`on_train_loss_report` / `on_val_loss_report`) to `(step, metrics)`.

    Unknown numeric keys pass through under `train/` or `val/`; non-numeric entries are skipped.
    """
    if kind not in ("train", "val"):
        raise ValueError("kind must be 'train' or 'val'")
    names = _TRAIN_KEYS if kind == "train" else _VAL_KEYS
    step: int | None = None
    out: dict[str, Any] = {}
    for key, value in info.items():
        if key == "iteration":
            with contextlib.suppress(TypeError, ValueError):
                step = max(0, int(value.item() if hasattr(value, "item") else value))
            continue
        if isinstance(value, bool):
            value = float(value)
        name = names.get(key) or safe_key(f"{kind}/{key}")
        try:
            out[name] = to_metric_value(value, key)
        except TypeError:
            continue
    loss = out.get(f"{kind}/loss")
    if isinstance(loss, float):
        out[f"{kind}/perplexity"] = to_metric_value(_perplexity(loss))
    return step, out


def training_params(args: Any) -> dict[str, Any]:
    """Run params from MLX-LM arguments (`argparse.Namespace`, `SimpleNamespace`, dataclass or mapping).

    `lora_parameters` is recorded as `lora_config`; reporting-only arguments are dropped.
    """
    if args is None:
        return {}
    if isinstance(args, Mapping):
        raw = dict(args)
    elif hasattr(args, "__dataclass_fields__"):
        import dataclasses

        raw = dataclasses.asdict(args)
    else:
        raw = dict(vars(args))
    params: dict[str, Any] = {"framework": FRAMEWORK}
    for key, value in raw.items():
        if key in _PARAM_SKIP or value is None:
            continue
        if key == "lora_parameters":
            params["lora_config"] = jsonable(value)
            continue
        if key == "optimizer_config" and isinstance(value, Mapping):
            optimizer = str(raw.get("optimizer") or "").lower()
            value = value.get(optimizer, {}) if optimizer else value
            if not value:
                continue
        params[key] = jsonable(value)
    return params


class MatrixCallback(_callbacks.TrainingCallback):
    """MLX-LM `TrainingCallback` that logs train/validation reports to a MATRIX run.

    `config` (the MLX-LM args) is recorded as run params when given. `wrapped` is called after this
    callback, so an existing callback keeps working. Without `run`, the current run is used.
    """

    def __init__(self, run: Run | None = None, config: Any = None, wrapped: Any = None) -> None:
        self._run = run
        self.wrapped = wrapped
        self.last: dict[str, Any] = {}
        self.best_val_loss: float | None = None
        self.reports = 0
        if config is not None:
            target = resolve_run(run)
            if target is not None:
                target.log_params(training_params(config))

    @property
    def run(self) -> Run | None:
        return resolve_run(self._run)

    def _log(self, info: Mapping[str, Any], kind: str) -> None:
        run = resolve_run(self._run)
        if run is None:
            return
        step, metrics = report_to_metrics(info, kind)
        if not metrics:
            return
        run.log(metrics, step=step)
        self.reports += 1
        self.last.update(metrics)
        loss = metrics.get("val/loss")
        if kind == "val" and isinstance(loss, float) and (self.best_val_loss is None or loss < self.best_val_loss):
            self.best_val_loss = loss

    def on_train_loss_report(self, train_info: dict) -> None:
        self._log(train_info, "train")
        if self.wrapped is not None:
            self.wrapped.on_train_loss_report(train_info)

    def on_val_loss_report(self, val_info: dict) -> None:
        self._log(val_info, "val")
        if self.wrapped is not None:
            self.wrapped.on_val_loss_report(val_info)

    def summary(self) -> dict[str, float]:
        """Final finite metrics plus `best_val_loss`: the registry version's `metrics_snapshot`."""
        out = {k: v for k, v in self.last.items() if isinstance(v, float) and math.isfinite(v)}
        if self.best_val_loss is not None and math.isfinite(self.best_val_loss):
            out["val/best_loss"] = self.best_val_loss
        return out


# -- adapter packaging ------------------------------------------------------------------------------


def read_adapter_config(adapter_path: str | os.PathLike[str]) -> dict[str, Any]:
    """The `adapter_config.json` MLX-LM writes next to the adapter weights."""
    path = Path(adapter_path) / ADAPTER_CONFIG
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise FileNotFoundError(f"no {ADAPTER_CONFIG} in {adapter_path}: is this an MLX-LM adapter dir?") from None
    if not isinstance(data, dict):
        raise TypeError(f"{path} is not a JSON object")
    return data


def lora_config(adapter_config: Mapping[str, Any]) -> dict[str, Any]:
    """Registry `lora_config` from an MLX-LM adapter config: type, layers, rank/scale/dropout, base model."""
    out: dict[str, Any] = {"framework": FRAMEWORK}
    for key in ("fine_tune_type", "num_layers"):
        if adapter_config.get(key) is not None:
            out[key] = adapter_config[key]
    params = adapter_config.get("lora_parameters")
    if isinstance(params, Mapping):
        out.update(jsonable(dict(params)))
    if adapter_config.get("model"):
        out["base_model"] = str(adapter_config["model"])
    return out


def _adapter_files(adapter: Path, include_checkpoints: bool) -> list[Path]:
    if not adapter.is_dir():
        raise FileNotFoundError(f"adapter directory does not exist: {adapter}")
    if adapter.is_symlink():
        raise ValueError(f"adapter directory must not be a symlink: {adapter}")
    for required in (ADAPTER_WEIGHTS, ADAPTER_CONFIG):
        f = adapter / required
        if not f.is_file() or f.is_symlink():
            raise FileNotFoundError(f"adapter is missing {required}: {adapter}")
    files = [adapter / ADAPTER_CONFIG, adapter / ADAPTER_WEIGHTS]
    if include_checkpoints:
        files += sorted(p for p in adapter.glob("*_" + ADAPTER_WEIGHTS) if p.is_file() and not p.is_symlink())
    return files


def pack_adapter(adapter_path: str | os.PathLike[str], dest: str | os.PathLike[str], *,
                 include_checkpoints: bool = False) -> Path:
    """Zips the adapter (config + final weights) reproducibly: same bytes in, same SHA-256 out.

    Fixed timestamps and permissions, sorted names. Intermediate `NNNNNNN_adapters.safetensors`
    checkpoints are left out unless `include_checkpoints`.
    """
    adapter = Path(adapter_path)
    files = _adapter_files(adapter, include_checkpoints)
    target = Path(dest)
    if target.is_dir():
        target = target / f"{adapter.resolve().name or 'adapter'}.zip"
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(files, key=lambda p: p.name):
            info = zipfile.ZipInfo(f.name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            with f.open("rb") as src, zf.open(info, "w") as out:
                shutil.copyfileobj(src, out, 1024 * 1024)
    return target


def log_adapter(
    adapter_path: str | os.PathLike[str],
    run: Run | None = None,
    *,
    register_as: str | None = None,
    base_model: str | None = None,
    metrics_snapshot: Mapping[str, Any] | None = None,
    description: str | None = None,
    tags: Sequence[str] = (),
    include_checkpoints: bool = False,
) -> dict[str, Any]:
    """Uploads the adapter as a content-addressed `model` artifact of the run.

    With `register_as`, also creates a new version of that registry model (`model_type="lora"`) linked
    to the run, with the adapter's `lora_config`: lineage dataset -> run -> model version. Returns
    `{"artifact": ..., "model_version": ... | None, "lora_config": ...}`.
    """
    target = resolve_run(run)
    if target is None:
        raise RuntimeError("log_adapter needs a run: pass run= or call inside start_run()")
    adapter = Path(adapter_path)
    cfg = read_adapter_config(adapter)
    lcfg = lora_config(cfg)
    if base_model is None:
        base_model = lcfg.get("base_model")
    tmpdir = tempfile.mkdtemp(prefix="matrix-mlx-adapter-")
    try:
        name = register_as or adapter.resolve().name or "adapter"
        packed = pack_adapter(adapter, Path(tmpdir) / f"{safe_key(name).replace('/', '_')}-adapter.zip",
                              include_checkpoints=include_checkpoints)
        if register_as is None:
            artifact = target.log_artifact(packed, name="adapter", kind="model")
            if artifact is None:
                raise RuntimeError(f"adapter upload failed for run {target.id}; see the log for the reason")
            return {"artifact": artifact, "model_version": None, "lora_config": lcfg}
        registry = target._client.registry
        result = registry.log_model(
            packed,
            register_as,
            model_type="lora",
            base_model=base_model,
            description=description,
            tags=sorted({FRAMEWORK, *map(str, tags)}),
            run_id=target.id,
            lora_config=lcfg,
            metrics_snapshot=dict(metrics_snapshot or {}),
        )
        return {"artifact": result.get("artifact"), "model_version": result, "lora_config": lcfg}
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


# -- training -----------------------------------------------------------------------------------------


@dataclass
class FinetuneResult:
    run_id: str
    adapter_path: Path
    metrics: dict[str, float] = field(default_factory=dict)
    artifact: dict[str, Any] | None = None
    model_version: dict[str, Any] | None = None
    lora_config: dict[str, Any] = field(default_factory=dict)


def _known_args() -> set[str]:
    lora = _lora()
    keys = set(getattr(lora, "CONFIG_DEFAULTS", {}))
    with contextlib.suppress(Exception):
        keys |= {a.dest for a in lora.build_parser()._actions if a.dest != "help"}
    return keys


def build_args(model: str, data: str | os.PathLike[str], adapter_path: str | os.PathLike[str],
               **overrides: Any) -> SimpleNamespace:
    """MLX-LM `lora` arguments: its defaults, then ours, then `overrides`. Unknown names raise."""
    lora = _lora()
    known = _known_args()
    unknown = sorted(set(overrides) - known)
    if unknown:
        raise TypeError(f"unknown MLX-LM argument(s): {', '.join(unknown)}")
    args = dict(getattr(lora, "CONFIG_DEFAULTS", {}))
    args.update({"model": str(model), "data": str(data), "adapter_path": str(adapter_path),
                 "train": True, "test": False, "report_to": None})
    for key, value in overrides.items():
        if key == "lora_parameters" and isinstance(value, Mapping):
            value = {**dict(args.get("lora_parameters") or {}), **dict(value)}
        args[key] = value
    return SimpleNamespace(**args)


def finetune(
    model: str,
    data: str | os.PathLike[str],
    *,
    adapter_path: str | os.PathLike[str] = "adapters",
    run: Run | None = None,
    run_name: str | None = None,
    tags: Sequence[str] = (),
    dataset_version: str | None = None,
    register_as: str | None = None,
    base_model: str | None = None,
    description: str | None = None,
    training_callback: Any = None,
    log_adapter_artifact: bool = True,
    client: Any = None,
    **overrides: Any,
) -> FinetuneResult:
    """Fine-tunes `model` on `data` with MLX-LM (Metal) and records everything on a MATRIX run.

    `model` and `data` are required on purpose: MLX-LM's own defaults point at Hugging Face downloads.
    Any `mlx_lm lora` argument goes in `overrides` (`iters`, `learning_rate`, `num_layers`,
    `fine_tune_type`, `lora_parameters`, `mask_prompt`...). Without `run` (or a current run) a run is
    started with the args as params and `dataset_version` for lineage, and finished here (`failed` if
    training raises). The adapter is uploaded, and registered as a new `register_as` version if given.
    """
    args = build_args(model, data, adapter_path, **overrides)
    params = training_params(args)
    target = resolve_run(run)
    owned = target is None
    if owned:
        target = tracking.start_run(name=run_name, tags=[FRAMEWORK, *map(str, tags)], config=params,
                                    dataset_version=dataset_version, client=client)
    else:
        if dataset_version is not None:
            raise ValueError("dataset_version only applies to a new run: pass it to start_run() instead")
        target.log_params(params)
    callback = MatrixCallback(target, wrapped=training_callback)
    try:
        lora = _lora()
        with contextlib.suppress(Exception):
            import numpy as np

            np.random.seed(int(args.seed))
        loaded = lora.load(args.model, tokenizer_config={"trust_remote_code": bool(args.trust_remote_code)},
                           trust_remote_code=bool(args.trust_remote_code))
        mlx_model, tokenizer = loaded[0], loaded[1]
        train_set, valid_set, _test_set = lora.load_dataset(args, tokenizer)
        lora.train_model(args, mlx_model, train_set, valid_set, callback)
        adapter = Path(args.adapter_path)
        metrics = callback.summary()
        result = FinetuneResult(run_id=target.id, adapter_path=adapter, metrics=metrics)
        if log_adapter_artifact or register_as:
            logged = log_adapter(adapter, target, register_as=register_as,
                                 base_model=base_model or str(args.model), metrics_snapshot=metrics,
                                 description=description, tags=tags)
            result.artifact = logged["artifact"]
            result.model_version = logged["model_version"]
            result.lora_config = logged["lora_config"]
        else:
            result.lora_config = lora_config(read_adapter_config(adapter))
    except BaseException as exc:
        if owned:
            if isinstance(exc, KeyboardInterrupt):
                target.finish("killed", error="KeyboardInterrupt")
            else:
                target.finish("failed", error=f"{type(exc).__name__}: {exc}"[:500])
        raise
    if owned:
        target.finish()
    return result


# -- Ollama -------------------------------------------------------------------------------------------


@dataclass
class OllamaExport:
    """What `ollama create` needs. The operator runs `create_command` on the Mac; MATRIX never does."""

    mode: str  # "fused" | "gguf" | "adapter"
    tag: str
    directory: Path
    modelfile: Path
    create_command: list[str]
    source: Path | str  # what the Modelfile's FROM points at


def _model_type(base_model: str | None, model_type: str | None) -> str | None:
    if model_type:
        return model_type.lower()
    if base_model:
        cfg = Path(base_model) / "config.json"
        with contextlib.suppress(OSError, ValueError):
            data = json.loads(cfg.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("model_type"):
                return str(data["model_type"]).lower()
    return None


def _valid_tag(tag: str) -> str:
    import re

    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,199}(:[A-Za-z0-9._-]{1,128})?", tag or ""):
        raise ValueError(f"invalid Ollama tag {tag!r}: use name[:tag] with letters, digits, . _ - /")
    return tag


def _modelfile_path(value: Path | str) -> str:
    text = str(value)
    if any(c in text for c in "\n\r\""):
        raise ValueError(f"path not usable in a Modelfile: {text!r}")
    return f'"{text}"' if " " in text else text


def fuse_command(base_model: str, adapter_path: str | os.PathLike[str], save_path: str | os.PathLike[str], *,
                 dequantize: bool = True, gguf: bool = False) -> list[str]:
    """`python -m mlx_lm fuse ...` for this interpreter (dequantized by default: Ollama imports f16/bf16)."""
    cmd = [sys.executable, "-m", "mlx_lm", "fuse", "--model", str(base_model),
           "--adapter-path", str(adapter_path), "--save-path", str(save_path)]
    if dequantize:
        cmd.append("--dequantize")
    if gguf:
        cmd.append("--export-gguf")
    return cmd


def export_for_ollama(
    adapter_path: str | os.PathLike[str],
    *,
    tag: str,
    out_dir: str | os.PathLike[str],
    base_model: str | None = None,
    mode: str = "fused",
    ollama_base: str | None = None,
    model_type: str | None = None,
    dequantize: bool = True,
    runner: Callable[[list[str]], Any] | None = None,
) -> OllamaExport:
    """Prepares an MLX-LM adapter for `ollama create`. Writes a Modelfile; never talks to Ollama.

    - `mode="fused"` (default): fuses the adapter into `base_model` with `mlx_lm fuse --dequantize`
      into `out_dir/model` and points `FROM` at that safetensors directory.
    - `mode="gguf"`: same, plus `--export-gguf` (Llama/Mistral/Mixtral only); `FROM` the `.gguf` file.
    - `mode="adapter"`: no fuse; `FROM ollama_base` + `ADAPTER <adapter dir>`. Only for families Ollama
      documents for adapters, and `ollama_base` must be the same, unquantized base model. MLX-LM writes
      its own adapter layout, so prove it on the Mac before relying on it.

    `base_model` defaults to the `model` recorded in `adapter_config.json`. `runner` executes the fuse
    command (tests inject one); it defaults to `subprocess.run(cmd, check=True)`.
    """
    if mode not in ("fused", "gguf", "adapter"):
        raise ValueError("mode must be 'fused', 'gguf' or 'adapter'")
    tag = _valid_tag(tag)
    adapter = Path(adapter_path).resolve()
    _adapter_files(adapter, include_checkpoints=False)
    cfg = read_adapter_config(adapter)
    base = base_model or cfg.get("model")
    family = _model_type(str(base) if base else None, model_type)
    out = Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    modelfile = out / "Modelfile"

    if mode == "adapter":
        if not ollama_base:
            raise ValueError("mode='adapter' needs ollama_base: the Ollama tag or path of the same base model")
        if family is not None and family not in OLLAMA_ADAPTER_FAMILIES:
            raise ValueError(f"Ollama does not import adapters for model_type {family!r}; use mode='fused'")
        if family is None:
            raise ValueError("mode='adapter' needs model_type= (or a local base_model with config.json)")
        source: Path | str = adapter
        text = f"FROM {_modelfile_path(ollama_base)}\nADAPTER {_modelfile_path(adapter)}\n"
    else:
        if not base:
            raise ValueError("base_model is required: adapter_config.json records no model")
        if mode == "gguf" and family not in GGUF_FAMILIES:
            raise ValueError(f"GGUF export supports {sorted(GGUF_FAMILIES)}, not {family!r}; use mode='fused'")
        fused = out / "model"
        cmd = fuse_command(str(base), adapter, fused, dequantize=dequantize, gguf=mode == "gguf")
        (runner or (lambda c: subprocess.run(c, check=True)))(cmd)
        if mode == "gguf":
            source = fused / "ggml-model-f16.gguf"
            if not source.is_file():
                raise FileNotFoundError(f"fuse did not write {source}")
        else:
            source = fused
            if not any(fused.glob("*.safetensors")):
                raise FileNotFoundError(f"fuse wrote no safetensors weights in {fused}")
        text = f"FROM {_modelfile_path(source)}\n"
    modelfile.write_text(text, encoding="utf-8")
    return OllamaExport(mode=mode, tag=tag, directory=out, modelfile=modelfile,
                        create_command=["ollama", "create", tag, "-f", str(modelfile)], source=source)


__all__ = [
    "FinetuneResult",
    "MatrixCallback",
    "OllamaExport",
    "build_args",
    "export_for_ollama",
    "finetune",
    "fuse_command",
    "log_adapter",
    "lora_config",
    "pack_adapter",
    "read_adapter_config",
    "report_to_metrics",
    "training_params",
]
