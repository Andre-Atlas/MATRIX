"""RAG metrics of the G9 contract (N1, cycle 10): context recall, context entities recall, noise sensitivity
and factual correctness, with a scripted fake judge (exact math), the "not evaluated" cases (no reference, no
contexts, nothing extracted) and how the experiment runner stores them (details, provenance, direction)."""

from __future__ import annotations

import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from matrix_server.evals import calibration as cal
from matrix_server.evals import metrics_rag
from matrix_server.evals import runner as eval_runner
from matrix_server.evals.judge import HeuristicJudge
from matrix_server.evals.metrics import METRIC_TYPES, EvalCase, EvalDeps, build_metric, evaluate_case
from matrix_server.evals.metrics_rag import MAX_CONTEXTS, extract_entities, f_beta

RAG_TYPES = ("context_recall", "context_entities_recall", "noise_sensitivity", "factual_correctness")


class ScriptJudge:
    """Fake judge: statements by the text they are extracted from, verdicts by (statement, contexts)."""

    model = "fake-judge"

    def __init__(self, statements=None, verdicts=None, relevance=None):
        self.statements = statements or {}
        self.verdicts = verdicts or {}
        self.relevance = relevance or {}
        self.calls: list[tuple] = []

    def extract_statements(self, question, answer):
        self.calls.append(("extract", answer))
        return list(self.statements.get(answer, []))

    def verify(self, statement, contexts):
        self.calls.append(("verify", statement, tuple(contexts)))
        return bool(self.verdicts.get((statement, tuple(contexts)), False)), f"why {statement}"

    def chunk_relevant(self, question, chunk, reference=None):
        self.calls.append(("relevant", chunk, reference))
        return bool(self.relevance.get(chunk, False))

    def generate_questions(self, answer, n):  # pragma: no cover - not used by these metrics
        return []

    def rate(self, criteria, input, output, expected=None):  # pragma: no cover
        return 3.0, ""


def rag_case(**kw) -> EvalCase:
    base = {"input": {"question": "Qual é a capital da Austrália?"}, "output": "OUT",
            "expected": "REF", "contexts": ["C1", "C2"]}
    base.update(kw)
    return EvalCase(**base)


def test_the_four_metrics_are_registered():
    assert set(RAG_TYPES) <= set(METRIC_TYPES)
    assert {"context_recall", "noise_sensitivity", "factual_correctness"} <= eval_runner.JUDGE_METRIC_TYPES
    assert "context_entities_recall" not in eval_runner.JUDGE_METRIC_TYPES  # deterministic, no judge


@pytest.mark.parametrize("mtype", RAG_TYPES)
def test_no_reference_is_not_evaluated_never_a_score(mtype):
    judge = ScriptJudge()
    for expected in (None, "", "   "):
        r = build_metric({"type": mtype}).evaluate(rag_case(expected=expected), EvalDeps(judge=judge))
        assert r.value is None and r.passed is None and "expected" in r.reason
    assert [c for c in judge.calls if c[0] != "relevant"] == []  # nothing was asked


@pytest.mark.parametrize("mtype", ["context_recall", "context_entities_recall", "noise_sensitivity"])
def test_no_contexts_is_not_evaluated(mtype):
    r = build_metric({"type": mtype}).evaluate(rag_case(contexts=[]), EvalDeps(judge=ScriptJudge()))
    assert r.value is None and r.passed is None and "context" in r.reason


@pytest.mark.parametrize("mtype", ["context_recall", "noise_sensitivity", "factual_correctness"])
def test_without_a_judge_nothing_is_scored(mtype):
    r = build_metric({"type": mtype}).evaluate(rag_case(), None)
    assert r.value is None and r.reason == "judge not configured"


# ---------------------------------------------------------------- context recall


def test_context_recall_exact():
    judge = ScriptJudge(statements={"REF": ["r1", "r2", "r3", "r4"]},
                        verdicts={("r1", ("C1", "C2")): True, ("r3", ("C1", "C2")): True,
                                  ("r4", ("C1", "C2")): True})
    r = build_metric({"type": "context_recall"}).evaluate(rag_case(), EvalDeps(judge=judge))
    assert r.value == pytest.approx(0.75) and r.passed is True  # default threshold 0.7
    assert [s["supported"] for s in r.details["statements"]] == [True, False, True, True]
    assert r.details["statements"][1] == {"statement": "r2", "supported": False, "reason": "why r2"}
    assert ("extract", "REF") in judge.calls and ("extract", "OUT") not in judge.calls  # the output is not read


