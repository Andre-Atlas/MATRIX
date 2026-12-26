"""J1 (AND-71, ADR-019): judge calibration set, `judge.calibrate` and agreement with human labels."""

from __future__ import annotations

import importlib.util
import json
import threading
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fake_ollama import DEFAULT_JUDGE_MODEL, serve_fake_ollama
from sqlalchemy import select
from test_datasets_api import ADMIN, db_url, make_client  # noqa: F401  (db_url is a fixture)

from matrix_server.evals import calibration as cal
from matrix_server.evals.judge import HeuristicJudge, LLMJudge
from matrix_server.evals.metrics import context_precision_score
from matrix_server.evals.providers import FakeProvider, HashingEmbedder
from matrix_server.storage.db import Base, make_engine
from matrix_server.storage.models import AuditLog, JudgeCalibration
from matrix_server.workers import calibration_handlers, runner
from matrix_server.workers.context import JobContext, JobLost, current_job

runner.load_handler_modules()

SERVER_DIR = Path(__file__).resolve().parents[1]
FRAGMENT = SERVER_DIR / "migrations" / "fragments" / "j1_judge_calibration.py"
REV_0013 = SERVER_DIR / "migrations" / "versions" / "20261219_0013_ciclo5.py"
STARTER = SERVER_DIR / "src" / "matrix_server" / "evals" / "calibration_starter.json"
# One reply that every judge step accepts: statements, verdicts, questions and a G-Eval score.
GOOD_REPLY = json.dumps({"statements": ["a"], "verdict": 1, "reason": "ok", "questions": ["q"],
                         "steps": ["s"], "reasoning": "r", "score": 4})


# --------------------------------------------------------------------------- statistics


def test_spearman_known_values_ties_and_undefined():
    assert cal.spearman([0.1, 0.2, 0.3, 0.4], [1, 2, 3, 4]) == pytest.approx(1.0)
    assert cal.spearman([0.1, 0.2, 0.3, 0.4], [4, 3, 2, 1]) == pytest.approx(-1.0)
    # Ties take the mean rank: x ranks [1, 2.5, 2.5, 4], y ranks [1, 2, 3, 4].
    assert cal.spearman([0.0, 0.5, 0.5, 1.0], [0.1, 0.2, 0.3, 0.4]) == pytest.approx(0.9486833, abs=1e-6)
    assert cal.spearman([0.5, 0.5, 0.5], [0.1, 0.2, 0.3]) is None  # constant side: undefined, not zero
    assert cal.spearman([0.1, 0.2], [0.1, 0.2]) is None  # too few pairs
    with pytest.raises(ValueError):
        cal.spearman([0.1], [0.1, 0.2])


def test_weighted_kappa_quadratic_over_bands():
    assert cal.weighted_kappa([0.0, 0.5, 1.0], [0.1, 0.45, 0.95]) == pytest.approx(1.0)  # same bands
    # Bands a=[0, 4, 2], b=[4, 0, 2]: hand-computed quadratic kappa is -1.
    assert cal.weighted_kappa([0.0, 1.0, 0.5], [1.0, 0.0, 0.5]) == pytest.approx(-1.0)
    # Bands a=[0, 1, 2, 3], b=[0, 1, 2, 4]: observed weighted disagreement 1/16; expected (1/4)(56/16).
    assert cal.weighted_kappa([0.0, 0.2, 0.4, 0.6], [0.0, 0.2, 0.4, 0.8]) == pytest.approx(1 - (1 / 16) / (56 / 64))
    assert cal.weighted_kappa([0.1, 0.1, 0.1], [0.1, 0.15, 0.19]) is None  # one band each: undefined
    assert cal.weighted_kappa([0.1, 0.9], [0.1, 0.9]) is None


