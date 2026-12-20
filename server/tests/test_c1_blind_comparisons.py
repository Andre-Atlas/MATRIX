"""C1 (ciclo 10, AND-121): blind pairwise comparison API.

Covers: validation, seeded random order and sides, nothing in any response before completion that tells which
output is which, one vote per evaluator and item, completion and the revealed result (winners worked out from
the hidden mapping), admin `?reveal=1`, isolation between projects and roles, the end-to-end path with two real
(fake-provider) experiments, and that deleting the project sweeps the three tables.
"""

from __future__ import annotations

import json

import pytest
from rbac_helpers import member_headers
from sqlalchemy import func, select
from test_datasets_api import ADMIN, db_url, make_client  # noqa: F401  (db_url is a fixture)

from matrix_server import projects as project_ops
from matrix_server.auth import Role, create_api_key
from matrix_server.storage.models import (
    BlindComparison,
    BlindComparisonPair,
    BlindComparisonVote,
    Experiment,
    ExperimentResult,
)
from matrix_server.workers import runner

runner.load_handler_modules()

N_ITEMS = 12


@pytest.fixture
def env(db_url):  # noqa: F811
    client = make_client(db_url)
    factory = client.app.state.session_factory
    resp = client.post("/api/v1/admin/projects", json={"name": "one"}, headers=ADMIN).json()
    auth = {"Authorization": f"Bearer {resp['api_key']}"}
    project_id = resp["project"]["id"]
    other = client.post("/api/v1/admin/projects", json={"name": "two"}, headers=ADMIN).json()
    ds = client.post("/api/v1/datasets", json={"name": "golden"}, headers=auth).json()
    item_ids = []
    for i in range(N_ITEMS):
        r = client.post(
            f"/api/v1/datasets/{ds['id']}/items",
            json={"input": {"question": f"q{i}"}, "expected_output": f"ref {i}", "context": [f"ctx {i}"]},
            headers=auth,
        )
        assert r.status_code == 201, r.text
        item_ids.append(r.json()["id"])
    yield {
        "client": client,
        "factory": factory,
        "auth": auth,
        "project_id": project_id,
        "other": {"Authorization": f"Bearer {other['api_key']}"},
        "other_project_id": other["project"]["id"],
        "dataset_id": ds["id"],
        "item_ids": item_ids,
    }
    client.app.state.db_engine.dispose()


def _experiment(env, label: str, outputs: dict[str, str | None], *, status="done", errors=(), variants=None,
                project_id=None, dataset_id=None) -> str:
    """A finished experiment written straight to the database: one variant `label` with these outputs."""
    project_id = project_id or env["project_id"]
    with env["factory"]() as s, s.begin():
        exp = Experiment(
            project_id=project_id, name=f"exp {label}", dataset_id=dataset_id or env["dataset_id"],
            variants=variants or [{"label": label, "prompt": {}, "model": {}}], metrics=[], status=status,
        )
        s.add(exp)
        s.flush()
        for item_id, output in outputs.items():
            s.add(ExperimentResult(
                experiment_id=exp.id, project_id=project_id, item_id=item_id, variant=label, output=output,
                latency_ms=123.0 if label == "A" else 456.0, cost_usd=0.5, input_tokens=3, output_tokens=7,
                error="boom" if item_id in errors else None, scores={},
            ))
        return exp.id


def _two(env, **kw):
    a = _experiment(env, "A", {i: f"answer-from-A {i}" for i in env["item_ids"]}, **kw)
    b = _experiment(env, "B", {i: f"answer-from-B {i}" for i in env["item_ids"]})
    return a, b


def _create(env, a, b, headers=None, **body):
    return env["client"].post(
        "/api/v1/blind-comparisons", json={"experiment_a": a, "experiment_b": b, **body},
        headers=headers or env["auth"],
    )


def _pairs(env, comparison_id):
    with env["factory"]() as s:
        return [
            (p.item_id, p.position, p.x_side)
            for p in s.scalars(select(BlindComparisonPair).where(BlindComparisonPair.comparison_id == comparison_id)
                               .order_by(BlindComparisonPair.position))
        ]


