"""V1 review fixes: forced shutdown stops the straggler handlers, liveness rules, numpy ties, the
images (CA hook, numpy, web .dockerignore), `make demo` against the compose ClickHouse and P-14(a)."""

from __future__ import annotations

import importlib.util
import os
import re
import threading
import time
from pathlib import Path

import pytest

from matrix_server import cli
from matrix_server.app import create_app
from matrix_server.config import Settings
from matrix_server.storage import jobs
from matrix_server.workers import context as job_context
from matrix_server.workers import health as worker_health
from matrix_server.workers import runner as worker_runner

ROOT = Path(__file__).resolve().parents[2]


def _app(tmp_path):
    return create_app(Settings(database_url=f"sqlite:///{tmp_path}/v1fix.db", span_store="memory"))


# --- V1-ops-1 / V1-security-1: forced release stops the handler -----------------------------------


def test_forced_release_marks_the_straggler_job_lost_before_handing_it_back(tmp_path, monkeypatch):
    app = _app(tmp_path)
    factory = app.state.session_factory
    from rbac_helpers import project_with_roles

    pid, _ = project_with_roles(factory, "V1 straggler")
    with factory() as s, s.begin():
        jobs.enqueue(s, pid, "v1.cells", {})
    started = threading.Event()
    seen: dict[str, object] = {}
    cells_after_release: list[float] = []
    released_at: list[float] = []

    def cells(_session, _job):
        lost = job_context.lost_event()
        seen["lost"] = lost
        started.set()
        # A pool of pending cells: each cell checks `lost` first, as evals/runner.py does.
        for _ in range(2000):
            if lost.is_set():
                return
            if released_at:
                cells_after_release.append(time.monotonic())
            time.sleep(0.01)

    monkeypatch.setitem(worker_runner.HANDLERS, "v1.cells", cells)
    real_release = worker_runner._release_worker_jobs

    def release(*args, **kwargs):
        # The handler must already be told to stop when the job goes back to the queue.
        seen["lost_at_release"] = seen["lost"].is_set()
        released_at.append(time.monotonic())
        return real_release(*args, **kwargs)

    monkeypatch.setattr(worker_runner, "_release_worker_jobs", release)
    stop = threading.Event()
    result: list[object] = []
    t = threading.Thread(
        target=lambda: result.append(worker_runner.run_forever(
            factory, poll_interval=0.05, stop_event=stop, worker_id="w", slots=1,
            kinds=["v1.cells"], shutdown_grace=0.2,
        )),
    )
    t.start()
    assert started.wait(5)
    stop.set()
    t.join(10)
    assert not t.is_alive()
    assert seen["lost_at_release"] is True
    assert result == [1]  # run_forever reports the stragglers, so the CLI can exit hard
    time.sleep(0.1)
    assert len(cells_after_release) <= 1  # no further cells after the release
    app.state.db_engine.dispose()


def test_cli_exits_hard_after_a_forced_release(monkeypatch):
    calls: list[object] = []

    class Engine:
        def dispose(self):
            calls.append("dispose")

    monkeypatch.setattr(cli.os, "_exit", lambda code: calls.append(("exit", code)))
    cli._finish_worker(Engine(), stragglers=0)
    assert calls == ["dispose"]  # a clean stop returns normally
    calls.clear()
    cli._finish_worker(Engine(), stragglers=2)
    assert calls == ["dispose", ("exit", 0)]  # no executor thread may outlive the release


# --- V1-correctness-2: the liveness file stops being refreshed ------------------------------------


def _run_liveness(factory, path, threads, seconds=0.3):
    stop = threading.Event()
    t = threading.Thread(target=worker_runner._liveness_loop, args=(factory, path, 0.02, stop, threads))
    t.start()
    time.sleep(seconds)
    stop.set()
    t.join(5)


def _backdated(path):
    worker_health.touch(path)
    old = time.time() - 600
    os.utime(path, (old, old))
    return path.stat().st_mtime


def test_liveness_file_is_refreshed_while_slots_and_database_are_alive(tmp_path):
    app = _app(tmp_path)
    path = tmp_path / "alive"
    before = _backdated(path)
    live = threading.Event()
    slot = threading.Thread(target=live.wait, daemon=True)
    slot.start()
    _run_liveness(app.state.session_factory, path, [slot])
    live.set()
    assert path.stat().st_mtime > before
    app.state.db_engine.dispose()


def test_liveness_file_is_not_refreshed_once_a_slot_died(tmp_path):
    app = _app(tmp_path)
    path = tmp_path / "alive"
    dead = threading.Thread(target=lambda: None)
    dead.start()
    dead.join()
    before = _backdated(path)
    _run_liveness(app.state.session_factory, path, [dead])
    assert path.stat().st_mtime == before
    app.state.db_engine.dispose()


def test_liveness_file_is_not_refreshed_when_the_database_fails(tmp_path):
    path = tmp_path / "alive"
    before = _backdated(path)
    live = threading.Event()
    slot = threading.Thread(target=live.wait, daemon=True)
    slot.start()

    def broken():
        raise RuntimeError("db down")

    _run_liveness(broken, path, [slot])
    live.set()
    assert path.stat().st_mtime == before


# --- V1-correctness-1: numpy k-means breaks exact ties like the pure path -------------------------


