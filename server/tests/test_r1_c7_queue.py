"""R1 of ciclo 7 (AND-97): the queue, database and Makefile items left by the final audit of ciclo 6 (Z1, AND-92).

- F1-L1: a job whose handler did not return in `release_wait` stays `running` until its lease ends (another
  worker could otherwise start it while this process still runs it), and the sandbox containers this process
  still holds are removed before it exits.
- F1-L2: on PostgreSQL the lease times come from the database's clock, so a worker whose host clock runs ahead
  neither writes a lease that is too long nor takes a healthy job from another worker.
- F1: a cancelled job keeps no lease or holder.
- B1 (residue): `make up` generates `POSTGRES_APP_PASSWORD` when `deploy/.env` predates it.
- J-L5: `make llm-pull` pulls the judge of `MATRIX_JUDGE_MODEL` and none for an `openai`/`anthropic` judge.

Each test failed on the code before R1 (the Makefile ones by pulling `qwen2.5:7b` regardless).
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from matrix_server.sandboxes import runner as sandbox_runner
from matrix_server.storage import jobs
from matrix_server.storage.db import Base, as_utc, init_db, make_engine, make_session_factory, utcnow
from matrix_server.storage.models import Job
from matrix_server.workers import runner
from matrix_server.workers.context import job_lost

PG_URL = os.environ.get("MATRIX_TEST_DATABASE_URL")
REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(params=["sqlite", "postgres"])
def factory(request, tmp_path):
    if request.param == "sqlite":
        eng = make_engine(f"sqlite:///{tmp_path / 'r1.db'}")
    else:
        if not PG_URL:
            pytest.skip("MATRIX_TEST_DATABASE_URL not set")
        eng = make_engine(PG_URL)
        Base.metadata.drop_all(eng)
    init_db(eng)
    yield make_session_factory(eng)
    if request.param == "postgres":
        Base.metadata.drop_all(eng)
    eng.dispose()


@pytest.fixture
def pg_factory():
    if not PG_URL:
        pytest.skip("MATRIX_TEST_DATABASE_URL not set")
    eng = make_engine(PG_URL)
    Base.metadata.drop_all(eng)
    init_db(eng)
    yield make_session_factory(eng)
    Base.metadata.drop_all(eng)
    eng.dispose()


@pytest.fixture(autouse=True)
def isolated_handlers(monkeypatch):
    monkeypatch.setattr(runner, "HANDLERS", {})
    monkeypatch.setattr(runner, "FINAL_FAILURE_HOOKS", {})


def _enqueue(factory, kind="r1.job", **kw) -> str:
    with factory() as s, s.begin():
        return jobs.enqueue(s, "p1", kind, {}, **kw).id


def _get(factory, job_id) -> Job:
    with factory() as s:
        return s.get(Job, job_id)


# --- F1-L1 --------------------------------------------------------------------------------------------------


def test_a_stubborn_sandbox_job_keeps_its_lease_and_its_container_is_removed_at_shutdown(factory, monkeypatch):
    removed: list[str] = []

    def fake_cleanup(name: str) -> None:
        removed.append(name)
        sandbox_runner.untrack_container(name)

    monkeypatch.setattr(sandbox_runner, "_force_cleanup_container", fake_cleanup)
    started, release = threading.Event(), threading.Event()

    def stubborn_sandbox(_session, _job):
        sandbox_runner.track_container("matrix-sbx-r1-test")  # what the sandbox engine does before `docker run`
        started.set()
        release.wait(20)  # a handler that does not stop when its job is flagged lost

    runner.HANDLERS["r1.sandbox"] = stubborn_sandbox
    job_id = _enqueue(factory, "r1.sandbox", max_attempts=3)
    stop = threading.Event()
    t = threading.Thread(target=runner.run_forever, kwargs={
        "session_factory": factory, "poll_interval": 0.02, "stop_event": stop, "worker_id": "w", "slots": 1,
        "kinds": ["r1.sandbox"], "shutdown_grace": 0.2, "release_wait": 0.3,
    })
    try:
        t.start()
        assert started.wait(5)
        stop.set()
        t.join(15)
        assert not t.is_alive()
        assert removed == ["matrix-sbx-r1-test"] and sandbox_runner.live_containers() == []
        row = _get(factory, job_id)
        # not queued again on an attempt that is not the last: no second run while this one may still go on
        assert row.status == "running" and row.locked_by == "w" and row.lease_expires_at is not None
        assert jobs.claim(factory, "w2", kinds=["r1.sandbox"]) is None
    finally:
        stop.set()
        release.set()
        t.join(15)
        sandbox_runner.untrack_container("matrix-sbx-r1-test")


def test_a_handler_that_returns_in_time_still_releases_its_job_at_once(factory):
    started = threading.Event()

    def polite(_session, _job):
        started.set()
        while not job_lost():
            threading.Event().wait(0.01)
        raise runner.JobLost("stopped")

    runner.HANDLERS["r1.polite"] = polite
    job_id = _enqueue(factory, "r1.polite", max_attempts=3)
    stop = threading.Event()
    t = threading.Thread(target=runner.run_forever, kwargs={
        "session_factory": factory, "poll_interval": 0.02, "stop_event": stop, "worker_id": "w", "slots": 1,
        "kinds": ["r1.polite"], "shutdown_grace": 0.2, "release_wait": 5,
    })
    t.start()
    assert started.wait(5)
    stop.set()
    t.join(15)
    row = _get(factory, job_id)
    assert row.status == "queued" and row.locked_by is None and row.lease_expires_at is None


def test_the_container_registry_tracks_and_removes_only_its_own(monkeypatch):
    removed: list[str] = []
    monkeypatch.setattr(sandbox_runner, "_force_cleanup_container",
                        lambda name: (removed.append(name), sandbox_runner.untrack_container(name)))
    sandbox_runner.track_container("a")
    sandbox_runner.track_container("b")
    sandbox_runner.untrack_container("a")
    try:
        assert sandbox_runner.remove_live_containers() == 1
        assert removed == ["b"] and sandbox_runner.live_containers() == []
    finally:
        sandbox_runner.untrack_container("b")


# --- F1-L2 --------------------------------------------------------------------------------------------------


def _seconds_after(value: datetime, reference: datetime) -> float:
    return (as_utc(value) - as_utc(reference)).total_seconds()


def test_the_lease_comes_from_the_database_clock_on_postgres(pg_factory, monkeypatch):
    factory = pg_factory
    real_utcnow = utcnow
    monkeypatch.setattr(jobs, "utcnow", lambda: real_utcnow() + timedelta(hours=2))  # this host runs 2 h ahead
    job_id = _enqueue(factory)
    with factory() as s:
        db_time = jobs.db_now(s)
    assert abs(_seconds_after(db_time, real_utcnow())) < 60
    assert abs(_seconds_after(_get(factory, job_id).run_after, db_time)) < 60  # not two hours in the future
    job = jobs.claim(factory, "w1", lease_seconds=300)
    assert job is not None and job.id == job_id
    row = _get(factory, job_id)
    assert 240 < _seconds_after(row.lease_expires_at, db_time) < 360  # not 2 h + 300 s
    assert jobs.heartbeat(factory, job_id, "w1", lease_seconds=300)
    row = _get(factory, job_id)
    assert 240 < _seconds_after(row.lease_expires_at, db_time) < 360


def test_a_worker_whose_clock_runs_ahead_does_not_take_a_healthy_job_on_postgres(pg_factory, monkeypatch):
    factory = pg_factory
    job_id = _enqueue(factory)
    assert jobs.claim(factory, "w1", lease_seconds=300).id == job_id  # a healthy holder, lease 5 min
    real_utcnow = utcnow
    monkeypatch.setattr(jobs, "utcnow", lambda: real_utcnow() + timedelta(hours=1))  # another host, 1 h ahead
    assert jobs.claim(factory, "w2", lease_seconds=300) is None
    row = _get(factory, job_id)
    assert row.locked_by == "w1" and row.attempts == 1


def test_sqlite_keeps_the_host_clock(tmp_path):
    eng = make_engine(f"sqlite:///{tmp_path / 'clock.db'}")
    try:
        init_db(eng)
        with make_session_factory(eng)() as s:
            assert abs((jobs.db_now(s) - datetime.now(UTC)).total_seconds()) < 5
    finally:
        eng.dispose()


# --- F1: cancellation -----------------------------------------------------------------------------------------


def test_a_cancelled_job_keeps_no_lease_or_holder(factory):
    job_id = _enqueue(factory)
    with factory() as s, s.begin():  # a queued job that still carries a lease from an earlier claim
        job = s.get(Job, job_id)
        job.lease_expires_at = utcnow() + timedelta(minutes=5)
        job.locked_by = "old"
        job.locked_at = utcnow()
    with factory() as s, s.begin():
        assert jobs.cancel_queued(s.get(Job, job_id))
    row = _get(factory, job_id)
    assert row.status == "cancelled" and row.lease_expires_at is None and row.locked_by is None


def test_a_running_job_is_not_cancelled_by_the_queue(factory):
    job_id = _enqueue(factory)
    assert jobs.claim(factory, "w1").id == job_id
    with factory() as s, s.begin():
        assert not jobs.cancel_queued(s.get(Job, job_id))
        assert not jobs.cancel_queued(None)
    assert _get(factory, job_id).status == "running"


def test_a_job_claimed_after_the_cancel_read_it_stays_running_with_its_lease(factory):
    """Z1 of ciclo 7 (R1-L1): the cancel endpoint reads the job (`queued`), a worker claims it, then the cancel
    commits. The loaded object still said `queued`, so the job became `cancelled` while running and kept the
    worker's lease and holder; the worker's heartbeat then failed."""
    job_id = _enqueue(factory)
    api = factory()
    try:
        stale = api.get(Job, job_id)
        assert stale.status == "queued"
        assert jobs.claim(factory, "w1").id == job_id
        assert not jobs.cancel_queued(stale)
        api.commit()
    finally:
        api.close()
    row = _get(factory, job_id)
    assert row.status == "running" and row.locked_by == "w1" and row.lease_expires_at is not None
    assert jobs.heartbeat(factory, job_id, "w1", lease_seconds=300)


# --- B1: POSTGRES_APP_PASSWORD on `make up` -------------------------------------------------------------------


def _ensure(env_file: Path, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "POSTGRES_APP_PASSWORD"}
    env.update(extra_env or {})
    return subprocess.run(
        [sys.executable, "-I", str(REPO / "scripts" / "ensure_app_password.py"), str(env_file)],
        capture_output=True, text=True, env=env, check=False,
    )


def test_make_up_generates_the_app_password_of_an_env_file_from_before_b1(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("POSTGRES_PASSWORD=owner-pw\nCLICKHOUSE_PASSWORD=ch-pw")  # no newline at the end
    env_file.chmod(0o600)
    result = _ensure(env_file)
    assert result.returncode == 0, result.stderr
    lines = env_file.read_text().splitlines()
    assert lines[:2] == ["POSTGRES_PASSWORD=owner-pw", "CLICKHOUSE_PASSWORD=ch-pw"]
    generated = [line.split("=", 1)[1] for line in lines if line.startswith("POSTGRES_APP_PASSWORD=")]
    assert len(generated) == 1 and len(generated[0]) == 48 and generated[0].isalnum()
    assert generated[0] not in result.stdout + result.stderr  # never printed
    assert "matrix_app" in result.stdout
    assert stat.S_IMODE(env_file.stat().st_mode) == 0o600
    before = env_file.read_text()
    assert _ensure(env_file).returncode == 0 and env_file.read_text() == before  # idempotent


def test_make_up_leaves_a_set_or_explicitly_empty_app_password_alone(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("POSTGRES_APP_PASSWORD=mine\n")
    assert _ensure(env_file).returncode == 0 and env_file.read_text() == "POSTGRES_APP_PASSWORD=mine\n"
    env_file.write_text("POSTGRES_APP_PASSWORD=\n")
    result = _ensure(env_file)
    assert result.returncode == 0 and env_file.read_text() == "POSTGRES_APP_PASSWORD=\n"
    assert "superusuário" in result.stderr
    env_file.write_text("POSTGRES_PASSWORD=x\n")
    assert _ensure(env_file, {"POSTGRES_APP_PASSWORD": "from-env"}).returncode == 0
    assert env_file.read_text() == "POSTGRES_PASSWORD=x\n"  # the environment wins in compose: nothing to do
    assert _ensure(tmp_path / "missing.env").returncode == 1


def test_the_makefile_runs_the_password_step_before_compose_up():
    text = (REPO / "Makefile").read_text()
    up = text.split("\nup:\n", 1)[1].split("\n\n", 1)[0]
    assert up.index("ensure_app_password.py") < up.index("$(COMPOSE) up")


# --- J-L5: `make llm-pull` and the judge ------------------------------------------------------------------------


def _llm_pull(tmp_path: Path, env_lines: list[str] | None, environ: dict[str, str] | None = None) -> list[str]:
    assert shutil.which("make"), "the Makefile tests need make (installed on the CI runners and the Mac)"
    # These tests read what the container path would pull through compose; on macOS the default is the native Ollama
    # (M0, AND-112), which pulls on the host and never calls compose.
    if env_lines is not None:
        (tmp_path / "deploy").mkdir(exist_ok=True)
        (tmp_path / "deploy" / ".env").write_text("\n".join(env_lines) + "\n")
    env = {k: v for k, v in os.environ.items() if not k.startswith("MATRIX_")}
    env.update(environ or {})
    result = subprocess.run(
        ["make", "-s", "-C", str(tmp_path), "-f", str(REPO / "Makefile"), "llm-pull", "COMPOSE=echo", "MATRIX_OLLAMA=container"],
        capture_output=True, text=True, env=env, check=False,
    )
    assert result.returncode == 0, result.stderr
    return [line.rsplit(" ", 1)[1] for line in result.stdout.splitlines() if " ollama pull " in line]


def test_llm_pull_pulls_the_default_judge_without_configuration(tmp_path):
    assert _llm_pull(tmp_path, None) == ["qwen2.5:0.5b", "all-minilm", "moondream", "qwen2.5:7b"]


def test_llm_pull_pulls_the_judge_model_of_the_env_file(tmp_path):
    pulled = _llm_pull(tmp_path, ["MATRIX_JUDGE_PROVIDER=", "MATRIX_JUDGE_MODEL=qwen2.5:14b"])
    assert pulled[-1] == "qwen2.5:14b" and "qwen2.5:7b" not in pulled
    pulled = _llm_pull(tmp_path, ["MATRIX_JUDGE_PROVIDER=ollama", "MATRIX_JUDGE_MODEL="])
    assert pulled[-1] == "qwen2.5:7b"
    pulled = _llm_pull(tmp_path, ["MATRIX_JUDGE_MODEL=qwen2.5:14b"], {"MATRIX_JUDGE_MODEL": "qwen2.5:3b"})
    assert pulled[-1] == "qwen2.5:3b"  # the environment wins over deploy/.env, as for the other models


def test_llm_pull_pulls_no_local_judge_for_a_remote_or_fake_judge(tmp_path):
    for provider in ("openai", "Anthropic", "fake"):
        pulled = _llm_pull(tmp_path, [f"MATRIX_JUDGE_PROVIDER={provider}", "MATRIX_JUDGE_MODEL=gpt-4o-mini"])
        assert pulled == ["qwen2.5:0.5b", "all-minilm", "moondream"], provider