def _vote_all(env, cid, headers, pick):
    """Vote on every pair `next` hands out; `pick(x_text, y_text) -> choice`."""
    n = 0
    while True:
        r = env["client"].get(f"/api/v1/blind-comparisons/{cid}/next", headers=headers)
        if r.status_code == 204:
            return n
        assert r.status_code == 200, r.text
        pair = r.json()
        v = env["client"].post(f"/api/v1/blind-comparisons/{cid}/votes",
                               json={"item_id": pair["item_id"], "choice": pick(pair["x"], pair["y"])},
                               headers=headers)
        assert v.status_code == 201, v.text
        n += 1


def test_validation(env):
    a, b = _two(env)
    c = env["client"]
    assert c.post("/api/v1/blind-comparisons", json={"experiment_a": a, "experiment_b": b}).status_code == 401
    assert _create(env, "nope", b).status_code == 404
    assert _create(env, a, a).status_code == 422  # same variant twice
    queued = _experiment(env, "Q", {}, status="running")
    assert "not finished" in _create(env, a, queued).text
    ds2 = c.post("/api/v1/datasets", json={"name": "other"}, headers=env["auth"]).json()
    elsewhere = _experiment(env, "E", {}, dataset_id=ds2["id"])
    assert "same dataset" in _create(env, a, elsewhere).text
    multi = _experiment(env, "M1", {i: "m" for i in env["item_ids"]},
                        variants=[{"label": "M1"}, {"label": "M2"}])
    assert "name one in variant_b" in _create(env, a, multi).text
    assert "not a variant" in _create(env, a, multi, variant_b="zzz").text
    assert _create(env, a, multi, variant_b="M1").status_code == 201
    assert _create(env, a, b, extra=1).status_code == 422
    assert _create(env, a, b, sample=0).status_code == 422
    assert _create(env, a, b, votes_per_item=6).status_code == 422
    empty = _experiment(env, "Z", {i: "  " for i in env["item_ids"]})
    assert "no item has an output" in _create(env, a, empty).text


def test_same_experiment_two_variants(env):
    outputs = {i: f"o {i}" for i in env["item_ids"]}
    exp = _experiment(env, "V1", outputs, variants=[{"label": "V1"}, {"label": "V2"}])
    with env["factory"]() as s, s.begin():
        for i in env["item_ids"]:
            s.add(ExperimentResult(experiment_id=exp, project_id=env["project_id"], item_id=i, variant="V2",
                                   output=f"p {i}", scores={}))
    r = _create(env, exp, exp, variant_a="V1", variant_b="V2")
    assert r.status_code == 201, r.text
    assert r.json()["pair_count"] == N_ITEMS


def test_seeded_order_and_sides_are_reproducible_and_random(env):
    a, b = _two(env)
    first = _create(env, a, b, seed=42).json()["id"]
    second = _create(env, a, b, seed=42).json()["id"]
    third = _create(env, a, b, seed=7).json()["id"]
    p1, p2, p3 = _pairs(env, first), _pairs(env, second), _pairs(env, third)
    assert p1 == p2  # same seed, same order and same sides
    assert [x[0] for x in p1] != [x[0] for x in p3] or [x[2] for x in p1] != [x[2] for x in p3]
    assert [x[0] for x in p1] != sorted(env["item_ids"])  # shuffled, not the item order
    sides = [x[2] for x in p1]
    assert set(sides) == {"a", "b"}  # both sides are shown as X
    assert sorted(x[1] for x in p1) == list(range(N_ITEMS))
    # Without a seed, two comparisons differ (12 items: the chance of equal order and sides is negligible).
    u1, u2 = _create(env, a, b).json()["id"], _create(env, a, b).json()["id"]
    assert _pairs(env, u1) != _pairs(env, u2)


def test_sample_and_skipped(env):
    ids = env["item_ids"]
    a = _experiment(env, "A", {i: f"a {i}" for i in ids}, errors=(ids[0],))
    b = _experiment(env, "B", {i: f"b {i}" for i in ids[:-1]})  # last item missing on B
    r = _create(env, a, b, seed=1).json()
    assert r["pair_count"] == N_ITEMS - 2 and r["skipped"] == 2  # errored on A, missing on B
    s = _create(env, a, b, seed=1, sample=4).json()
    assert s["pair_count"] == 4
    assert {p[0] for p in _pairs(env, s["id"])} <= set(ids[1:-1])


