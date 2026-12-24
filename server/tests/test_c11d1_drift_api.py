"""D1 (ciclo 11, AND-133): drift reports from the request to the stored result, for each source, on SQLite and PostgreSQL;
isolation between projects, roles, pinned sources, failures and the project deletion."""

from __future__ import annotations

import hashlib
import json
import unicodedata
import uuid
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest
from fastapi.testclient import TestClient
from migration_helpers import PG_URL, private_pg_schema
from rbac_helpers import api_key_headers, project_with_roles
from sqlalchemy import func, select

from matrix_server import projects as project_ops
from matrix_server.app import create_app
from matrix_server.artifacts import build_artifact_store
from matrix_server.config import Settings
from matrix_server.domain.spans import Span, SpanKind
from matrix_server.drift import sources
from matrix_server.storage import jobs
from matrix_server.storage.models import Dataset, DriftReport, Job
from matrix_server.workers import artifact_handlers, drift_handlers, online_handlers, runner
from matrix_server.workers.context import JobLost

runner.load_handler_modules()

URL = "/api/v1/drift/reports"
T0 = datetime(2026, 12, 1, tzinfo=UTC)


class Env:
    def __init__(self, url: str, tmp_path) -> None:
        settings = Settings(database_url=url, span_store="memory", artifact_local_dir=str(tmp_path / "a"))
        self.app = create_app(settings)
        self.client = TestClient(self.app)
        self.factory = self.app.state.session_factory
        self.project_id, self.roles = project_with_roles(self.factory, "one")
        self.other_id, self.other = project_with_roles(self.factory, "two")
        self.member = self.roles["member"]
        self.spans = self.app.state.span_store
        artifact_handlers.set_artifact_store(build_artifact_store(settings))
        online_handlers.set_span_store(self.spans)

    def data_set(self, name: str, files: dict[str, bytes], headers=None) -> int:
        """A new version of the data-set with these files; returns its number."""
        headers = headers or self.member
        self.client.post("/api/v1/data-sets", json={"name": name}, headers=headers)
        entries = []
        for path, data in files.items():
            art = self.client.post("/api/v1/artifacts", content=data, headers={
                **headers, "x-filename": "f", "content-type": "application/octet-stream",
                "x-sha256": hashlib.sha256(data).hexdigest()})
            assert art.status_code == 201, art.text
            entries.append({"path": path, "artifact_id": art.json()["id"]})
        r = self.client.post(f"/api/v1/data-sets/{name}/versions", json={"files": entries}, headers=headers)
        assert r.status_code == 201, r.text
        return r.json()["version"]

    def post(self, reference, current, headers=None, **options):
        return self.client.post(URL, json={"reference": reference, "current": current, **options},
                                headers=headers or self.member)

    def run_jobs(self) -> None:
        while runner.run_once(self.factory, "w"):
            pass

    def report(self, reference, current, **options) -> dict:
        r = self.post(reference, current, **options)
        assert r.status_code == 202, r.text
        assert r.json()["status"] == "queued"
        self.run_jobs()
        got = self.client.get(f"{URL}/{r.json()['id']}", headers=self.member)
        assert got.status_code == 200, got.text
        return got.json()


@pytest.fixture(params=["sqlite", "postgres"])
def env(request, tmp_path):
    if request.param == "postgres" and not PG_URL:
        pytest.skip("MATRIX_TEST_DATABASE_URL not set")
    from contextlib import nullcontext

    schema = private_pg_schema("c11d1") if request.param == "postgres" else nullcontext(f"sqlite:///{tmp_path}/d.db")
    with schema as url:
        e = Env(url, tmp_path)
        try:
            yield e
        finally:
            artifact_handlers.set_artifact_store(None)
            online_handlers.set_span_store(None)
            e.app.state.db_engine.dispose()


def _file(name: str, path: str | None = None, **kw) -> dict:
    return {"type": "dataset_version", "ref": name, **({"path": path} if path else {}), **kw}


