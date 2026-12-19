"""Judge calibrations (J4) against canned server answers."""

from __future__ import annotations

import json

import httpx
import pytest

import matrix_sdk as mx
from matrix_sdk.calibration import Calibration, CalibrationCase, MetricAgreement, StarterSet

DONE = {
    "id": "cal_1",
    "name": "starter @ abcd1234",
    "status": "done",
    "error": None,
    "set": {"dataset_id": "ds_1", "commit_id": "c_1", "tree_hash": "th", "draft": True, "case_count": 24},
    "metrics": ["faithfulness", "g_eval"],
    "judge_requested": {"provider": "ollama", "name": "qwen2.5:1.5b"},
    "judge_kind": "llm",
    "judge_model": "qwen2.5:1.5b",
    "prompt_hash": "ph",
    # The LLM judged with the lexical embedder: faithfulness (needs the embedder) is simulated, G-Eval not.
    "simulated": True,
    "summary": {
        "faithfulness": {"labeled": 12, "pairs": 11, "not_evaluated": 1, "not_evaluated_rate": 0.083333,
                         "errors": 0, "not_applicable": 0, "spearman": 0.71, "weighted_kappa": 0.64,
                         "mae": 0.18, "mean_ms_per_case": 820.5, "simulated": True},
        "g_eval": {"labeled": 12, "pairs": 12, "spearman": None, "weighted_kappa": None, "mae": 0.3,
                   "simulated": False},
        "_meta": {"judge_calls": 24},
    },
    "created_by": "u1",
    "created_at": "2026-12-19T06:00:00Z",
    "started_at": "2026-12-19T06:00:01Z",
    "finished_at": "2026-12-19T06:01:00Z",
    "cases": [
        {"item_key": "k1", "metric": "faithfulness", "human": 1.0, "judge": 0.25, "not_evaluated": False,
         "error": False, "ms": 700.0, "reason": "two claims unsupported", "abs_error": 0.75,
         "human_band": 5, "judge_band": 2},
        {"item_key": "k2", "metric": "faithfulness", "human": 0.5, "judge": None, "not_evaluated": True,
         "error": False, "ms": 30.0, "reason": ""},
        {"item_key": "k3", "metric": "g_eval", "human": 0.2, "judge": 0.3, "not_evaluated": False,
         "error": False, "ms": 500.0, "reason": "", "abs_error": 0.1, "human_band": 1, "judge_band": 2},
    ],
}


def _client(routes: dict[tuple[str, str], object], status: int | None = None):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        body = routes[(request.method, request.url.path)]
        code = status or (201 if request.method == "POST" else 200)
        return httpx.Response(code, json=body)

    c = mx.MatrixClient("mx_k", "http://m.test", transport=httpx.MockTransport(handler))
    return c, seen


def test_get_reads_agreement_provenance_and_cases():
    c, seen = _client({("GET", "/api/v1/judge/calibrations/cal_1"): DONE})
    cal = c.calibrations.get("cal_1")
    assert isinstance(cal, Calibration) and cal.done and cal.finished
    assert (cal.judge_kind, cal.judge_model, cal.simulated, cal.prompt_hash) == ("llm", "qwen2.5:1.5b", True, "ph")
    assert cal.set.draft and cal.set.case_count == 24 and cal.set.commit_id == "c_1"
    faith = cal.agreement["faithfulness"]
    assert isinstance(faith, MetricAgreement)
    assert (faith.pairs, faith.not_evaluated, faith.spearman, faith.weighted_kappa) == (11, 1, 0.71, 0.64)
    assert cal.agreement["g_eval"].spearman is None  # too few distinct values: no number, not 0
    # Each metric carries its own provenance (Z1 do ciclo 5).
    assert (faith.simulated, cal.agreement["g_eval"].simulated) == (True, False)
    assert "_meta" not in cal.agreement and cal.meta == {"judge_calls": 24}
    assert len(cal.cases) == 3 and cal.cases[1].judge is None and cal.cases[1].not_evaluated
    assert cal.raw["prompt_hash"] == "ph"
    assert seen[0].url.path == "/api/v1/judge/calibrations/cal_1"
    c._http.close()


def test_divergent_sorts_scored_cases_by_gap_and_skips_unscored():
    cal = Calibration.from_api(DONE)
    assert [x.item_key for x in cal.divergent()] == ["k1", "k3"]
    assert [x.item_key for x in cal.divergent("faithfulness")] == ["k1"]
    assert [x.item_key for x in cal.divergent(min_abs_error=0.5)] == ["k1"]
    # A server that leaves abs_error out still sorts by the gap
    bare = CalibrationCase.from_api({"item_key": "x", "metric": "g_eval", "human": 0.0, "judge": 0.6})
    assert Calibration(id="c", status="done", cases=[bare]).divergent() == [bare]


def test_create_sends_only_the_allowed_judge_fields():
    c, seen = _client({("POST", "/api/v1/judge/calibrations"): {"id": "cal_2", "status": "queued"}})
    cal = c.calibrations.create("ds_1", commit_id="c_1", metrics=["faithfulness"],
                                judge_provider="ollama", judge_model="qwen2.5:7b", name="try 7b")
    assert (cal.id, cal.status, cal.finished) == ("cal_2", "queued", False)
    assert cal.agreement == {} and cal.cases == [] and cal.simulated is None
    # The bare {id, status} answer says nothing about the set: nothing is made up (Z1 do ciclo 5).
    assert (cal.set.dataset_id, cal.set.case_count, cal.set.draft) == (None, None, None)
    assert json.loads(seen[0].content) == {
        "dataset_id": "ds_1", "commit_id": "c_1", "metrics": ["faithfulness"], "name": "try 7b",
        "judge": {"provider": "ollama", "name": "qwen2.5:7b"},
    }
    c._http.close()


