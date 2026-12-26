"""`scripts/perf`: o que decide os números e o veredito do antes e depois, sem rodar a medição."""

import gzip
import importlib
import json
import sys
import threading
import time
from collections import Counter
from pathlib import Path

import pytest

PERF = Path(__file__).resolve().parents[2] / "scripts" / "perf"


@pytest.fixture(scope="module", autouse=True)
def _perf_on_path():
    sys.path.insert(0, str(PERF))
    yield
    sys.path.remove(str(PERF))


def _load(name):
    return importlib.import_module(name)


def _metric(values, better="lower"):
    stats = _load("stats")
    return {"unit": "ms", "flow": "x", "better": better, "values": values, **stats.summarize(values)}


# --- veredito ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("before", "after", "better", "expected"),
    [
        ([100, 102, 98], [50, 52, 49], "lower", "melhorou"),
        ([100, 102, 98], [150, 149, 152], "lower", "piorou"),
        ([100, 102, 98], [150, 149, 152], "higher", "melhorou"),
        ([100, 140, 90], [80, 95, 70], "lower", "dentro do ruído"),  # mediana 20 % menor, mas as faixas se tocam
        ([100, 100.1, 99.9], [98, 98.1, 97.9], "lower", "dentro do ruído"),  # separadas, mas só 2 %
        ([100, 102], [50, 52], "lower", "rodadas insuficientes"),
    ],
)
def test_verdict(before, after, better, expected):
    row = _load("stats").verdict(_metric(before, better), _metric(after, better))
    assert row["verdict"] == expected


def test_gain_is_positive_when_it_gets_better_in_either_direction():
    stats = _load("stats")
    assert stats.verdict(_metric([100] * 3), _metric([80] * 3))["gain_pct"] == 20.0
    assert stats.verdict(_metric([100] * 3, "higher"), _metric([80] * 3, "higher"))["gain_pct"] == -20.0
    assert stats.verdict(_metric([0] * 3), _metric([5] * 3))["gain_pct"] is None  # de zero não há porcentagem


def _result(label, value, **meta):
    base = {"label": label, "valid_baseline": True, "machine": "Apple M5 Pro", "python": "3.14.9", "scale": 1.0}
    return {"meta": base | meta, "metrics": {"m": _metric([value] * 3)}}


def test_compare_flags_different_conditions_and_tool_runs():
    stats = _load("stats")
    same = stats.compare(_result("antes", 10.0), _result("depois", 5.0))
    assert same["not_comparable"] == [] and same["valid"] is True
    assert "melhorou" in stats.render_comparison(same)
    other = stats.compare(_result("antes", 10.0), _result("depois", 5.0, python="3.13.1", valid_baseline=False))
    assert other["not_comparable"] == ["python: '3.14.9' contra '3.13.1'"] and other["valid"] is False
    text = stats.render_comparison(other)
    assert "NÃO COMPARÁVEL" in text and "Só teste da ferramenta" in text


# --- flame graph ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("stack", "state"),
    [
        ([("threading.py", "run"), ("concurrent/futures/thread.py", "_worker")], "idle"),
        ([("anyio/_backends/_asyncio.py", "run"), ("queue.py", "get"), ("threading.py", "wait")], "idle"),
        ([("matrix_server/ingest/queue.py", "_run"), ("matrix_server/ingest/queue.py", "_take"), ("threading.py", "wait")], "idle"),
        ([("uvicorn/server.py", "run"), ("asyncio/runners.py", "run")], "idle"),
        ([("matrix_server/x.py", "f"), ("sqlalchemy/engine/default.py", "do_execute")], "io"),
        ([("matrix_server/x.py", "f"), ("threading.py", "acquire")], "io"),  # o código espera outra thread
        ([("matrix_server/gateway/router.py", "_admit_db")], "exec"),
    ],
)
def test_classify(stack, state):
    assert _load("flame").classify(stack) == state


def test_sampler_sees_the_busy_function_and_restores_the_switch_interval():
    flame = _load("flame")
    stop = threading.Event()

    def busy_loop_for_the_sampler():
        while not stop.is_set():
            sum(range(200))

    thread = threading.Thread(target=busy_loop_for_the_sampler)
    before = sys.getswitchinterval()
    thread.start()
    sampler = flame.StackSampler(0.002).start()
    time.sleep(0.3)
    sampler.stop()
    stop.set()
    thread.join()
    assert sys.getswitchinterval() == before
    assert sampler.ticks > 10
    seen = sum(n for stack, n in sampler.stacks.items() if "busy_loop_for_the_sampler" in stack and stack.endswith("(exec)"))
    assert seen > 0.5 * sampler.ticks


def test_folded_round_trip_and_prune_keep_the_total(tmp_path):
    flame = _load("flame")
    stacks = Counter({"a;b c;d": 990, "a;b c;e;f": 6, "a;g": 4})
    for name in ("x.folded", "x.folded.gz"):
        flame.write_folded(tmp_path / name, stacks)
        assert flame.read_folded(tmp_path / name) == stacks
    assert flame.prune(stacks, 0.01) == Counter({"a;b c;d": 990, "a;b c": 6, "a": 4})