def test_bands_mae_and_metric_summary_counts_without_imputing():
    assert [cal.band(v) for v in (0.0, 0.19999, 0.2, 0.79999, 0.8, 1.0)] == [0, 0, 1, 3, 4, 4]
    assert cal.mean_absolute_error([0.0, 1.0], [0.5, 0.5]) == pytest.approx(0.5)
    assert cal.mean_absolute_error([], []) is None

    def row(human, judge, **flags):
        return cal.CaseRow(item_key="k", metric="faithfulness", human=human, judge=judge,
                           not_evaluated=flags.get("ne", False), error=flags.get("err", False), ms=10.0, reason="")

    rows = [row(1.0, 1.0), row(0.0, 0.25), row(0.5, 0.5), row(1.0, None, ne=True), row(0.5, None, err=True),
            row(0.5, None)]
    out = cal.summarize_metric(rows)
    assert out["labeled"] == 6 and out["pairs"] == 3
    assert out["not_evaluated"] == 1 and out["not_evaluated_rate"] == pytest.approx(1 / 6, abs=1e-6)
    assert out["errors"] == 1 and out["not_applicable"] == 1
    assert out["mae"] == pytest.approx(0.25 / 3, abs=1e-6)
    assert out["spearman"] == pytest.approx(1.0) and out["mean_ms_per_case"] == pytest.approx(10.0)
    empty = cal.summarize_metric([])
    assert empty["labeled"] == 0 and empty["spearman"] is None and empty["not_evaluated_rate"] is None


# --------------------------------------------------------------------------- cases and provenance


def test_parse_case_keeps_valid_labels_and_lists_the_rest():
    item = {"item_key": "k1", "input": {"question": "q"}, "expected_output": "e", "context": ["c", 3],
            "metadata": {"calibration": {"output": "o", "draft": True, "criteria": "  be right ",
                                         "labels": {"faithfulness": 1, "g_eval": 1.5, "answer_relevancy": True,
                                                    "bogus": 0.5, "context_precision": float("nan")}}}}
    case = cal.parse_case(item)
    assert case is not None and case.labels == {"faithfulness": 1.0}
    assert case.invalid_labels == ["answer_relevancy", "bogus", "context_precision", "g_eval"]
    assert case.contexts == ["c"] and case.criteria == "be right" and case.draft is True
    assert cal.parse_case({"metadata": {}}) is None
    assert cal.parse_case({"metadata": {"calibration": {"labels": {"faithfulness": 1}}}}) is None  # no output


def test_prompt_hash_names_what_the_judge_is_asked():
    llm = LLMJudge(FakeProvider(), "m")
    assert cal.judge_prompt_hash(llm) == cal.judge_prompt_hash(LLMJudge(FakeProvider(), "other-model"))
    assert cal.judge_prompt_hash(llm) != cal.judge_prompt_hash(LLMJudge(FakeProvider(), "m", params={"format": "json"}))
    assert cal.judge_prompt_hash(llm) != cal.judge_prompt_hash(LLMJudge(FakeProvider(), "m", parse_retries=1))
    heuristic = cal.judge_prompt_hash(HeuristicJudge())
    assert heuristic == cal.judge_prompt_hash(HeuristicJudge()) and heuristic != cal.judge_prompt_hash(llm)
    assert len(heuristic) == 64 and cal.judge_prompt_hash(None) is None