def _csv(rng, n: int, shift: float = 0.0, sep: str = ",") -> bytes:
    lines = [sep.join(("price", "age", "plan"))]
    for price, age, plan in zip(rng.normal(100 + shift, 10, n), rng.normal(40, 8, n), rng.choice(["a", "b"], n), strict=True):
        lines.append(sep.join((f"{price:.3f}", f"{age:.3f}", plan)))
    return "\n".join(lines).encode()


@pytest.fixture
def rng():
    return np.random.default_rng(3)


def _by_name(report: dict) -> dict:
    return {c["name"]: c for c in report["columns"]}


def test_csv_versions_end_to_end(env, rng):
    env.data_set("sales", {"t.csv": _csv(rng, 300)})
    env.data_set("sales", {"t.csv": _csv(rng, 300, shift=15)})
    report = env.report(_file("sales@1"), _file("sales"), name="v1 x v2")
    assert (report["status"], report["error"], report["name"]) == ("done", None, "v1 x v2")
    columns = _by_name(report)
    assert {n: (c["kind"], c["verdict"]) for n, c in columns.items()} == {
        "price": ("numeric", "drift"), "age": ("numeric", "no_drift"), "plan": ("categorical", "no_drift")}
    assert columns["price"]["p_value"] < 1e-6 and len(columns["price"]["histogram"]["edges"]) <= 51
    assert report["summary"]["rows"] == {"reference": {"sampled": 300, "total": 300},
                                         "current": {"sampled": 300, "total": 300}}
    # `latest` was pinned when the report was created.
    assert report["config"]["current"]["ref"] == "sales@2" and report["config"]["current"]["path"] == "t.csv"
    assert report["started_at"] and report["finished_at"]

    listed = env.client.get(URL, headers=env.roles["viewer"]).json()
    assert listed["total"] == 1 and listed["items"][0]["summary"]["drifted"] == 1
    assert "columns" not in listed["items"][0]


def test_jsonl_against_csv_with_nulls_and_schema_changes(env, rng):
    env.data_set("ref", {"data/t.csv": _csv(rng, 200, sep=";"), "README.md": b"x"})
    rows = [{"price": float(p), "age": None if i % 2 else 40.0 + i / 10, "extra": {"deep": i}}
            for i, p in enumerate(rng.normal(100, 10, 200))]
    env.data_set("cur", {"t.jsonl": "\n".join(map(json.dumps, rows)).encode()})
    report = env.report(_file("ref"), _file("cur", "t.jsonl"))
    quality = report["quality"]
    assert quality["schema"] == {"missing": ["plan"], "extra": ["extra.deep"], "type_changes": []}
    assert quality["nulls"]["age"]["verdict"] == "drift" and quality["nulls"]["age"]["current"] == 0.5
    assert _by_name(report)["price"]["verdict"] == "no_drift"


def test_csv_details(env):
    text = "\ufeffname,value,,name\r\n" + "\r\n".join(
        f'"a, {i}\nsegunda linha",{i},NA' for i in range(40)) + "\r\n\r\n"
    env.data_set("d", {"t.csv": text.encode()})
    report = env.report(_file("d"), _file("d"), columns=["name", "value", "column_3", "name_2"])
    columns = _by_name(report)
    assert report["summary"]["rows"]["reference"]["total"] == 40
    assert columns["value"]["reference"]["mean"] == pytest.approx(19.5)
    assert columns["column_3"]["reference"]["nulls"] == columns["name_2"]["reference"]["nulls"] == 40
    assert columns["name"]["reference"]["count"] == 40


def test_sampling_is_uniform_and_repeatable(env):
    body = "x\n" + "\n".join(str(i) for i in range(20_000))
    env.data_set("big", {"t.csv": body.encode()})
    source = _file("big", sample=2000)
    first, second = env.report(source, source), env.report(source, source)
    assert first["columns"] == second["columns"]
    assert first["summary"]["rows"]["current"] == {"sampled": 2000, "total": 20_000}
    assert _by_name(first)["x"]["reference"]["mean"] == pytest.approx(10_000, rel=0.05)