def test_cpuprofile_uses_time_and_leaves_idle_out():
    def node(i, name, children=()):
        return {"id": i, "callFrame": {"functionName": name, "url": "file:///x/node_modules/next/a.js" if name == "render" else ""}, "children": list(children)}

    profile = {
        "nodes": [node(1, "(root)", [2, 3]), node(2, "render"), node(3, "(idle)")],
        "samples": [2, 3, 2], "timeDeltas": [100, 5000, 50],
    }
    assert _load("flame").cpuprofile_to_folded(profile) == Counter({"(root);next/a.js:render": 150})


def test_html_cannot_be_closed_by_a_function_name():
    page = _load("flame").render_html(Counter({"a;</script><img src=x>": 3}), "t <b>")
    assert "</script><img" not in page and "t &lt;b&gt;" in page


# --- bancos descartáveis -------------------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "postgresql+psycopg://matrix:x@127.0.0.1:5432/matrix",
        "postgresql+psycopg://matrix:x@127.0.0.1:5432/matrix_perf_2",
        "postgresql+psycopg://matrix:x@db.example.com:5432/matrix_perf",
    ],
)
def test_only_the_local_perf_database_can_be_dropped(url):
    with pytest.raises(SystemExit):
        _load("bench").check_disposable(url)
    _load("bench").check_disposable("postgresql+psycopg://matrix:x@127.0.0.1:5432/matrix_perf")


def test_compare_command_writes_the_table_and_the_difference_graph(tmp_path):
    bench = _load("bench")
    for label, value, count in (("antes", 10.0, 5), ("depois", 5.0, 9)):
        (tmp_path / label / "flame").mkdir(parents=True)
        (tmp_path / label / "resultado.json").write_text(json.dumps(_result(label, value)))
        (tmp_path / label / "flame" / "matrix.folded.gz").write_bytes(gzip.compress(f"a;b {count}\na;c 5\n".encode()))
    assert bench.main(["--out", str(tmp_path), "comparar", "antes", "depois"]) == 0
    assert "melhorou" in (tmp_path / "antes-contra-depois" / "comparacao.md").read_text()
    assert '"b":' in (tmp_path / "antes-contra-depois" / "matrix.html").read_text()


# --- mapa das telas ------------------------------------------------------------------------------


def test_ui_map_follows_components_helpers_and_parameters(tmp_path):
    files = {
        "app/(app)/layout.tsx": 'const NAV = [{ href: "/runs", label: "Runs" }, { href: "/models", label: "Models" }, { href: "/judge", label: "Judge" }];',
        "app/(app)/runs/page.tsx": 'import { T } from "@/components/t";\napiGet("/api/v1/runs");',
        "app/(app)/runs/[id]/page.tsx": 'import { hrefOf } from "@/lib/links";\n<Link href={modelHref(x)}>',
        "app/(app)/models/page.tsx": 'proxy("GET", `mlops/models/${id}`)',
        "app/(app)/judge/page.tsx": "originLinks(trace)",
        "components/t.tsx": "<Link href={`/runs/${id}`}>",
        "lib/links.ts": "export const modelHref = (x: string) => `/models?${new URLSearchParams({ model: x })}`;",
        "lib/origin.ts": "export function originLinks(x: string) {\n  return [{ href: modelHref(x) }];\n}",
    }
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)
    result = _load("ui_map").build(tmp_path)
    assert result["screens"]["/runs"]["links"] == ["/runs/*"] and result["screens"]["/runs"]["api"] == ["runs"]
    assert result["screens"]["/models"]["api"] == ["mlops/models/*"]
    assert result["areas"]["/runs"]["leads_to"] == ["/models"]
    assert result["areas"]["/judge"]["leads_to"] == ["/models"]  # a helper that calls another
    assert result["totals"]["menu_items"] == 3 and result["totals"]["area_links"] == 2
    assert result["totals"]["areas_only_by_menu"] == ["/judge", "/runs"]


def test_ui_map_reads_the_grouped_menu_and_joins_the_screens_of_an_item(tmp_path):
    files = {
        "lib/nav.ts": 'group: null, items: [{ href: "/", label: "Overview" }]\ngroup: "Models", items: ['
        '{ href: "/runs", label: "Training", also: ["/sweeps"] }, { href: "/models", label: "Model registry" }]\n'
        'group: "System", items: [{ href: "/settings", label: "Settings" }]\n'
        'export const SECTIONS = { tabs: [{ href: "/nope", label: "Nope" }] }',
        "app/(app)/runs/page.tsx": 'href="/sweeps"',
        "app/(app)/sweeps/page.tsx": 'href="/models"',
        "app/(app)/models/page.tsx": "nada",
        "app/(app)/settings/page.tsx": "nada",
    }
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)
    ui_map = _load("ui_map")
    result = ui_map.build(tmp_path)
    assert (result["totals"]["menu_items"], result["totals"]["menu_groups"]) == (3, 1)
    # runs e sweeps são o mesmo item: o link entre elas não é uma ligação entre áreas.
    assert result["areas"]["/runs"]["leads_to"] == ["/models"] and result["totals"]["area_links"] == 1
    assert "em 1 grupos" in ui_map.render(result)