def test_starter_set_is_reviewed_and_labeled_with_dozens_of_cases_per_metric():
    doc = json.loads(STARTER.read_text(encoding="utf-8"))
    # Version 2: the labels Claude wrote were reviewed and approved by André (AND-79, 19/12/2026).
    # Version 3 (N1, cycle 10): labels of the three judged RAG metrics, written by Claude, listed as unreviewed.
    # Version 4 (N2, cycle 10): 25 conversations with labels of the four conversation metrics, unreviewed too.
    assert doc["version"] == 4 and doc["draft"] is False and "revisados" in doc["description"]
    assert doc["unreviewed_metrics"] == ["context_recall", "factual_correctness", "noise_sensitivity",
                                         "agent_goal_accuracy", "knowledge_retention", "role_adherence",
                                         "conversation_completeness"]
    assert set(doc["unreviewed_metrics"]) <= set(cal.CALIBRATION_METRICS)
    cases = [cal.parse_case(c) for c in doc["cases"]]
    assert all(c is not None and not c.draft and not c.invalid_labels for c in cases)
    assert all("draft" not in raw["metadata"]["calibration"] for raw in doc["cases"])
    assert len({c.item_key for c in cases}) == len(cases)
    for metric in cal.CALIBRATION_METRICS:
        labels = [c.labels[metric] for c in cases if metric in c.labels]
        spread = 2 if metric == "agent_goal_accuracy" else 3  # reached or not: this one has no middle
        assert len(labels) >= 20 and len(set(labels)) >= spread, metric  # so agreement means something
    for raw in doc["cases"]:  # the context precision label is the Ragas formula over the stated relevance
        block = raw["metadata"]["calibration"]
        if "context_precision" not in block["labels"]:  # the v3 and v4 cases carry only unreviewed labels
            assert set(block["labels"]) <= set(doc["unreviewed_metrics"])
            continue
        expected = context_precision_score([bool(v) for v in block["chunk_relevance"]])
        assert block["labels"]["context_precision"] == pytest.approx(expected, abs=1e-4)


# --------------------------------------------------------------------------- API and job


@pytest.fixture
def env(db_url, monkeypatch):  # noqa: F811
    monkeypatch.delenv("MATRIX_JUDGE_PROVIDER", raising=False)
    monkeypatch.delenv("MATRIX_JUDGE_MODEL", raising=False)
    client = make_client(db_url)
    resp = client.post("/api/v1/admin/projects", json={"name": "one"}, headers=ADMIN)
    auth = {"Authorization": f"Bearer {resp.json()['api_key']}"}
    other = client.post("/api/v1/admin/projects", json={"name": "two"}, headers=ADMIN).json()
    yield {"client": client, "auth": auth, "other": {"Authorization": f"Bearer {other['api_key']}"}}
    client.app.state.db_engine.dispose()


@pytest.fixture
def fake(env, monkeypatch):
    with serve_fake_ollama(monkeypatch) as state:
        yield state


def _drain(env) -> int:
    factory = env["client"].app.state.session_factory
    n = 0
    while runner.run_once(factory, "test-worker"):
        n += 1
    return n


def _starter(env) -> dict:
    resp = env["client"].post("/api/v1/judge/calibration-sets/starter", headers=env["auth"])
    assert resp.status_code in (200, 201), resp.text
    return resp.json()


def _calibrate(env, **body) -> dict:
    resp = env["client"].post("/api/v1/judge/calibrations", json=body, headers=env["auth"])
    assert resp.status_code == 201, resp.text
    _drain(env)
    got = env["client"].get(f"/api/v1/judge/calibrations/{resp.json()['id']}", headers=env["auth"])
    assert got.status_code == 200
    return got.json()


def _starter_pairs() -> int:
    doc = json.loads(STARTER.read_text(encoding="utf-8"))
    return sum(len(c["metadata"]["calibration"]["labels"]) for c in doc["cases"])


def _starter_labeled(metric: str) -> int:
    """Cases of the starter set with a human label for `metric` (a case may leave a metric unlabeled)."""
    doc = json.loads(STARTER.read_text(encoding="utf-8"))
    return sum(metric in c["metadata"]["calibration"]["labels"] for c in doc["cases"])


def test_starter_set_carries_the_review_of_and_79():
    """The four labels André changed on 19/12/2026 (AND-79); the other 20 cases were kept as written."""
    doc = json.loads(STARTER.read_text(encoding="utf-8"))
    labels = {c["item_key"]: c["metadata"]["calibration"]["labels"] for c in doc["cases"]}
    assert labels["pagamento-incompleto"]["g_eval"] == 0.5
    assert "faithfulness" not in labels["evasiva"] and labels["evasiva"]["answer_relevancy"] == 0.0
    assert labels["senha-reset-prazo-errado"]["answer_relevancy"] == 1.0
    assert labels["horario-suporte"]["answer_relevancy"] == 1.0 and labels["horario-suporte"]["g_eval"] == 1.0
    assert _starter_labeled("faithfulness") == 23
    # 95 reviewed pairs (v2) + the RAG labels of v3: 24 + 4 context recall, 23 + 4 for the other two.
    # v4: 25 conversations, 2 without a fact to keep and 5 without a clear completeness label.
    assert _starter_pairs() == (95 + 28 + 27 + 27) + (25 + 23 + 25 + 20)