def _golden(env, n: int, text: str, headers=None) -> str:
    headers = headers or env.member
    ds = env.client.post("/api/v1/datasets", json={"name": uuid.uuid4().hex}, headers=headers).json()["id"]
    for i in range(n):
        r = env.client.post(f"/api/v1/datasets/{ds}/items", headers=headers, json={
            "input": {"question": f"{text} {i}?"}, "expected_output": f"a resposta é {i}", "context": ["c"] * (i % 2),
            "metadata": {"difficulty": i % 3}})
        assert r.status_code == 201, r.text
    return ds


def test_golden_dataset_items_and_commit(env):
    ds = _golden(env, 60, "qual é o prazo de entrega do pedido")
    commit = env.client.post(f"/api/v1/datasets/{ds}/commits", headers=env.member,
                             json={"message": "v1", "snapshot_from_working_tree": True})
    assert commit.status_code in (200, 201), commit.text
    longer = _golden(env, 60, "por favor me explique com muitos detalhes e sem pressa qual é o prazo de entrega do pedido")
    report = env.report({"type": "golden_dataset", "ref": f"{ds}@{commit.json()['id']}"},
                        {"type": "golden_dataset", "ref": longer})
    columns = _by_name(report)
    assert set(columns) >= {"input.question", "expected_output", "context_chunks", "metadata.difficulty"}
    assert (columns["input.question"]["kind"], columns["input.question"]["verdict"]) == ("text", "drift")
    assert columns["metadata.difficulty"]["verdict"] == "no_drift"
    assert report["text"]["input.question"]["descriptors"]["length"]["verdict"] == "drift"


def _traces(env, project_id: str, start: datetime, n: int, latency: float, model: str, seed: int) -> None:
    rng = np.random.default_rng(seed)
    out = []
    for i, ms in enumerate(rng.gamma(20, latency / 20, n)):
        trace, begin = uuid.uuid4().hex, start + timedelta(minutes=i)
        end = begin + timedelta(milliseconds=float(ms))
        common = {"trace_id": trace, "start_time": begin, "end_time": end, "project_id": project_id, "status": "ok"}
        out.append(Span(span_id="a" * 16, name="chat", kind=SpanKind.CHAIN, input=f"qual o prazo do pedido {i}",
                        output=f"o pedido {i} chega amanhã", **common))
        out.append(Span(span_id="b" * 16, parent_span_id="a" * 16, name="llm", kind=SpanKind.LLM, model=model,
                        input_tokens=int(rng.integers(90, 110)), output_tokens=20, cost_usd=0.0, **common))
    env.spans.insert(out)


def _window(start: datetime, end: datetime | None = None, **kw) -> dict:
    return {"type": "traces", "window": {"from": start.isoformat(), **({"to": end.isoformat()} if end else {})}, **kw}


def test_trace_windows(env):
    week = T0 + timedelta(days=7)
    _traces(env, env.project_id, T0, 150, 200, "qwen2.5:0.5b", 1)
    _traces(env, env.project_id, week, 150, 400, "qwen2.5:7b", 2)
    _traces(env, env.other_id, T0, 500, 9000, "of-another-project", 3)
    report = env.report(_window(T0, week), _window(week, week + timedelta(days=1), ref="chat"))
    columns = _by_name(report)
    assert set(columns) == set(sources.TRACE_COLUMNS)
    assert report["summary"]["rows"] == {s: {"sampled": 150, "total": 150} for s in ("reference", "current")}
    assert {n: c["verdict"] for n, c in columns.items()} == {
        "latency_ms": "drift", "input_tokens": "no_drift", "output_tokens": "no_drift", "cost_usd": "no_drift",
        "status": "no_drift", "model": "drift", "input": "no_drift", "output": "no_drift"}
    assert columns["input"]["kind"] == columns["output"]["kind"] == "text"
    assert columns["model"]["histogram"]["categories"] == ["qwen2.5:0.5b", "qwen2.5:7b"]
    assert "of-another-project" not in json.dumps(report)


def test_a_window_with_few_traces_gives_no_verdict(env):
    _traces(env, env.project_id, T0, 5, 200, "m", 1)
    report = env.report(_window(T0, T0 + timedelta(days=1)), _window(T0 + timedelta(days=1), T0 + timedelta(days=2)))
    assert report["status"] == "done"
    assert report["summary"]["verdict"] == "insufficient_data"
    assert all(c["drifted"] is None for c in report["columns"])