def _assert_blind(payload, comparison_id, env):
    """No field, anywhere in the payload, says which experiment/variant an output came from."""
    text = json.dumps(payload)
    for leak in ("x_side", "x_is", "output_a", "output_b", "wins_a", "wins_b", "by_item", "latency", "cost",
                 "tokens", "seed"):
        assert leak not in text, leak
    assert payload.get("results") is None


def test_nothing_reveals_the_side_before_completion(env):
    a, b = _two(env)
    created = _create(env, a, b, seed=3)
    assert created.status_code == 201
    cid = created.json()["id"]
    _assert_blind(created.json(), cid, env)
    c, auth = env["client"], env["auth"]
    pair = c.get(f"/api/v1/blind-comparisons/{cid}/next", headers=auth).json()
    _assert_blind(pair, cid, env)
    assert set(pair) == {"comparison_id", "item_id", "position", "input", "context", "expected_output", "x", "y",
                         "progress"}
    # X and Y really are the two outputs of the item, in the hidden order.
    mapping = {p[0]: p[2] for p in _pairs(env, cid)}
    expected_x = f"answer-from-{mapping[pair['item_id']].upper()} {pair['item_id']}"
    assert pair["x"] == expected_x and pair["y"] != expected_x
    assert pair["input"] == {"question": pair["input"]["question"]} and pair["context"]
    v = c.post(f"/api/v1/blind-comparisons/{cid}/votes", json={"item_id": pair["item_id"], "choice": "x"},
               headers=auth)
    _assert_blind(v.json(), cid, env)
    detail = c.get(f"/api/v1/blind-comparisons/{cid}", headers=auth).json()
    _assert_blind(detail, cid, env)
    assert detail["revealed"] is False and detail["results"] is None
    assert detail["progress"] == {"items": N_ITEMS, "items_complete": 1, "votes": 1, "my_votes": 1}
    listing = c.get("/api/v1/blind-comparisons", headers=auth).json()
    _assert_blind(listing, cid, env)
    # A member (not admin) asking for reveal is refused; an API key too.
    member = member_headers(env["factory"], env["project_id"], Role.MEMBER)
    assert c.get(f"/api/v1/blind-comparisons/{cid}?reveal=1", headers=member).status_code == 403
    assert c.get(f"/api/v1/blind-comparisons/{cid}?reveal=1", headers=auth).status_code == 403


def test_one_vote_per_evaluator_and_item(env):
    a, b = _two(env)
    cid = _create(env, a, b, votes_per_item=2).json()["id"]
    c, auth = env["client"], env["auth"]
    pair = c.get(f"/api/v1/blind-comparisons/{cid}/next", headers=auth).json()
    url = f"/api/v1/blind-comparisons/{cid}/votes"
    assert c.post(url, json={"item_id": pair["item_id"], "choice": "tie"}, headers=auth).status_code == 201
    assert c.post(url, json={"item_id": pair["item_id"], "choice": "x"}, headers=auth).status_code == 409
    assert c.post(url, json={"item_id": "nope", "choice": "x"}, headers=auth).status_code == 404
    assert c.post(url, json={"item_id": pair["item_id"], "choice": "a"}, headers=auth).status_code == 422
    assert c.post(url, json={"item_id": pair["item_id"], "choice": "x", "comment": "c" * 2001},
                  headers=auth).status_code == 422
    # Another evaluator can still vote on it; next skips it for the first one.
    member = member_headers(env["factory"], env["project_id"], Role.MEMBER)
    assert c.post(url, json={"item_id": pair["item_id"], "choice": "y"}, headers=member).status_code == 201
    nxt = c.get(f"/api/v1/blind-comparisons/{cid}/next", headers=auth).json()
    assert nxt["item_id"] != pair["item_id"]
    # The item has its 2 votes: a third evaluator posting straight to it is refused and nothing is stored.
    third = member_headers(env["factory"], env["project_id"], Role.MEMBER)
    full = c.post(url, json={"item_id": pair["item_id"], "choice": "x"}, headers=third)
    assert full.status_code == 409 and "all its votes" in full.text
    with env["factory"]() as s:
        assert s.scalar(select(func.count()).select_from(BlindComparisonVote)
                        .where(BlindComparisonVote.item_id == pair["item_id"])) == 2