def test_heuristic_calibration_is_always_simulated_and_carries_provenance(env):
    starter = _starter(env)
    assert starter["created"] is True and starter["draft"] is False and starter["case_count"] == 53
    again = _starter(env)  # idempotent by name
    assert again["created"] is False and again["dataset_id"] == starter["dataset_id"]
    assert again["commit_id"] == starter["commit_id"]

    out = _calibrate(env, dataset_id=starter["dataset_id"])
    assert out["status"] == "done" and out["error"] is None
    assert out["judge_kind"] == "heuristic" and out["judge_model"] is None and out["simulated"] is True
    # Z1 of cycle 5: answer_relevancy is among the metrics, so the embedder is part of the hash.
    assert out["prompt_hash"] == cal.judge_prompt_hash(HeuristicJudge(), HashingEmbedder(), cal.CALIBRATION_METRICS)
    assert out["prompt_hash"] != cal.judge_prompt_hash(HeuristicJudge())
    assert out["set"] == {"dataset_id": starter["dataset_id"], "commit_id": starter["commit_id"],
                          "tree_hash": out["set"]["tree_hash"], "draft": False, "case_count": 53}
    assert len(out["set"]["tree_hash"]) == 64
    assert out["metrics"] == list(cal.CALIBRATION_METRICS)
    for metric in cal.CALIBRATION_METRICS:
        entry = out["summary"][metric]
        assert entry["simulated"] is True and entry["labeled"] == _starter_labeled(metric)
        assert set(entry) >= {"pairs", "spearman", "weighted_kappa", "mae", "not_evaluated_rate", "mean_ms_per_case"}
    assert out["summary"]["_meta"]["draft_cases"] == 0 and out["summary"]["_meta"]["embedder"] == "HashingEmbedder"
    assert len(out["cases"]) == _starter_pairs()
    # AND-128: the JSON says which of the run's metrics still have labels waiting for review (v3 RAG and v4 conversation ones).
    assert out["unreviewed_metrics"] == [
        "context_recall", "factual_correctness", "noise_sensitivity", "agent_goal_accuracy",
        "knowledge_retention", "role_adherence", "conversation_completeness"]
    case = out["cases"][0]
    assert {"item_key", "metric", "human", "judge", "not_evaluated", "error", "ms", "reason"} <= set(case)

    listed = env["client"].get("/api/v1/judge/calibrations", headers=env["auth"]).json()["items"]
    assert [c["id"] for c in listed] == [out["id"]] and "cases" not in listed[0]
    assert listed[0]["unreviewed_metrics"] == out["unreviewed_metrics"]
    only = _calibrate(env, dataset_id=starter["dataset_id"], metrics=["faithfulness"])
    assert only["unreviewed_metrics"] == []  # a reviewed metric alone: nothing to flag
    assert env["client"].get("/api/v1/judge/calibrations", headers=env["other"]).json()["items"] == []
    assert env["client"].get(f"/api/v1/judge/calibrations/{out['id']}", headers=env["other"]).status_code == 404