def test_nothing_crosses_projects(env, rng):
    env.data_set("mine", {"t.csv": _csv(rng, 40)})
    env.data_set("theirs", {"t.csv": _csv(rng, 40)}, headers=env.other["member"])
    their_golden = _golden(env, 1, "x", headers=env.other["member"])
    mine = _file("mine")
    assert env.post(mine, _file("theirs")).status_code == 404
    r = env.post({"type": "golden_dataset", "ref": their_golden}, mine)
    assert r.status_code == 404 and r.json()["detail"] == "reference: dataset not found"
    report = env.report(mine, mine)
    for method_url in (f"{URL}/{report['id']}",):
        assert env.client.get(method_url, headers=env.other["owner"]).status_code == 404
    assert env.client.get(URL, headers=env.other["owner"]).json()["items"] == []
    # A config that names another project's version (never written by the API) reads nothing either.
    with env.factory() as s, s.begin():
        stolen = DriftReport(project_id=env.other_id, name="x", config=report["config"])
        s.add(stolen)
        s.flush()
        s.add(Job(project_id=env.other_id, kind="drift.report", payload={"report_id": stolen.id}))
        stolen_id = stolen.id
    env.run_jobs()
    got = env.client.get(f"{URL}/{stolen_id}", headers=env.other["viewer"]).json()
    assert (got["status"], got["error"], got["columns"]) == ("failed", "mine@1 was deleted", None)


def test_roles(env, rng):
    env.data_set("d", {"t.csv": _csv(rng, 40)})
    body = _file("d")
    assert env.post(body, body, headers=env.roles["viewer"]).status_code == 403
    assert env.post(body, body, headers=api_key_headers(env.factory, env.project_id, ("read",))).status_code == 403
    assert env.post(body, body, headers=api_key_headers(env.factory, env.project_id, ("write",))).status_code == 202
    assert env.client.post(URL, json={"reference": body, "current": body}).status_code == 401
    assert env.client.get(URL, headers=env.roles["viewer"]).status_code == 200
    assert env.client.get(URL, headers=api_key_headers(env.factory, env.project_id, ("ingest",))).status_code == 403


def test_requests_that_cannot_work_are_refused(env, rng):
    env.data_set("two", {"a.csv": b"x\n1", "b.jsonl": b"{}", "c.txt": b"x"})
    ok = _file("two", "a.csv")
    cases = [
        (422, {"current": _file("two")}, "2 CSV"),
        (422, {"current": _file("two", "c.txt")}, "only .csv"),
        (404, {"current": _file("two", "zzz.csv")}, "file not found"),
        (404, {"current": _file("two@9", "a.csv")}, "version not found"),
        (404, {"current": _file("nope")}, "data-set not found"),
        (404, {"current": {"type": "golden_dataset", "ref": "nope"}}, "dataset not found"),
        (422, {"current": {"type": "runs_table", "ref": "x"}}, "runs_table"),
        (422, {"current": _window(T0 + timedelta(days=36500))}, "future"),
        (422, {"current": _window(T0, T0 - timedelta(days=1))}, "after window.from"),
        (422, {"current": {"type": "traces", "window": {"from": "2026-12-01T00:00:00"}}}, "timezone"),
        (422, {"forbidden_patterns": ["("]}, "forbidden_patterns[0]"),
        (422, {"tests": {"x": "anova"}}, "x"),
        (422, {"text_columns": ["x"], "tests": {"x": "ks"}}, "no test of its own"),
        (422, {"columns": ["y"], "tests": {"x": "ks"}}, "not in `columns`"),
        (422, {"alpha": 0}, "alpha"),
        (422, {"surprise": 1}, "surprise"),
    ]
    for status, change, message in cases:
        r = env.client.post(URL, json={"reference": ok, "current": ok, **change}, headers=env.member)
        assert r.status_code == status and message in r.text, (change, r.status_code, r.text)
    with env.factory() as s:
        assert s.scalar(select(func.count(DriftReport.id))) == 0
    assert env.client.get(f"{URL}/nope", headers=env.member).status_code == 404
    assert env.client.get(f"{URL}/%00", headers=env.member).status_code == 404