def test_context_recall_judge_found_nothing_is_not_evaluated():
    r = build_metric({"type": "context_recall"}).evaluate(rag_case(), EvalDeps(judge=ScriptJudge()))
    assert r.value is None and r.details == {"statements": [], "not_evaluated": True}
    out = evaluate_case([build_metric({"type": "context_recall"})], rag_case(), EvalDeps(judge=ScriptJudge()))
    assert out["context_recall"].details["not_evaluated"] is True


def test_judged_text_is_sanitized_in_details():
    judge = ScriptJudge(statements={"REF": ["r1\x1b[31m"]})
    r = build_metric({"type": "context_recall"}).evaluate(rag_case(), EvalDeps(judge=judge))
    assert "\x1b" not in r.details["statements"][0]["statement"] and "\x1b" not in r.reason


def test_statements_are_capped_and_the_cap_is_visible():
    many = [f"r{i}" for i in range(metrics_rag.MAX_STATEMENTS + 7)]
    judge = ScriptJudge(statements={"REF": many}, verdicts={(s, ("C1", "C2")): True for s in many})
    r = build_metric({"type": "context_recall"}).evaluate(rag_case(), EvalDeps(judge=judge))
    assert len(r.details["statements"]) == metrics_rag.MAX_STATEMENTS and r.value == 1.0
    assert r.details["statements_total"] == len(many) and r.details["truncated"] is True
    assert sum(c[0] == "verify" for c in judge.calls) == metrics_rag.MAX_STATEMENTS


# ---------------------------------------------------------------- context entities recall


def test_entities_by_regex():
    text = ("Camberra é a capital da Austrália desde 1913. Em 19 de dezembro de 2026 o Banco do Brasil "
            "cobrou R$ 1.234,50 (15%) do pedido AND-118; contato: suporte@loja.com.br.")
    got = {(e["kind"], e["key"]) for e in extract_entities(text)}
    assert ("name", "australia") in got and ("name", "banco do brasil") in got
    assert ("value", "1913") in got and ("value", "1234.5") in got and ("value", "15%") in got
    assert ("date", "2026-12-19") in got and ("code", "and-118") in got
    assert ("email", "suporte@loja.com.br") in got
    assert ("name", "camberra") not in got  # one capitalized word that only starts the sentence
    assert ("name", "em") not in got


def test_entities_dates_in_several_forms_are_one_entity():
    ents = extract_entities("Entrega em 2026-12-19, ou seja 19/12/2026, December 19, 2026.")
    assert [(e["kind"], e["key"]) for e in ents] == [("date", "2026-12-19")]


def test_entities_number_formats_match():
    assert metrics_rag._number_key("1.234,50") == metrics_rag._number_key("1,234.50") == "1234.5"
    assert metrics_rag._number_key("2,5") == "2.5" and metrics_rag._number_key("200") == "200"


def test_context_entities_recall_exact():
    m = build_metric({"type": "context_entities_recall"})
    case = rag_case(expected="O pedido AND-118 de R$ 200 sai em 19/12/2026 de São Paulo para Curitiba.",
                    contexts=["Pedidos de São Paulo custam 200 reais.", "O pedido and-118 foi registrado."])
    r = m.evaluate(case, None)  # no judge needed
    found = {row["entity"]: row["found"] for row in r.details["entities"]}
    assert found == {"AND-118": True, "R$ 200": True, "19/12/2026": False, "São Paulo": True, "Curitiba": False}
    assert r.value == pytest.approx(3 / 5) and r.passed is True  # default threshold 0.5
    assert {row["kind"] for row in r.details["entities"]} == {"code", "value", "date", "name"}


def test_context_entities_recall_name_at_sentence_start_of_a_context_still_counts():
    case = rag_case(expected="A capital é Camberra.", contexts=["Camberra é a capital da Austrália."])
    r = build_metric({"type": "context_entities_recall"}).evaluate(case, None)
    assert r.value == 1.0 and r.details["entities"] == [{"entity": "Camberra", "kind": "name", "found": True}]


def test_context_entities_recall_without_entities_is_not_applicable():
    r = build_metric({"type": "context_entities_recall"}).evaluate(rag_case(expected="sim, pode."), None)
    assert r.value is None and r.passed is None and r.details == {"entities": []}


def test_context_entities_recall_is_bounded():
    huge = " ".join(f"Nome{i} Sobrenome{i}," for i in range(5_000))
    ents = extract_entities(huge)
    assert len(ents) <= metrics_rag.MAX_ENTITIES


# ---------------------------------------------------------------- noise sensitivity