def test_numpy_kmeans_matches_the_pure_path_on_duplicate_points(monkeypatch):
    pytest.importorskip("numpy")
    import random

    from matrix_server.vectors import projection as proj

    real = proj._numpy
    mismatches = []
    # (distinct points, points, k): repeated embeddings, with k above the distinct count too.
    for seed in range(60):
        for n_distinct, n, k in ((3, 8, 4), (2, 8, 4), (5, 40, 6)):
            rng = random.Random(seed)
            distinct = []
            for _ in range(n_distinct):
                v = [rng.gauss(0, 1) for _ in range(16)]
                norm = sum(x * x for x in v) ** 0.5
                distinct.append([x / norm for x in v])
            vecs = [list(distinct[rng.randrange(n_distinct)]) for _ in range(n)]
            monkeypatch.setattr(proj, "_numpy", real)
            fast = proj.cluster_embeddings(vecs, k=k)
            monkeypatch.setattr(proj, "_numpy", lambda: None)
            slow = proj.cluster_embeddings(vecs, k=k)
            if fast != slow:
                mismatches.append((seed, n_distinct))
    assert mismatches == []


# --- V1-security-2: the web build context leaves env files out ------------------------------------


def test_web_dockerignore_excludes_env_files_and_local_artifacts():
    lines = {ln.strip() for ln in (ROOT / "apps" / "web" / ".dockerignore").read_text().splitlines()}
    for entry in (".env", ".env.*", "!.env.example", ".git", "coverage", "test-results", "*.tsbuildinfo"):
        assert entry in lines, entry


# --- V1-spec-5 / V1-spec-2: server image CA hook and numpy -----------------------------------------


def _dockerfile() -> str:
    return (ROOT / "server" / "Dockerfile").read_text()


def test_server_image_takes_a_proxy_ca_as_a_build_secret_on_every_uv_sync():
    text = _dockerfile()
    assert text.startswith("# syntax=docker/dockerfile:1")
    assert "ships no CA bundle" not in text  # python:*-slim already has ca-certificates
    runs = [block for block in re.split(r"\n(?=RUN |COPY |ENV |FROM |USER |WORKDIR |EXPOSE |CMD )", text)
            if block.startswith("RUN ") and "uv " in block]
    assert runs
    for block in runs:
        assert "--mount=type=secret,id=ca,required=false" in block, block
        assert "SSL_CERT_FILE=/run/secrets/ca" in block, block
    makefile = (ROOT / "Makefile").read_text()
    assert re.search(r"^server-image:", makefile, re.MULTILINE)
    assert "--secret id=ca$(comma)src=$(BUILD_CA)" in makefile


def test_server_image_installs_the_locked_numpy_for_the_vector_fast_paths():
    text = _dockerfile()
    assert "grep -E '^numpy=='" in text
    assert "uv export --frozen --no-dev --extra vectors-engines" in text
    assert "uv pip install --no-deps --python /app/.venv/bin/python" in text


# --- V1-spec-1: make demo reaches the compose ClickHouse ------------------------------------------


def _demo_db():
    spec = importlib.util.spec_from_file_location("demo_db", ROOT / "scripts" / "demo_db.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_demo_builds_the_clickhouse_url_with_the_compose_password(monkeypatch, capsys, tmp_path):
    demo = _demo_db()
    assert demo.clickhouse_url("p@ss/word") == "http://default:p%40ss%2Fword@localhost:8123"
    monkeypatch.setattr(demo, "ROOT", tmp_path)
    monkeypatch.delenv("MATRIX_CLICKHOUSE_URL", raising=False)
    monkeypatch.delenv("CLICKHOUSE_PASSWORD", raising=False)
    (tmp_path / "deploy").mkdir()
    (tmp_path / "deploy" / ".env").write_text("CLICKHOUSE_PASSWORD='s3cret'\n")
    assert demo.main(["--clickhouse"]) == 0
    assert capsys.readouterr().out.strip() == "http://default:s3cret@localhost:8123"
    monkeypatch.setenv("MATRIX_CLICKHOUSE_URL", "http://default:x@ch:8123")
    assert demo.main(["--clickhouse"]) == 0
    assert capsys.readouterr().out.strip() == "http://default:x@ch:8123"
    monkeypatch.delenv("MATRIX_CLICKHOUSE_URL")
    (tmp_path / "deploy" / ".env").write_text("")
    assert demo.main(["--clickhouse"]) == 1


def test_make_demo_exports_the_clickhouse_url():
    makefile = (ROOT / "Makefile").read_text()
    demo = makefile.split("\ndemo:", 1)[1].split("\n\n", 1)[0]
    assert "scripts/demo_db.py --clickhouse" in demo
    assert demo.count('MATRIX_CLICKHOUSE_URL="$$ch"') >= 1


# --- V1-spec-4: every required compose variable is documented as required --------------------------


def test_required_compose_variables_are_named_in_the_readme_and_compose_header():
    compose = (ROOT / "deploy" / "compose.yaml").read_text()
    required = set(re.findall(r"\$\{([A-Z_]+):\?", compose))
    assert {"RUSTFS_ACCESS_KEY", "RUSTFS_SECRET_KEY"} <= required
    header = compose.split("services:", 1)[0]
    readme = (ROOT / "README.md").read_text()
    windows = [readme[max(m.start() - 250, 0): m.end() + 250] for m in re.finditer("brigatórias", readme)]
    windows = [w for w in windows if "CLICKHOUSE_PASSWORD" in w]  # the compose lists of required vars
    assert len(windows) >= 2
    for name in required:
        assert name in header, name
        for window in windows:
            assert name in window, (name, window)