def test_a_missed_completion_is_repaired_on_read(env):
    a, b = _two(env)
    cid = _create(env, a, b, sample=2).json()["id"]
    # Votes written without the vote route (as if the request that filled the last pair stopped before completing).
    with env["factory"]() as s, s.begin():
        for item_id, _, _ in _pairs(env, cid):
            s.add(BlindComparisonVote(comparison_id=cid, project_id=env["project_id"], item_id=item_id,
                                      evaluator="user:ghost", choice="x"))
    assert env["client"].get(f"/api/v1/blind-comparisons/{cid}/next", headers=env["auth"]).status_code == 204
    detail = env["client"].get(f"/api/v1/blind-comparisons/{cid}", headers=env["auth"]).json()
    assert detail["status"] == "done" and detail["results"]["votes"] == 2


def test_completion_reveals_the_right_winners(env):
    a, b = _two(env)
    c, auth = env["client"], env["auth"]
    cid = _create(env, a, b, seed=11).json()["id"]
    ids = env["item_ids"]
    favour_a = set(ids[:9])  # 9 items for A, 2 for B, 1 tie
    tie = {ids[9]}

    def pick_for(item):
        def pick(x, y):
            if item in tie:
                return "tie"
            want = "A" if item in favour_a else "B"
            return "x" if x.startswith(f"answer-from-{want}") else "y"
        return pick

    while True:
        r = c.get(f"/api/v1/blind-comparisons/{cid}/next", headers=auth)
        if r.status_code == 204:
            break
        pair = r.json()
        choice = pick_for(pair["item_id"])(pair["x"], pair["y"])
        last = c.post(f"/api/v1/blind-comparisons/{cid}/votes",
                      json={"item_id": pair["item_id"], "choice": choice, "comment": "better tone"}, headers=auth)
        assert last.status_code == 201
    assert last.json()["status"] == "done"
    detail = c.get(f"/api/v1/blind-comparisons/{cid}", headers=auth).json()
    assert detail["status"] == "done" and detail["completed_at"] and detail["revealed"] is True
    res = detail["results"]
    assert (res["wins_a"], res["wins_b"], res["ties"]) == (9, 2, 1)
    assert res["win_rate_a"] == pytest.approx(9 / 11)
    assert res["p_value"] == pytest.approx(2 * (1 + 11 + 55) / 2**11)
    assert 0 < res["ci95"]["low"] < 9 / 11 < res["ci95"]["high"] <= 1
    by_item = {row["item_id"]: row for row in res["by_item"]}
    mapping = {p[0]: p[2] for p in _pairs(env, cid)}
    for item in ids:
        assert by_item[item]["x_is"] == mapping[item]
        expected = "tie" if item in tie else ("a" if item in favour_a else "b")
        assert by_item[item]["winner"] == expected
        assert by_item[item]["comments"][0]["comment"] == "better tone"
    # A viewer sees the result once done; no more votes; next is empty.
    viewer = member_headers(env["factory"], env["project_id"], Role.VIEWER)
    assert c.get(f"/api/v1/blind-comparisons/{cid}", headers=viewer).json()["results"]["wins_a"] == 9
    assert c.post(f"/api/v1/blind-comparisons/{cid}/votes", json={"item_id": ids[0], "choice": "x"},
                  headers=auth).status_code == 409
    assert c.get(f"/api/v1/blind-comparisons/{cid}/next", headers=auth).status_code == 204