@pytest.mark.parametrize("text", ["a-" * 25_000, "Ana, " * 10_000, "a.a+" * 12_500, ("\n" * 200 + "xAna ") * 243])
def test_entity_extraction_stays_fast_on_odd_texts(text):
    """The first of these took half a minute of a worker (audit Z-13)."""
    t0 = time.perf_counter()
    extract_entities(text)
    assert time.perf_counter() - t0 < 3


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Issue AND-118 and X9Z", [("code", "and-118"), ("code", "x9z")]),
        ("the CPF-RG pair", [("code", "cpf"), ("code", "rg")]),
        ("we met Ana_Souza at 9-5", [("name", "ana"), ("name", "souza"), ("value", "9"), ("value", "5")]),
    ],
)
def test_codes_and_acronyms(text, expected):
    assert [(e["kind"], e["key"]) for e in extract_entities(text)] == expected


def _noise_judge() -> ScriptJudge:
    # C1 relevant, C2 irrelevant. o1 correct; o2 wrong and in C1; o3 wrong and only in C2; o4 wrong, nowhere.
    return ScriptJudge(
        statements={"OUT": ["o1", "o2", "o3", "o4"]},
        relevance={"C1": True, "C2": False},
        verdicts={("o1", ("REF",)): True, ("o2", ("C1",)): True, ("o3", ("C2",)): True},
    )


def test_noise_sensitivity_relevant_mode_exact():
    judge = _noise_judge()
    r = build_metric({"type": "noise_sensitivity"}).evaluate(rag_case(), EvalDeps(judge=judge))
    assert r.value == pytest.approx(1 / 4) and r.passed is True  # lower is better: 0.25 <= 0.3
    rows = r.details["statements"]
    assert [row["counted"] for row in rows] == [False, True, False, False]
    assert rows[0]["supported"] is True and rows[0]["in_relevant"] is None  # a right statement is not checked
    assert r.details["relevance"] == [1, 0] and r.details["mode"] == "relevant"
    assert r.details["lower_is_better"] is True and "lower is better" in r.reason
    assert not any(c[0] == "verify" and c[2] == ("C2",) for c in judge.calls)  # irrelevant side not needed


def test_noise_sensitivity_says_when_contexts_were_left_out():  # audit Z-14
    few = build_metric({"type": "noise_sensitivity"}).evaluate(rag_case(), EvalDeps(judge=_noise_judge()))
    assert "contexts_total" not in few.details
    case = rag_case(contexts=[*rag_case().contexts, *(f"extra {i}" for i in range(MAX_CONTEXTS))])
    many = build_metric({"type": "noise_sensitivity"}).evaluate(case, EvalDeps(judge=_noise_judge()))
    assert many.details["contexts_total"] == len(case.contexts) > MAX_CONTEXTS == len(many.details["relevance"])


def test_noise_sensitivity_irrelevant_mode_exact():
    r = build_metric({"type": "noise_sensitivity", "params": {"mode": "irrelevant"}}).evaluate(
        rag_case(), EvalDeps(judge=_noise_judge()))
    assert r.value == pytest.approx(1 / 4)
    assert [row["counted"] for row in r.details["statements"]] == [False, False, True, False]


def test_noise_sensitivity_passes_when_low_and_fails_when_high():
    judge = ScriptJudge(statements={"OUT": ["o1"]}, relevance={"C1": True, "C2": True},
                        verdicts={("o1", ("C1", "C2")): True})
    r = build_metric({"type": "noise_sensitivity"}).evaluate(rag_case(), EvalDeps(judge=judge))
    assert r.value == 1.0 and r.passed is False
    ok = build_metric({"type": "noise_sensitivity"}).evaluate(rag_case(), EvalDeps(judge=_noise_judge()))
    assert ok.passed is True
    assert build_metric({"type": "noise_sensitivity"}).lower_is_better is True


def test_noise_sensitivity_no_output_statements():
    r = build_metric({"type": "noise_sensitivity"}).evaluate(rag_case(), EvalDeps(judge=ScriptJudge()))
    assert r.value is None and r.details["not_evaluated"] is True
    empty = build_metric({"type": "noise_sensitivity"}).evaluate(rag_case(output=""), EvalDeps(judge=ScriptJudge()))
    assert empty.value is None and "not_evaluated" not in empty.details


def test_noise_sensitivity_rejects_an_unknown_mode():
    with pytest.raises(ValueError, match="mode"):
        build_metric({"type": "noise_sensitivity", "params": {"mode": "both"}})


# ---------------------------------------------------------------- factual correctness


