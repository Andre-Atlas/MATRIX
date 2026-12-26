"""Perfil leve (MATRIX_LIGHT=1; docs/local.md, 2.3.2): o `make` só soma deploy/compose.light.yaml quando pedido, o
arquivo é o que scripts/check_compose.py aceita, e a configuração do ClickHouse é coerente. Que ela sobe de verdade,
sobre os mesmos dados, quem prova é o passo "Light profile on the same data, and back" do CI."""

from __future__ import annotations

import copy
import importlib.util
import os
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")

ROOT = Path(__file__).resolve().parents[2]
LIGHT = ROOT / "deploy" / "compose.light.yaml"
_spec = importlib.util.spec_from_file_location("check_compose", ROOT / "scripts" / "check_compose.py")
check_compose = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_compose)

LIGHT_FILE = "-f deploy/compose.light.yaml"


@pytest.fixture
def light():
    return yaml.safe_load(LIGHT.read_text())


def _compose_of(tmp_path: Path, env_file: str | None, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
    """The compose command `make stop` would run, without running it."""
    if shutil.which("make") is None:
        pytest.skip("make not installed")
    (tmp_path / "deploy").mkdir()
    if env_file is not None:
        (tmp_path / "deploy" / ".env").write_text(env_file)
    dropped = ("COMPOSE", "MATRIX_LIGHT", "MAKEFLAGS", "MAKELEVEL")
    return subprocess.run(
        ["make", "-n", "-C", str(tmp_path), "-f", str(ROOT / "Makefile"), "stop", *args],
        capture_output=True, text=True, check=False, timeout=60,
        env={**{k: v for k, v in os.environ.items() if k not in dropped}, **env},
    )


@pytest.mark.parametrize("env_file", [None, "", "MATRIX_LIGHT=\n", "MATRIX_LIGHT=0\n", "# MATRIX_LIGHT=1\n",
                                      "MATRIX_LIGHT_CLICKHOUSE_MEMORY=2g\n"])
def test_the_default_stack_does_not_change(tmp_path, env_file):
    result = _compose_of(tmp_path, env_file)
    assert result.returncode == 0, result.stderr
    assert "docker compose -f deploy/compose.yaml" in result.stdout
    assert "compose.light.yaml" not in result.stdout


@pytest.mark.parametrize("value", ["1", '"1"', "'1'", "1\r"])
def test_the_env_file_turns_it_on(tmp_path, value):
    result = _compose_of(tmp_path, f"MATRIX_LIGHT={value}\n")
    assert result.returncode == 0, result.stderr
    assert LIGHT_FILE in result.stdout


def test_it_comes_after_the_native_ollama_file(tmp_path):
    result = _compose_of(tmp_path, "MATRIX_LIGHT=1\n", "MATRIX_OLLAMA=native")
    assert f"-f deploy/compose.yaml -f deploy/compose.ollama-native.yaml {LIGHT_FILE} " in result.stdout


def test_the_environment_wins_over_the_env_file(tmp_path):
    assert "compose.light.yaml" not in _compose_of(tmp_path, "MATRIX_LIGHT=1\n", MATRIX_LIGHT="0").stdout


def test_an_unknown_value_is_refused(tmp_path):
    result = _compose_of(tmp_path, "MATRIX_LIGHT=yes\n")
    assert result.returncode != 0
    assert "MATRIX_LIGHT must be 1, 0 or empty" in result.stderr


def test_the_example_env_leaves_it_off():
    assert "\nMATRIX_LIGHT=\n" in (ROOT / "deploy" / ".env.example").read_text()


def test_the_repository_file_passes(light):
    assert check_compose.check_light_override(light) == []


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (lambda d: d["services"].update(web={"healthcheck": {}}), "não web"),
        (lambda d: d.update(volumes={"x": None}), "não volumes"),
        (lambda d: d["services"].pop("api"), "falta o serviço api"),
        (lambda d: d["services"]["worker"].update(mem_limit="512m"), "worker só pode ter healthcheck"),
        (lambda d: d["services"]["clickhouse"].update(ports=["8123:8123"]), "não ports"),
        (lambda d: d["services"]["clickhouse"].update(mem_limit="1g"), "mem_limit deve ser"),
        (lambda d: d["services"]["clickhouse"]["volumes"].append("other:/var/lib/clickhouse"), "só pode montar"),
        (lambda d: d["services"]["api"].update(healthcheck={"disable": True}), "não disable"),
        (lambda d: d["services"]["api"].update(healthcheck={"test": ["CMD", "true"]}), "não test"),
    ],
)
def test_anything_else_is_refused(light, change, expected):
    doc = copy.deepcopy(light)
    change(doc)
    assert any(expected in e for e in check_compose.check_light_override(doc))


def test_the_mounted_files_exist(light):
    for mount in light["services"]["clickhouse"]["volumes"]:
        assert (LIGHT.parent / mount.split(":")[0]).is_file()


def test_clickhouse_accepts_the_small_merge_pool():
    """ClickHouse refuses to start when a `number_of_free_entries_in_pool_*` is above background_pool_size times
    background_merges_mutations_concurrency_ratio (2 by default)."""
    root = ET.parse(ROOT / "deploy" / "clickhouse" / "light.xml").getroot()
    tasks = int(root.findtext("background_pool_size")) * 2
    entries = [int(node.text) for node in root.find("merge_tree")]
    assert len(entries) == 3 and all(e <= tasks for e in entries)


def test_the_query_log_stays_on():
    root = ET.parse(ROOT / "deploy" / "clickhouse" / "light.xml").getroot()
    removed = {node.tag for node in root if node.get("remove") == "1"}
    assert {"metric_log", "asynchronous_metric_log", "trace_log", "text_log"} <= removed
    assert not removed & {"query_log", "crash_log"}