def test_ollama_calibration_is_reproducible_with_a_deterministic_fake(env, fake):
    fake.default_reply = GOOD_REPLY
    starter = _starter(env)
    first = _calibrate(env, dataset_id=starter["dataset_id"], judge={"provider": "ollama"})
    second = _calibrate(env, dataset_id=starter["dataset_id"], commit_id=starter["commit_id"],
                        judge={"provider": "ollama", "name": DEFAULT_JUDGE_MODEL})
    for out in (first, second):
        assert out["status"] == "done" and out["judge_kind"] == "llm" and out["simulated"] is False
        assert out["judge_model"] == DEFAULT_JUDGE_MODEL
        assert out["summary"]["answer_relevancy"]["simulated"] is False  # local embedder, not hashing
        assert out["summary"]["_meta"]["embedder"].startswith("OllamaEmbedder")

    def stable(out):
        summary = {m: {k: v for k, v in s.items() if k != "mean_ms_per_case"}
                   for m, s in out["summary"].items() if m != "_meta"}
        cases = [{k: v for k, v in c.items() if k != "ms"} for c in out["cases"]]
        return summary, cases, out["prompt_hash"], out["set"]

    assert stable(first) == stable(second)
    with env["client"].app.state.session_factory() as s:  # J3: one audit row per calibration run
        rows = list(s.scalars(select(AuditLog).where(AuditLog.action == "judge.calls")))
    assert sorted(r.target for r in rows) == sorted(f"judge_calibration:{o['id']}" for o in (first, second))
    assert all(r.detail["calls"] >= _starter_pairs() and r.detail["model"] == DEFAULT_JUDGE_MODEL for r in rows)
    assert first["prompt_hash"] != cal.judge_prompt_hash(HeuristicJudge())
    faith = [c for c in first["cases"] if c["metric"] == "faithfulness"]
    assert faith and all(c["judge"] == 1.0 for c in faith)  # every statement "supported" by the fake
    g_eval = [c for c in first["cases"] if c["metric"] == "g_eval"]
    assert all(c["judge"] == pytest.approx(0.75) for c in g_eval)  # score 4 -> (4-1)/4
    # A judge that says "supported" to everything disagrees with the labels: the numbers show it.
    assert first["summary"]["faithfulness"]["spearman"] is None  # the judge side is constant
    assert first["summary"]["faithfulness"]["mae"] > 0.2


def test_unparseable_judge_output_is_not_evaluated_never_imputed(env, fake):
    fake.default_reply = "garbage"
    starter = _starter(env)
    out = _calibrate(env, dataset_id=starter["dataset_id"], metrics=["faithfulness", "g_eval"],
                     judge={"provider": "ollama"})
    assert out["status"] == "done" and out["metrics"] == ["faithfulness", "g_eval"]
    for metric in ("faithfulness", "g_eval"):
        entry = out["summary"][metric]
        assert entry["pairs"] == 0 and entry["not_evaluated"] == entry["labeled"] == _starter_labeled(metric)
        assert entry["not_evaluated_rate"] == 1.0
        assert entry["spearman"] is None and entry["weighted_kappa"] is None and entry["mae"] is None
    assert all(c["judge"] is None and c["not_evaluated"] for c in out["cases"])
    assert set(out["summary"]) == {"faithfulness", "g_eval", "_meta"}


def test_judge_down_fails_the_calibration_with_a_sanitized_reason(env, fake):
    fake.fail_status = 500
    starter = _starter(env)
    out = _calibrate(env, dataset_id=starter["dataset_id"], metrics=["g_eval"], judge={"provider": "ollama"})
    assert out["status"] == "failed" and out["error"].startswith("all 24 judge calls failed")
    assert "Traceback" not in out["error"]


def test_unapproved_local_model_fails_without_calling_out(env, fake):
    starter = _starter(env)
    out = _calibrate(env, dataset_id=starter["dataset_id"], metrics=["g_eval"],
                     judge={"provider": "ollama", "name": "llama3:70b"})
    assert out["status"] == "failed" and "not allowed" in out["error"]
    assert fake.chats() == []


def test_lost_lease_stops_the_run_and_records_nothing(env, fake):
    fake.default_reply = GOOD_REPLY
    starter = _starter(env)
    resp = env["client"].post("/api/v1/judge/calibrations", json={"dataset_id": starter["dataset_id"],
                                                                  "judge": {"provider": "ollama"}},
                              headers=env["auth"])
    cal_id = resp.json()["id"]
    lost = threading.Event()
    fake.on_chat = lost.set
    token = current_job.set(JobContext(job_id="j", worker_id="w", lost=lost))
    try:
        with env["client"].app.state.session_factory() as session:
            row = session.get(JudgeCalibration, cal_id)
            with pytest.raises(JobLost):
                calibration_handlers.run_calibration(session, row)
            session.rollback()
    finally:
        current_job.reset(token)
    assert len(fake.chats()) == 1  # no further judge call after the lease was lost
    got = env["client"].get(f"/api/v1/judge/calibrations/{cal_id}", headers=env["auth"]).json()
    assert got["status"] == "queued" and got["cases"] == [] and got["summary"] is None