@pytest.mark.parametrize(("path", "data", "message"), [
    ("t.jsonl", b'{"a": 1}\nnot json\n', "line 2 is not valid JSON"),
    ("t.jsonl", b"[1]\n", "line 1 is not a JSON object"),
    ("t.csv", ",".join(f"c{i}" for i in range(201)).encode(), "201 columns"),
    ("t.csv", b"a\n" + b"x" * 200_000, "invalid CSV near line 2"),
])
def test_a_bad_file_fails_once_with_the_reason(env, path, data, message):
    env.data_set("bad", {path: data})
    report = env.report(_file("bad"), _file("bad"))
    assert report["status"] == "failed" and message in report["error"], report["error"]
    with env.factory() as s:
        job = s.scalars(select(Job).where(Job.kind == "drift.report")).one()
        assert (job.status, job.attempts) == ("failed", 1)


def test_an_unexpected_error_is_retried_and_its_text_is_not_shown(env, rng, monkeypatch):
    env.data_set("d", {"t.csv": _csv(rng, 40)})
    report_id = env.post(_file("d"), _file("d")).json()["id"]

    def boom(*_a, **_k):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(drift_handlers, "load", boom)
    assert runner.run_once(env.factory, "w")
    got = env.client.get(f"{URL}/{report_id}", headers=env.member).json()
    assert (got["status"], got["error"]) == ("queued", "internal error: RuntimeError")
    monkeypatch.undo()
    online_handlers.set_span_store(env.spans)
    with env.factory() as s, s.begin():
        s.scalars(select(Job).where(Job.kind == "drift.report")).one().run_after = T0
    env.run_jobs()
    got = env.client.get(f"{URL}/{report_id}", headers=env.member).json()
    assert (got["status"], got["error"]) == ("done", None)


def test_a_lost_lease_leaves_the_report_to_its_new_owner(env, rng, monkeypatch):
    env.data_set("d", {"t.csv": _csv(rng, 40)})
    report_id = env.post(_file("d"), _file("d")).json()["id"]
    monkeypatch.setattr(drift_handlers, "job_lost", lambda: True)
    with env.factory() as s:
        job = s.scalars(select(Job).where(Job.kind == "drift.report")).one()
        with pytest.raises(JobLost):
            drift_handlers.run_drift_report(s, job)
    got = env.client.get(f"{URL}/{report_id}", headers=env.member).json()
    assert (got["status"], got["columns"]) == ("running", None)
    job.error = jobs.LEASE_EXPIRED_ERROR
    drift_handlers.settle_failed_report(env.factory, job)
    got = env.client.get(f"{URL}/{report_id}", headers=env.member).json()
    assert got["status"] == "failed" and "lease expired" in got["error"]


@pytest.mark.parametrize("error", [ConnectionError("x"), sources.SourceError("x")])
def test_a_worker_that_lost_its_lease_does_not_undo_a_finished_report(env, rng, monkeypatch, error):
    """The stalled worker fails after another one claimed the job and finished the report, without having noticed."""
    env.data_set("d", {"t.csv": _csv(rng, 40)})
    report_id = env.post(_file("d"), _file("d")).json()["id"]
    with env.factory() as s, s.begin():
        s.scalars(select(Job).where(Job.kind == "drift.report")).one().attempts = 1
    with env.factory() as s:
        stale = s.scalars(select(Job).where(Job.kind == "drift.report")).one()
        s.expunge(stale)
    real = drift_handlers.load

    def stalled(*_a, **_k):
        monkeypatch.setattr(drift_handlers, "load", real)
        env.run_jobs()  # the other worker claims the job (attempt 2) and finishes it
        raise error

    monkeypatch.setattr(drift_handlers, "load", stalled)
    with env.factory() as s, pytest.raises(type(error)):
        drift_handlers.run_drift_report(s, stale)
    got = env.client.get(f"{URL}/{report_id}", headers=env.member).json()
    assert (got["status"], got["error"]) == ("done", None) and got["columns"]