def test_votes_per_item_needs_several_evaluators_and_admin_reveal(env):
    a, b = _two(env)
    c = env["client"]
    cid = _create(env, a, b, votes_per_item=2, sample=3).json()["id"]
    one = member_headers(env["factory"], env["project_id"], Role.MEMBER)
    two = member_headers(env["factory"], env["project_id"], Role.MEMBER)
    assert _vote_all(env, cid, one, lambda x, y: "x") == 3
    detail = c.get(f"/api/v1/blind-comparisons/{cid}", headers=one).json()
    assert detail["status"] == "open" and detail["results"] is None
    admin = member_headers(env["factory"], env["project_id"], Role.ADMIN)
    early = c.get(f"/api/v1/blind-comparisons/{cid}?reveal=1", headers=admin).json()
    assert early["revealed"] is True and early["status"] == "open"
    assert early["results"]["wins_a"] + early["results"]["wins_b"] == 3
    assert _vote_all(env, cid, two, lambda x, y: "tie") == 3
    done = c.get(f"/api/v1/blind-comparisons/{cid}", headers=one).json()
    assert done["status"] == "done" and done["results"]["ties"] == 3


def test_project_isolation_and_roles(env):
    a, b = _two(env)
    c = env["client"]
    cid = _create(env, a, b).json()["id"]
    other = env["other"]
    assert c.get(f"/api/v1/blind-comparisons/{cid}", headers=other).status_code == 404
    assert c.get(f"/api/v1/blind-comparisons/{cid}/next", headers=other).status_code == 404
    assert c.post(f"/api/v1/blind-comparisons/{cid}/votes", json={"item_id": env["item_ids"][0], "choice": "x"},
                  headers=other).status_code == 404
    assert c.get("/api/v1/blind-comparisons", headers=other).json() == {"items": []}
    assert _create(env, a, b, headers=other).status_code == 404  # experiments of another project
    viewer = member_headers(env["factory"], env["project_id"], Role.VIEWER)
    assert c.get(f"/api/v1/blind-comparisons/{cid}", headers=viewer).status_code == 200
    assert _create(env, a, b, headers=viewer).status_code == 403
    assert c.get(f"/api/v1/blind-comparisons/{cid}/next", headers=viewer).status_code == 403
    assert c.post(f"/api/v1/blind-comparisons/{cid}/votes", json={"item_id": env["item_ids"][0], "choice": "x"},
                  headers=viewer).status_code == 403
    with env["factory"]() as s, s.begin():
        read_key = create_api_key(s, env["project_id"], scopes=["read"])
    key = {"Authorization": f"Bearer {read_key}"}
    assert c.get(f"/api/v1/blind-comparisons/{cid}", headers=key).status_code == 200
    assert c.post(f"/api/v1/blind-comparisons/{cid}/votes", json={"item_id": env["item_ids"][0], "choice": "x"},
                  headers=key).status_code == 403


def test_end_to_end_with_real_experiments(env, monkeypatch):
    monkeypatch.delenv("MATRIX_JUDGE_PROVIDER", raising=False)
    c, auth = env["client"], env["auth"]
    variants = [
        {"label": label, "prompt": {"template": "Answer: {{question}}", "type": "text"},
         "model": {"provider": "fake", "name": model, "params": {}}}
        for label, model in (("small", "model-a"), ("big", "model-b"))
    ]
    exp = c.post("/api/v1/experiments", json={"name": "e", "dataset_id": env["dataset_id"], "variants": variants,
                                             "metrics": [{"type": "contains"}]}, headers=auth)
    assert exp.status_code == 201, exp.text
    while runner.run_once(env["factory"], "test-worker"):
        pass
    eid = exp.json()["id"]
    r = _create(env, eid, eid, variant_a="small", variant_b="big", sample=5)
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    assert _vote_all(env, cid, auth, lambda x, y: "x") == 5
    res = c.get(f"/api/v1/blind-comparisons/{cid}", headers=auth).json()["results"]
    assert res["wins_a"] + res["wins_b"] == 5
    assert res["wins_a"] == sum(1 for row in res["by_item"] if row["x_is"] == "a")


def test_project_delete_sweeps_the_tables(env):
    a, b = _two(env)
    cid = _create(env, a, b, sample=2).json()["id"]
    _vote_all(env, cid, env["auth"], lambda x, y: "y")
    with env["factory"]() as s, s.begin():
        project_ops.delete_project(s, env["project_id"])
    with env["factory"]() as s:
        for model in (BlindComparison, BlindComparisonPair, BlindComparisonVote):
            assert s.scalar(select(func.count()).select_from(model)) == 0