def test_a_set_gone_before_the_job_fails_once_without_retries(env):
    starter = _starter(env)
    resp = env["client"].post("/api/v1/judge/calibrations", json={"dataset_id": starter["dataset_id"]},
                              headers=env["auth"])
    with env["client"].app.state.session_factory() as s, s.begin():
        s.execute(sa.text("DELETE FROM dataset_commit_items"))
    assert _drain(env) == 1  # one attempt: retrying cannot bring the labels back
    got = env["client"].get(f"/api/v1/judge/calibrations/{resp.json()['id']}", headers=env["auth"]).json()
    assert got["status"] == "failed" and "no human label" in got["error"] and got["finished_at"]


def test_a_calibration_is_pinned_to_its_set_version(env):
    client, auth = env["client"], env["auth"]
    ds = client.post("/api/v1/datasets", json={"name": "golden-judge"}, headers=auth).json()
    item = {"input": {"question": "Qual é a capital da Austrália?"}, "expected_output": "Camberra.",
            "context": ["Camberra é a capital da Austrália."],
            "metadata": {"item_key": "k1", "calibration": {"output": "Camberra.", "labels": {"faithfulness": 1.0}}}}
    assert client.post(f"/api/v1/datasets/{ds['id']}/items", json=item, headers=auth).status_code == 201
    no_commit = client.post("/api/v1/judge/calibrations", json={"dataset_id": ds["id"]}, headers=auth)
    assert no_commit.status_code == 422 and "no commit" in no_commit.text
    v1 = client.post(f"/api/v1/datasets/{ds['id']}/commits",
                     json={"message": "v1", "snapshot_from_working_tree": True}, headers=auth).json()
    item2 = {**item, "metadata": {"item_key": "k2", "calibration": {"output": "Sydney.", "labels": {"faithfulness": 0.0}}}}
    assert client.post(f"/api/v1/datasets/{ds['id']}/items", json=item2, headers=auth).status_code == 201
    v2 = client.post(f"/api/v1/datasets/{ds['id']}/commits",
                     json={"message": "v2", "snapshot_from_working_tree": True}, headers=auth).json()

    head = _calibrate(env, dataset_id=ds["id"])  # default: head of the default branch
    pinned = _calibrate(env, dataset_id=ds["id"], commit_id=v1["id"])
    assert head["set"]["commit_id"] == v2["id"] and head["set"]["case_count"] == 2
    assert pinned["set"]["commit_id"] == v1["id"] and pinned["set"]["case_count"] == 1
    assert pinned["set"]["tree_hash"] != head["set"]["tree_hash"] and pinned["set"]["draft"] is False
    assert [c["item_key"] for c in pinned["cases"]] == ["k1"]
    assert pinned["metrics"] == ["faithfulness"]  # default: the metrics the version has labels for