def test_a_golden_dataset_deleted_before_the_job_is_a_failure(env):
    ds = _golden(env, 3, "x")
    body = {"type": "golden_dataset", "ref": ds}
    report_id = env.post(body, body).json()["id"]
    with env.factory() as s, s.begin():
        s.delete(s.get(Dataset, ds))
    env.run_jobs()
    got = env.client.get(f"{URL}/{report_id}", headers=env.member).json()
    assert got["status"] == "failed" and "was deleted" in got["error"]


def test_names_and_paths_the_database_sees(env):
    env.data_set("d", {"produção.csv": b"x\n1"})
    decomposed = unicodedata.normalize("NFD", "produção.csv")
    assert env.post(_file("d", decomposed), _file("d")).status_code == 202
    assert env.post(_file("d"), _file("d"), name="a\u0000b").status_code == 422
    assert env.post(_window(T0, ref="a\u0000b"), _file("d")).status_code == 422


def test_text_no_database_accepts_is_cleaned(env):
    rows = [{"k\u0000": "a\u0000b", "s": "\ud800"}] * 40
    env.data_set("odd", {"t.jsonl": "\n".join(json.dumps(r) for r in rows).encode()})
    report = env.report(_file("odd"), _file("odd"))
    assert report["status"] == "done"
    columns = _by_name(report)
    assert columns["k"]["histogram"]["categories"] == ["ab"] and columns["s"]["histogram"]["categories"] == ["?"]


def test_deleting_the_project_sweeps_its_reports(env, rng):
    env.data_set("d", {"t.csv": _csv(rng, 40)})
    env.report(_file("d"), _file("d"))
    with env.factory() as s, s.begin():
        project_ops.delete_project(s, env.project_id)
    with env.factory() as s:
        assert s.scalar(select(func.count(DriftReport.id))) == 0


# --- reading files, without the API ----------------------------------------------------------------


class _Body:
    """What boto3 returns for an object: `read(n)` and little else."""

    def __init__(self, data: bytes) -> None:
        self._data = data

    def read(self, n: int = -1) -> bytes:
        out, self._data = self._data[:n], self._data[n:]
        return out


def test_an_object_store_body_is_read_by_lines():
    import io

    data = ("\ufeffa,b\n" + "1,é\n" * 5000).encode()
    lines = list(sources._lines(io.BufferedReader(sources._Raw(_Body(data)), 4096)))
    assert lines[0] == "a,b\n" and len(lines) == 5001 and lines[-1] == "1,é\n"


def test_an_endless_line_is_refused(monkeypatch):
    import io

    monkeypatch.setattr(sources, "MAX_LINE_BYTES", 100)
    with pytest.raises(sources.SourceError, match="longer than 100 bytes"):
        list(sources._lines(io.BytesIO(b"x" * 101)))


def test_the_sample_shrinks_for_wide_tables(monkeypatch):
    monkeypatch.setattr(sources, "MAX_CELLS", 1000)
    rows, seen, shrunk = sources._reservoir(({f"c{j}": i for j in range(10)} for i in range(500)), 400, lambda: None)
    assert (len(rows), seen, shrunk) == (100, 500, True)


def test_the_sample_shrinks_when_its_texts_are_too_long(monkeypatch):
    monkeypatch.setattr(sources, "MAX_CHARS", 1000)
    rows, seen, shrunk = sources._reservoir(({"t": "x" * 10} for _ in range(5000)), 400, lambda: None)
    assert seen == 5000 and shrunk and 1 <= len(rows) <= 100


def test_a_trace_sample_cut_by_memory_says_so():
    class Store:
        def sample_traces(self, project_id, **kw):
            assert kw["max_total_chars"] == sources.MAX_CHARS
            kw["check"]()
            return [dict.fromkeys(sources.TRACE_COLUMNS)] * 3, 50

    calls = []
    source = {"type": "traces", "ref": None, "sample": 10,
              "window": {"from": "2026-12-01T00:00:00Z", "to": "2026-12-02T00:00:00Z"}}
    table = sources._load_traces("p", source, Store(), None, lambda: calls.append(1))
    assert (table.rows, table.total_rows, calls) == (3, 50, [1]) and "cut to 3 rows" in table.warnings[0]