def _fc_judge() -> ScriptJudge:
    # Output: o1 right, o2 wrong (precision 1/2). Reference: r1 in the output, r2 and r3 not (recall 1/3).
    return ScriptJudge(statements={"OUT": ["o1", "o2"], "REF": ["r1", "r2", "r3"]},
                       verdicts={("o1", ("REF",)): True, ("r1", ("OUT",)): True})


def test_factual_correctness_f1_exact():
    r = build_metric({"type": "factual_correctness"}).evaluate(rag_case(contexts=[]), EvalDeps(judge=_fc_judge()))
    assert r.details["precision"] == pytest.approx(0.5) and r.details["recall"] == pytest.approx(1 / 3)
    assert r.value == pytest.approx(0.4) and r.passed is False  # F1(0.5, 1/3) = 0.4 < 0.6
    assert [row["side"] for row in r.details["statements"]] == ["output", "output", "reference", "reference",
                                                                   "reference"]
    assert r.details["mode"] == "f1" and r.details["beta"] == 1.0


def test_factual_correctness_beta_and_modes():
    deps = EvalDeps(judge=_fc_judge())
    f2 = build_metric({"type": "factual_correctness", "params": {"beta": 2}}).evaluate(rag_case(), deps)
    assert f2.value == pytest.approx(f_beta(0.5, 1 / 3, 2)) and "F2" in f2.reason
    judge = _fc_judge()
    p = build_metric({"type": "factual_correctness", "params": {"mode": "precision"}}).evaluate(
        rag_case(), EvalDeps(judge=judge))
    assert p.value == pytest.approx(0.5) and p.details["recall"] is None
    assert ("extract", "REF") not in judge.calls  # precision only asks what it needs
    judge = _fc_judge()
    rec = build_metric({"type": "factual_correctness", "params": {"mode": "recall"}}).evaluate(
        rag_case(), EvalDeps(judge=judge))
    assert rec.value == pytest.approx(1 / 3) and rec.details["precision"] is None
    assert ("extract", "OUT") not in judge.calls


def test_factual_correctness_does_not_need_contexts():
    r = build_metric({"type": "factual_correctness"}).evaluate(rag_case(contexts=[]), EvalDeps(judge=_fc_judge()))
    assert r.value is not None


def test_factual_correctness_empty_output():
    judge = ScriptJudge(statements={"REF": ["r1"]})
    r = build_metric({"type": "factual_correctness"}).evaluate(rag_case(output=""), EvalDeps(judge=judge))
    assert r.value == 0.0 and r.details["recall"] == 0.0  # nothing of the reference was said
    p = build_metric({"type": "factual_correctness", "params": {"mode": "precision"}}).evaluate(
        rag_case(output=""), EvalDeps(judge=judge))
    assert p.value is None


def test_factual_correctness_nothing_extracted_is_not_evaluated():
    r = build_metric({"type": "factual_correctness"}).evaluate(rag_case(), EvalDeps(judge=ScriptJudge()))
    assert r.value is None and r.details["not_evaluated"] is True
    only_out = ScriptJudge(statements={"OUT": ["o1"]}, verdicts={("o1", ("REF",)): True})
    r = build_metric({"type": "factual_correctness"}).evaluate(rag_case(), EvalDeps(judge=only_out))
    assert r.value is None and r.details["not_evaluated"] is True and "expected output" in r.reason


@pytest.mark.parametrize("params", [{"mode": "f2"}, {"beta": 0}, {"beta": -1}, {"beta": True}, {"beta": "1"},
                                    {"beta": float("inf")}, {"beta": 11}, {"other": 1}])
def test_factual_correctness_rejects_bad_params(params):
    with pytest.raises(ValueError):
        build_metric({"type": "factual_correctness", "params": params})


def test_f_beta():
    assert f_beta(0, 0) == 0.0 and f_beta(1, 1) == 1.0
    assert f_beta(0.5, 1.0) == pytest.approx(2 / 3)


# ---------------------------------------------------------------- offline (heuristic) judge


def test_offline_heuristic_judge_runs_all_four():
    case = EvalCase(input={"question": "Qual é a capital da Austrália?"}, output="A capital da Austrália é Camberra.",
                    expected="A capital da Austrália é Camberra.",
                    contexts=["Camberra é a capital da Austrália desde 1913.", "Sydney é a maior cidade."])
    out = evaluate_case([build_metric({"type": t}) for t in RAG_TYPES], case, EvalDeps.offline())
    assert out["context_recall"].value == 1.0 and out["factual_correctness"].value == 1.0
    assert out["noise_sensitivity"].value == 0.0 and out["context_entities_recall"].value == 1.0


# ---------------------------------------------------------------- experiment runner storage