def test_metric_simulated_absent_stays_none():
    cal = Calibration.from_api({"id": "c", "status": "done", "summary": {"g_eval": {"labeled": 2}}})
    assert cal.agreement["g_eval"].simulated is None


def test_set_fields_the_server_left_out_stay_none():
    cal = Calibration.from_api({"id": "c", "status": "done", "set": {"dataset_id": "ds_1", "commit_id": "c_1"}})
    assert cal.set.draft is None and cal.set.case_count is None and cal.set.dataset_id == "ds_1"
    assert Calibration(id="c", status="queued").set.draft is None


def test_case_without_human_label_is_none_and_skipped_by_divergent():
    case = CalibrationCase.from_api({"item_key": "x", "metric": "g_eval", "judge": 0.4})
    assert case.human is None
    assert Calibration(id="c", status="done", cases=[case]).divergent() == []


def test_divergent_leaves_out_exact_agreement_and_uses_a_strict_threshold():
    agree = CalibrationCase.from_api({"item_key": "a", "metric": "g_eval", "human": 0.5, "judge": 0.5})
    off = CalibrationCase.from_api({"item_key": "o", "metric": "g_eval", "human": 0.2, "judge": 0.7, "abs_error": 0.5})
    cal = Calibration(id="c", status="done", cases=[agree, off])
    assert cal.divergent() == [off]
    assert cal.divergent(min_abs_error=0.5) == []  # strictly greater than the threshold
    assert cal.divergent(min_abs_error=0.49) == [off]


def test_create_with_the_configured_judge_sends_no_judge():
    c, seen = _client({("POST", "/api/v1/judge/calibrations"): {"id": "cal_3", "status": "queued"}})
    c.calibrations.create("ds_1")
    assert json.loads(seen[0].content) == {"dataset_id": "ds_1"}
    c._http.close()


def test_create_refuses_bad_input_before_calling_the_server():
    c, seen = _client({})
    with pytest.raises(ValueError, match="not a judge metric"):
        c.calibrations.create("ds_1", metrics=["latency"])
    with pytest.raises(ValueError, match="judge_provider"):
        c.calibrations.create("ds_1", judge_model="qwen2.5:7b")
    assert seen == []
    c._http.close()


def test_quota_exceeded_surfaces_as_http_error():
    body = {"detail": {"code": "calibration_quota_exceeded", "message": "2 calibrations", "limit": 2}}
    c, _ = _client({("POST", "/api/v1/judge/calibrations"): body}, status=429)
    with pytest.raises(httpx.HTTPStatusError) as err:
        c.calibrations.create("ds_1")
    assert err.value.response.status_code == 429
    assert err.value.response.json()["detail"]["code"] == "calibration_quota_exceeded"
    c._http.close()


def test_list_passes_filters_and_reads_failed_runs():
    failed = {"id": "cal_f", "status": "failed", "error": "judge model not allowed",
              "set": {"dataset_id": "ds_1", "draft": False, "case_count": 3}, "summary": None}
    c, seen = _client({("GET", "/api/v1/judge/calibrations"): {"items": [DONE, failed]}})
    done, bad = c.calibrations.list(dataset_id="ds_1", limit=10)
    assert done.done and not bad.done and bad.finished
    assert (bad.error, bad.agreement, bad.set.draft) == ("judge model not allowed", {}, False)
    assert dict(seen[0].url.params) == {"dataset_id": "ds_1", "limit": "10"}
    c._http.close()


def test_starter_set_is_a_draft():
    c, seen = _client({("POST", "/api/v1/judge/calibration-sets/starter"): {
        "dataset_id": "ds_s", "commit_id": "c_s", "case_count": 24, "draft": True, "created": True}})
    starter = c.calibrations.create_starter_set()
    assert starter == StarterSet(dataset_id="ds_s", commit_id="c_s", case_count=24, draft=True, created=True)
    assert seen[0].method == "POST"
    c._http.close()


def test_starter_set_missing_fields_stay_none_not_the_text_none():
    starter = StarterSet.from_api({"dataset_id": "ds_s"})
    assert starter.commit_id is None and starter.commit_id != "None"
    assert (starter.case_count, starter.draft, starter.created) == (None, None, None)


def test_calibrations_client_is_shared():
    c, _ = _client({})
    assert c.calibrations is c.calibrations
    assert isinstance(c.calibrations, mx.CalibrationsClient)
    c._http.close()


def test_judge_text_and_starter_mark_are_kept():
    # Z1 do ciclo 5: the judge's justification moved out of `reason` into `judge_text`; the starter set has a mark.
    from matrix_sdk.calibration import CalibrationCase, StarterSet

    case = CalibrationCase.from_api({"item_key": "k", "metric": "g_eval", "human": 1.0, "judge": 0.8,
                                     "reason": "score 4/5", "judge_text": "fluent and grounded"})
    assert (case.reason, case.judge_text) == ("score 4/5", "fluent and grounded")
    assert CalibrationCase.from_api({"item_key": "k", "metric": "g_eval"}).judge_text is None
    s = StarterSet.from_api({"dataset_id": "d", "commit_id": "c", "draft": False, "created": False, "starter": False})
    assert s.starter is False
    assert StarterSet.from_api({"dataset_id": "d"}).starter is None
