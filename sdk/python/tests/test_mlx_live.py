"""MLX-LM fine-tune for real, on the MacBook (Apple Silicon, Metal). Deselected by default.

Run on the Mac, with the `mlx` extra and a small local model in MLX format (nothing is downloaded):

    uv sync --extra mlx
    MATRIX_MLX_MODEL=/path/to/small-mlx-model uv run pytest -m mlx_live tests/test_mlx_live.py

Real MLX training (a few LoRA iterations on a tiny synthetic chat set), real fuse for Ollama; the
MATRIX side is the conftest fake server, so this proves the MLX path. The full loop against the real
server and Ollama is the V1 of ciclo 9. Selected without the model or the extra, it fails: never skips.
"""

from __future__ import annotations

import io
import json
import os
import platform
import sys
import zipfile
from pathlib import Path

import pytest

pytestmark = pytest.mark.mlx_live

RUN = "/api/v1/runs/r1"


def _require_mac_model() -> str:
    if sys.platform != "darwin" or platform.machine() != "arm64":
        pytest.fail("mlx_live runs only on Apple Silicon (macOS arm64)")
    model = os.environ.get("MATRIX_MLX_MODEL")
    if not model or not Path(model, "config.json").is_file():
        pytest.fail("set MATRIX_MLX_MODEL to a local MLX model directory (with config.json)")
    return model


def _chat_set(root: Path) -> Path:
    data = root / "data"
    data.mkdir()
    rows = [
        {"messages": [{"role": "user", "content": f"What is {a} plus {b}?"},
                      {"role": "assistant", "content": f"{a} plus {b} is {a + b}."}]}
        for a in range(1, 9) for b in range(1, 3)
    ]
    for name, part in (("train.jsonl", rows[:12]), ("valid.jsonl", rows[12:])):
        (data / name).write_text("\n".join(json.dumps(r) for r in part) + "\n", encoding="utf-8")
    return data


def test_mlx_lora_finetune_and_fuse_on_metal(server, client, tmp_path):
    model = _require_mac_model()
    from matrix_sdk import tracking
    from matrix_sdk.integrations import mlx as mx_mlx

    original = tracking.start_run

    def start_run(*args, **kwargs):
        kwargs.update(capture_git=False, capture_env=False, system_metrics=False)
        return original(*args, **kwargs)

    tracking.start_run = start_run
    try:
        result = mx_mlx.finetune(
            model, _chat_set(tmp_path), adapter_path=tmp_path / "adapters", client=client,
            iters=4, batch_size=2, num_layers=2, steps_per_report=2, steps_per_eval=4, val_batches=1,
            save_every=100, max_seq_length=128, lora_parameters={"rank": 4},
        )
    finally:
        tracking.start_run = original
        tracking._current = None

    keys = {p["key"] for p in server.points()}
    assert {"train/loss", "val/loss", "mlx/peak_memory_gb", "train/tokens_per_second"} <= keys
    peak = [p["value"] for p in server.points() if p["key"] == "mlx/peak_memory_gb"]
    assert all(isinstance(v, float) and v > 0 for v in peak)  # Metal memory, measured
    (_, _, _, raw), = server.calls("POST", "/api/v1/artifacts")
    assert zipfile.ZipFile(io.BytesIO(raw)).namelist() == ["adapter_config.json", "adapters.safetensors"]
    assert server.calls("PATCH", RUN)[-1][3]["status"] == "finished"
    assert result.lora_config["rank"] == 4

    export = mx_mlx.export_for_ollama(result.adapter_path, tag="matrix-mlx-live:test",
                                      out_dir=tmp_path / "ollama", base_model=model)
    assert any(Path(export.source).glob("*.safetensors"))
    assert export.modelfile.read_text().startswith("FROM ")