def test_validation(env):
    client, auth = env["client"], env["auth"]
    starter = _starter(env)

    def post(body, headers=auth):
        return client.post("/api/v1/judge/calibrations", json=body, headers=headers)

    assert client.post("/api/v1/judge/calibrations", json={}).status_code == 401
    assert post({}).status_code == 422
    assert post({"dataset_id": "nope"}).status_code == 404
    assert post({"dataset_id": starter["dataset_id"]}, headers=env["other"]).status_code == 404
    assert post({"dataset_id": starter["dataset_id"], "commit_id": "nope"}).status_code == 404
    assert post({"dataset_id": starter["dataset_id"], "metrics": ["contains"]}).status_code == 422
    assert post({"dataset_id": starter["dataset_id"], "judge": {"provider": "openai", "name": "gpt"}}).status_code == 422
    assert post({"dataset_id": starter["dataset_id"], "judge": {"provider": "ollama", "base_url": "http://x"}}
                ).status_code == 422
    other_ds = client.post("/api/v1/datasets", json={"name": "other"}, headers=auth).json()
    plain = {"input": {"question": "q"}, "metadata": {"item_key": "p1"}}
    assert client.post(f"/api/v1/datasets/{other_ds['id']}/items", json=plain, headers=auth).status_code == 201
    other_commit = client.post(f"/api/v1/datasets/{other_ds['id']}/commits",
                               json={"message": "v1", "snapshot_from_working_tree": True}, headers=auth).json()
    unlabeled = post({"dataset_id": other_ds["id"]})
    assert unlabeled.status_code == 422 and "no labeled case" in unlabeled.text
    # A commit of another dataset is not a version of this one.
    assert post({"dataset_id": starter["dataset_id"], "commit_id": other_commit["id"]}).status_code == 404
    only_faith = client.post("/api/v1/datasets", json={"name": "only-faith"}, headers=auth).json()
    labeled = {"input": {"question": "q"}, "context": ["c"],
               "metadata": {"item_key": "f1", "calibration": {"output": "o", "labels": {"faithfulness": 1}}}}
    assert client.post(f"/api/v1/datasets/{only_faith['id']}/items", json=labeled, headers=auth).status_code == 201
    client.post(f"/api/v1/datasets/{only_faith['id']}/commits",
                json={"message": "v1", "snapshot_from_working_tree": True}, headers=auth)
    missing = post({"dataset_id": only_faith["id"], "metrics": ["g_eval"]})
    assert missing.status_code == 422 and "g_eval" in missing.text


def test_open_calibrations_are_capped_per_project(env):
    starter = _starter(env)
    body = {"dataset_id": starter["dataset_id"], "metrics": ["faithfulness"]}
    for _ in range(2):
        assert env["client"].post("/api/v1/judge/calibrations", json=body, headers=env["auth"]).status_code == 201
    third = env["client"].post("/api/v1/judge/calibrations", json=body, headers=env["auth"])
    assert third.status_code == 429 and third.json()["detail"]["code"] == "calibration_quota_exceeded"
    assert third.headers["Retry-After"]
    _drain(env)
    assert env["client"].post("/api/v1/judge/calibrations", json=body, headers=env["auth"]).status_code == 201


# --------------------------------------------------------------------------- migration


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _apply(engine: sa.Engine, fn) -> None:
    with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        fn()


def _diff(engine: sa.Engine) -> list:
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)
    return [d for d in diff if "judge_calibrations" in str(d)]


def test_fragment_and_revision_0013_match_the_model_and_roundtrip(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path}/m.db")
    fragment = _load(FRAGMENT, "j1_judge_calibration")
    rev = _load(REV_0013, "rev_0013_ciclo5")
    assert rev.down_revision == "0012" and rev.revision == "0013"
    try:
        Base.metadata.create_all(engine)
        assert _diff(engine) == []
        _apply(engine, rev.downgrade)  # the schema before cycle 5
        assert "judge_calibrations" not in sa.inspect(engine).get_table_names()
        _apply(engine, rev.upgrade)
        assert _diff(engine) == []
        with engine.begin() as conn:
            conn.execute(sa.text(
                "INSERT INTO judge_calibrations (id, project_id, name, dataset_id, commit_id, set_tree_hash, "
                "set_draft, case_count, metric_types, status, created_at) VALUES ('c1', 'p', 'n', 'd', 'v', :h, 0, "
                "1, '[]', 'done', CURRENT_TIMESTAMP)"), {"h": "0" * 64})
        with engine.connect() as conn:
            assert rev.discarded_by_downgrade(conn) == {"judge_calibrations": 1}
            assert fragment.discarded(conn) == {"judge_calibrations": 1}
        _apply(engine, rev.downgrade)
        assert "judge_calibrations" not in sa.inspect(engine).get_table_names()
    finally:
        engine.dispose()