def _scored(metrics, deps, item=None):
    item = item or {"input": {"question": "Qual é a capital da Austrália?"}, "expected_output": "REF",
                    "context": ["C1", "C2"]}
    cell = eval_runner.CellResult(item_id="i1", variant="v", output="OUT")
    eval_runner._score_cell(cell, item, metrics, deps, None)
    return cell.scores


def test_runner_stores_details_provenance_and_direction():
    deps = EvalDeps(judge=_noise_judge())  # not the heuristic: provenance says `llm`
    metrics = [build_metric({"type": "noise_sensitivity"})]
    scores = _scored(metrics, deps)
    s = scores["noise_sensitivity"]
    assert (s["judge_kind"], s["judge_model"], s["simulated"]) == ("llm", "fake-judge", False)
    assert s["lower_is_better"] is True and s["details"]["lower_is_better"] is True
    assert s["details"]["mode"] == "relevant" and s["details"]["relevance"] == [1, 0]
    assert [r["counted"] for r in s["details"]["statements"]] == [False, True, False, False]
    assert s["details"]["statements"][0]["in_relevant"] is None
    json.dumps(scores)  # storable as JSON


def test_runner_stores_factual_correctness_sides_and_summary():
    scores = _scored([build_metric({"type": "factual_correctness"})], EvalDeps(judge=_fc_judge()))
    d = scores["factual_correctness"]["details"]
    assert d["precision"] == pytest.approx(0.5) and d["recall"] == pytest.approx(1 / 3) and d["beta"] == 1.0
    assert [r["side"] for r in d["statements"]] == ["output", "output", "reference", "reference", "reference"]
    assert "lower_is_better" not in scores["factual_correctness"]


def test_runner_stores_entities_without_judge_provenance():
    item = {"input": {"question": "q"}, "expected_output": "Fica em São Paulo.", "context": ["Sede em São Paulo."]}
    scores = _scored([build_metric({"type": "context_entities_recall"})], EvalDeps.offline(), item)
    s = scores["context_entities_recall"]
    assert s["value"] == 1.0 and "judge_kind" not in s
    assert s["details"] == {"entities": [{"entity": "São Paulo", "kind": "name", "found": True}]}


def test_runner_keeps_the_metric_cap_count():
    many = [f"r{i}" for i in range(metrics_rag.MAX_STATEMENTS + 3)]
    judge = ScriptJudge(statements={"REF": many})
    scores = _scored([build_metric({"type": "context_recall"})], EvalDeps(judge=judge))
    d = scores["context_recall"]["details"]
    assert len(d["statements"]) == metrics_rag.MAX_STATEMENTS
    assert d["statements_total"] == len(many) and d["truncated"] is True


def test_runner_heuristic_judge_is_simulated():
    scores = _scored([build_metric({"type": "context_recall"})], EvalDeps(judge=HeuristicJudge()))
    assert scores["context_recall"]["simulated"] is True


def _cell(value, lower=False):
    score = {"value": value, "passed": None, "judge_kind": "llm", "judge_model": "m", "simulated": False}
    if lower:
        score["lower_is_better"] = True
    return SimpleNamespace(item_id="i", variant="v", scores={"m": score}, error=None, output="x")


def test_regressions_follow_the_metric_direction():
    # Higher is better: 0.8 -> 0.5 is a regression, 0.5 -> 0.8 is not.
    assert eval_runner.find_regressions([_cell(0.8)], [_cell(0.5)])
    assert not eval_runner.find_regressions([_cell(0.5)], [_cell(0.8)])
    # Lower is better (noise sensitivity): 0.1 -> 0.5 is a regression, 0.5 -> 0.1 is not.
    assert eval_runner.find_regressions([_cell(0.1, True)], [_cell(0.5, True)])
    assert not eval_runner.find_regressions([_cell(0.5, True)], [_cell(0.1, True)])


# ---------------------------------------------------------------- calibration


def test_rag_metrics_are_calibration_metrics_with_labeled_examples():
    assert {"context_recall", "factual_correctness", "noise_sensitivity"} <= set(cal.CALIBRATION_METRICS)
    doc = json.loads((Path(cal.__file__).parent / "calibration_starter.json").read_text(encoding="utf-8"))
    cases = [cal.parse_case(c) for c in doc["cases"]]
    rows = cal.calibrate(cases, ["context_recall", "factual_correctness", "noise_sensitivity"], EvalDeps.offline())
    summary = cal.summarize(rows, ["context_recall", "factual_correctness", "noise_sensitivity"])
    for metric in ("context_recall", "factual_correctness", "noise_sensitivity"):
        assert summary[metric]["labeled"] >= 20 and summary[metric]["pairs"] > 0, metric
