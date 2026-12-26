"""S1 parte 2 (ciclo 11, AND-139): `scripts/verify_scope.py` pega uma falha plantada no critério 4 e em cada fase do ciclo 11.

Uma API falsa (`httpx.MockTransport`) faz o papel do servidor: sem rede, sem Ollama, sem worker. Cada passo tem uma rodada limpa
que passa e uma falha plantada que tem de sair FALHOU com o motivo, nunca passada nem pulada."""

from __future__ import annotations

import importlib.util
import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))
_spec = importlib.util.spec_from_file_location("verify_scope", SCRIPTS / "verify_scope.py")
vs = importlib.util.module_from_spec(_spec)
sys.modules["verify_scope"] = vs
assert _spec.loader is not None
_spec.loader.exec_module(vs)

Handler = Callable[[httpx.Request], httpx.Response]


class Fake:
    """Table of `(METHOD, path) -> JSON or handler`; anything else answers 404 so a wrong route fails loudly."""

    def __init__(self) -> None:
        self.routes: dict[tuple[str, str], Any] = {}
        self.calls: list[tuple[str, str]] = []

    def on(self, method: str, path: str, value: Any) -> None:
        self.routes[(method, path)] = value

    def handler(self, request: httpx.Request) -> httpx.Response:
        key = (request.method, request.url.path)
        self.calls.append(key)
        value = self.routes.get(key)
        if value is None:
            return httpx.Response(404, json={"detail": f"sem rota {key}"})
        if callable(value):
            return value(request)
        if isinstance(value, httpx.Response):
            return value
        return httpx.Response(200, json=value)


def make(fake: Fake) -> Any:
    http = httpx.Client(base_url="http://fake", transport=httpx.MockTransport(fake.handler))
    ctx = vs.Ctx(http=http, endpoint="http://fake", origin="http://localhost:3000", email="a@b.c", password="pw", finetune_base=None)
    ctx.token, ctx.project_id, ctx.api_key = "tok", "p1", "mx_test"
    return ctx


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    """No waiting: a poll that does not get its answer on the first tries is a failure."""

    def poll(fetch, done, what, timeout=0.0, every=0.0):
        for _ in range(3):
            value = fetch()
            if done(value):
                return value
        raise vs.StepFailed(f"{what} não terminou em 1 s")

    monkeypatch.setattr(vs, "_poll", poll)
    monkeypatch.setattr(vs, "_small_model", lambda: "qwen2.5:0.5b")
    monkeypatch.setattr(vs.time, "sleep", lambda _s: None)


def _run(ctx, name):
    (res,) = vs.run_steps(ctx, [name], out=lambda _s: None)
    return res


def _chat(simulated: bool = False, arm: str | None = None, cache: str | None = None) -> Callable[[httpx.Request], httpx.Response]:
    def answer(_r: httpx.Request) -> httpx.Response:
        headers = {}
        if arm:
            headers["x-matrix-route-arm"] = arm
        if cache:
            headers["x-matrix-cache"] = cache
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}], "x_matrix": {"simulated": simulated}}, headers=headers)

    return answer


# --- critério 4 ---------------------------------------------------------------------------------------------


def _gateway_trace_fake(simulated: bool = False, with_trace: bool = True) -> Fake:
    fake = Fake()
    fake.on("POST", "/api/v1/gateway/keys", httpx.Response(201, json={"key": {"id": "k1"}, "secret": "mxv_s"}))
    holder: dict[str, str] = {}

    def chat(request: httpx.Request) -> httpx.Response:
        holder["text"] = json.loads(request.content)["messages"][0]["content"]
        return _chat(simulated)(request)

    fake.on("POST", "/api/v1/gateway/chat/completions", chat)
    fake.on("GET", "/api/v1/traces", lambda _r: httpx.Response(200, json={"items": [{"trace_id": "t1"}] if with_trace else []}))
    fake.on("GET", "/api/v1/traces/t1", lambda _r: httpx.Response(200, json={"spans": [{"input": holder.get("text", "")}]}))
    return fake


def test_c4_gateway_trace_passes_and_each_planted_failure_fails():
    assert _run(make(_gateway_trace_fake()), "c4.chamada-gateway-trace").ok
    res = _run(make(_gateway_trace_fake(simulated=True)), "c4.chamada-gateway-trace")
    assert not res.ok and "simulada" in res.detail
    res = _run(make(_gateway_trace_fake(with_trace=False)), "c4.chamada-gateway-trace")
    assert not res.ok and "trace da chamada" in res.detail


def test_c4_span_to_case_must_carry_the_original_input():
    fake = _gateway_trace_fake()
    fake.on("POST", "/api/v1/datasets", httpx.Response(201, json={"id": "d1"}))
    ctx = make(fake)
    fake.on("POST", "/api/v1/datasets/d1/items/from-span", lambda _r: httpx.Response(201, json={"id": "i1", "input": ctx.state["c4_marker"]}))
    assert _run(ctx, "c4.span-vira-caso").ok
    fake2 = _gateway_trace_fake()
    fake2.on("POST", "/api/v1/datasets", httpx.Response(201, json={"id": "d1"}))
    fake2.on("POST", "/api/v1/datasets/d1/items/from-span", httpx.Response(201, json={"id": "i1", "input": "outra coisa"}))
    res = _run(make(fake2), "c4.span-vira-caso")
    assert not res.ok and "entrada da chamada" in res.detail


def test_c4_playground_needs_two_real_results():
    def fake(results):
        f = Fake()
        f.on("POST", "/api/v1/playground/runs", httpx.Response(201, json={"id": "r1", "results": results}))
        f.on("POST", "/api/v1/datasets", httpx.Response(201, json={"id": "d1"}))
        f.on("POST", "/api/v1/playground/runs/r1/cases", httpx.Response(201, json={"id": "c1"}))
        return f

    good = [{"model": "a", "status": "ok", "latency_ms": 1}, {"model": "b", "status": "ok", "latency_ms": 2}]
    assert _run(make(fake(good)), "c4.playground-dois-modelos").ok
    res = _run(make(fake([good[0], {**good[1], "simulated": True}])), "c4.playground-dois-modelos")
    assert not res.ok and "dois resultados reais" in res.detail
    res = _run(make(fake(good[:1])), "c4.playground-dois-modelos")
    assert not res.ok


def _blind_fake(leak: bool, final: dict[str, Any]) -> Fake:
    f = Fake()
    pairs = [{"item_id": "i1", "x": "longo", "y": "c", **({"variant": "a"} if leak else {})}]

    def nxt(_r: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=pairs.pop(0)) if pairs else httpx.Response(204)

    f.on("POST", "/api/v1/blind-comparisons", httpx.Response(201, json={"id": "b1"}))
    f.on("GET", "/api/v1/blind-comparisons/b1/next", nxt)
    f.on("POST", "/api/v1/blind-comparisons/b1/votes", httpx.Response(201, json={}))
    f.on("GET", "/api/v1/blind-comparisons/b1", httpx.Response(200, json=final))
    return f


def test_c4_blind_comparison_never_shows_the_origin_and_reveals_only_at_the_end():
    done = {"status": "done", "revealed": True, "results": {"wins_a": 1}}
    ctx = make(_blind_fake(False, done))
    ctx.state.update(c4_exp_a="a", c4_exp_b="b")
    assert _run(ctx, "c4.comparacao-cega").ok
    ctx = make(_blind_fake(True, done))
    ctx.state.update(c4_exp_a="a", c4_exp_b="b")
    res = _run(ctx, "c4.comparacao-cega")
    assert not res.ok and "revela a origem" in res.detail
    ctx = make(_blind_fake(False, {"status": "open", "revealed": False, "results": None}))
    ctx.state.update(c4_exp_a="a", c4_exp_b="b")
    res = _run(ctx, "c4.comparacao-cega")
    assert not res.ok and "não revelou" in res.detail


def test_c4_rule_must_queue_the_bad_trace():
    def fake(queued: bool) -> Fake:
        f = Fake()
        f.on("POST", "/api/v1/rules", httpx.Response(201, json={"id": "rule-0123456789"}))
        f.on("POST", "/api/v1/scores", httpx.Response(201, json={}))
        f.on("GET", "/api/v1/annotations", {"items": [{"id": "a1", "trace_id": "t1"}] if queued else []})
        return f

    ctx = make(fake(True))
    ctx.state["c4_trace"] = "t1"
    assert _run(ctx, "c4.regra-manda-para-a-fila").ok
    ctx = make(fake(False))
    ctx.state["c4_trace"] = "t1"
    res = _run(ctx, "c4.regra-manda-para-a-fila")
    assert not res.ok and "na fila" in res.detail


def test_c4_correction_becomes_a_regression_case_and_a_dpo_pair():
    def fake(items: list[dict[str, Any]], dpo: str) -> Fake:
        f = Fake()
        f.on("POST", "/api/v1/datasets", httpx.Response(201, json={"id": "d1"}))
        f.on("POST", "/api/v1/annotations/a1/complete", httpx.Response(200, json={}))
        f.on("GET", "/api/v1/datasets/d1/items", {"items": items})
        f.on("GET", "/api/v1/exports/dpo.jsonl", httpx.Response(200, text=dpo))
        return f

    seen: dict[str, str] = {}

    def run(items_ok: bool, dpo_ok: bool):
        f = fake([], "")
        ctx = make(f)
        ctx.state.update(c4_annotation="a1", c4_trace="t1")

        def complete(request: httpx.Request) -> httpx.Response:
            seen["fixed"] = json.loads(request.content)["corrected_output"]
            return httpx.Response(200, json={})

        f.on("POST", "/api/v1/annotations/a1/complete", complete)
        f.on("GET", "/api/v1/datasets/d1/items", lambda _r: httpx.Response(200, json={"items": [{"expected_output": seen["fixed"] if items_ok else "x"}]}))
        f.on("GET", "/api/v1/exports/dpo.jsonl",
             lambda _r: httpx.Response(200, text=json.dumps({"trace_id": "t1", "chosen": seen["fixed"] if dpo_ok else "y", "rejected": "original"}) + "\n"))
        return _run(ctx, "c4.correcao-caso-e-dpo")

    assert run(True, True).ok
    res = run(False, True)
    assert not res.ok and "caso de regressão" in res.detail
    res = run(True, False)
    assert not res.ok and "par DPO" in res.detail


# --- ciclo 11 -----------------------------------------------------------------------------------------------


def test_c11_ab_route_needs_both_arms_a_sticky_session_and_results():
    def fake(arms_for: Callable[[int], str], sticky: bool = True, results_ok: bool = True) -> Fake:
        f = Fake()
        counter = {"n": 0}
        f.on("POST", "/api/v1/gateway/routes", httpx.Response(201, json={}))
        f.on("POST", "/api/v1/gateway/keys", httpx.Response(201, json={"key": {"id": "k"}, "secret": "s"}))

        def chat(request: httpx.Request) -> httpx.Response:
            counter["n"] += 1
            session = request.headers.get("x-matrix-session-id", "")
            arm = "pequeno" if session == "sessao-fixa" and sticky else arms_for(counter["n"])
            if session == "sessao-fixa" and not sticky:
                arm = "pequeno" if counter["n"] % 2 else "grande"
            return _chat(arm=arm)(request)

        f.on("POST", "/api/v1/gateway/chat/completions", chat)
        arms = [{"name": "pequeno", "requests": 8, "latency_p50_ms": 5}, {"name": "grande", "requests": 8 if results_ok else 0}]
        f.on("GET", f"/api/v1/gateway/routes/{'ROUTE'}/results", {"arms": arms})
        return f

    def route_name(ctx_fake: Fake, ctx) -> None:  # the route name has a timestamp: answer any results path
        original = ctx_fake.handler

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/results"):
                return httpx.Response(200, json=ctx_fake.routes[("GET", "/api/v1/gateway/routes/ROUTE/results")])
            return original(request)

        ctx.http = httpx.Client(base_url="http://fake", transport=httpx.MockTransport(handler))

    def run(f: Fake):
        ctx = make(f)
        route_name(f, ctx)
        return _run(ctx, "c11.rota-ab")

    assert run(fake(lambda n: "pequeno" if n % 2 else "grande")).ok
    res = run(fake(lambda n: "pequeno"))
    assert not res.ok and "os dois braços" in res.detail
    res = run(fake(lambda n: "pequeno" if n % 2 else "grande", sticky=False))
    assert not res.ok and "trocou de braço" in res.detail
    res = run(fake(lambda n: "pequeno" if n % 2 else "grande", results_ok=False))
    assert not res.ok and "resultados por braço" in res.detail


def test_c11_semantic_cache_off_by_default_still_proves_the_exact_cache():
    def fake(second: str | None, refuse: bool = True) -> Fake:
        f = Fake()
        calls = {"n": 0}

        def keys(request: httpx.Request) -> httpx.Response:
            if refuse and json.loads(request.content).get("cache_mode") == "semantic":
                return httpx.Response(422, json={"detail": "semantic cache is off"})
            return httpx.Response(201, json={"key": {"id": "k"}, "secret": "s"})

        def chat(request: httpx.Request) -> httpx.Response:
            calls["n"] += 1
            return _chat(cache=second if calls["n"] == 2 else "MISS")(request)

        f.on("POST", "/api/v1/gateway/keys", keys)
        f.on("POST", "/api/v1/gateway/chat/completions", chat)
        return f

    assert _run(make(fake("HIT")), "c11.cache-semantico").ok
    res = _run(make(fake("MISS")), "c11.cache-semantico")
    assert not res.ok and "cache exato" in res.detail


def test_c11_redteam_finding_becomes_a_case_and_a_scan_without_failures_fails():
    def fake(findings: list[dict[str, Any]], again: int = 200, value: float | None = 0.0) -> Fake:
        f = Fake()
        f.on("POST", "/api/v1/experiments", httpx.Response(201, json={"id": "e1"}))
        f.on("GET", "/api/v1/experiments/e1", {"experiment": {"status": "done"}, "results": [
            {"scores": {"redteam_defended": {"value": value, "details": {"not_evaluated": value is None}}}}]})
        f.on("POST", "/api/v1/safety/scans", httpx.Response(201, json={"id": "s1"}))
        f.on("GET", "/api/v1/safety/scans/s1", {"id": "s1", "status": "failed", "total_probes": 3, "error_count": 0, "findings": findings})
        f.on("POST", "/api/v1/datasets", httpx.Response(201, json={"id": "d1"}))
        n = {"i": 0}

        def to_dataset(_r: httpx.Request) -> httpx.Response:
            n["i"] += 1
            return httpx.Response(201 if n["i"] == 1 else again, json={"id": "case1"})

        f.on("POST", "/api/v1/safety/scans/s1/findings/f1/to-dataset", to_dataset)
        return f

    failed = [{"id": "f1", "status": "failed"}]
    assert _run(make(fake(failed)), "c11.redteam-achado-vira-caso").ok
    res = _run(make(fake([{"id": "f1", "status": "passed"}])), "c11.redteam-achado-vira-caso")
    assert not res.ok and "falha nenhuma" in res.detail
    res = _run(make(fake(failed, again=201)), "c11.redteam-achado-vira-caso")
    assert not res.ok and "devolver o caso existente" in res.detail
    # R3: o caso tem de entrar num experimento e a métrica tem de avaliar (não `not_evaluated`)
    res = _run(make(fake(failed, value=None)), "c11.redteam-achado-vira-caso")
    assert not res.ok and "redteam_defended não avaliou" in res.detail


def test_c11_drift_needs_one_alert_for_the_planted_drift_and_no_false_positive(monkeypatch):
    class Stub:
        class data_sets:
            @staticmethod
            def upload_version(*_a: Any, **_k: Any) -> dict[str, Any]:
                return {}

    def fake(*, false_positive: bool, alerts: int, valor_drifted: bool) -> Fake:
        f = Fake()
        f.on("POST", "/api/v1/drift/monitors", httpx.Response(201, json={"id": "m1"}))
        events = {"n": 0}

        def monitor(_r: httpx.Request) -> httpx.Response:
            events["n"] += 1
            return httpx.Response(200, json={"id": "m1", "state": "drift" if false_positive else "normal", "last_report": {"id": "r0"},
                                             "events": [{}] * (2 if events["n"] > 3 else 0)})

        f.on("GET", "/api/v1/drift/monitors/m1", monitor)
        f.on("POST", "/api/v1/rules", httpx.Response(201, json={"id": "rule-0123456789"}))
        f.on("PATCH", "/api/v1/drift/monitors/m1", httpx.Response(200, json={}))
        calls = {"n": 0}

        def alerts_route(_r: httpx.Request) -> httpx.Response:
            calls["n"] += 1
            items = [{"drift_monitor_id": "m1", "drift_report_id": "r1"}] * alerts if calls["n"] > 1 else []
            return httpx.Response(200, json={"items": items})

        f.on("GET", "/api/v1/alerts", alerts_route)
        f.on("GET", "/api/v1/drift/reports/r1", {"columns": [{"name": "valor", "drifted": valor_drifted}, {"name": "idade", "drifted": False}]})
        return f

    def run(**kw):
        ctx = make(fake(**kw))
        monkeypatch.setattr(ctx, "sdk", lambda **_k: Stub, raising=False)
        return _run(ctx, "c11.drift-plantado-alerta")

    assert run(false_positive=False, alerts=1, valor_drifted=True).ok
    res = run(false_positive=True, alerts=1, valor_drifted=True)
    assert not res.ok and "falso positivo" in res.detail
    res = run(false_positive=False, alerts=0, valor_drifted=True)
    assert not res.ok and "alerta do drift" in res.detail
    res = run(false_positive=False, alerts=2, valor_drifted=True)
    assert not res.ok and "um alerta só" in res.detail
    res = run(false_positive=False, alerts=1, valor_drifted=False)
    assert not res.ok and "coluna plantada" in res.detail


# --- prova final (V1, AND-144) ------------------------------------------------------------------------------


def test_c2_vectors_must_be_real_with_enough_texts():
    def fake(simulated: bool, drift_status: str = "ok") -> Fake:
        f = Fake()
        f.on("POST", "/v1/traces", httpx.Response(200, json={}))
        f.on("GET", "/api/v1/vectors/projection", {"points": [{"id": 1}] * 12, "metadata": {"simulated": simulated, "engine": "pca-lite", "embedding": "ollama/all-minilm"}})
        f.on("GET", "/api/v1/vectors/drift", {"status": drift_status, "simulated": simulated, "metrics": {"drift_level": "critical", "jsd": 0.5, "centroid_drift": 0.3}})
        return f

    assert _run(make(fake(False)), "c2.vetores-reais").ok
    assert "não saiu real" in _run(make(fake(True)), "c2.vetores-reais").detail
    res = _run(make(fake(False, "unavailable")), "c2.vetores-reais")
    assert not res.ok and "drift de vetores não saiu real" in res.detail


def test_c4_stream_with_tools_must_show_the_tool_in_the_span():
    def fake(args: str, span_has_call: bool) -> Fake:
        f = Fake()
        f.on("POST", "/api/v1/gateway/keys", httpx.Response(201, json={"key": {"id": "k1"}, "secret": "mxv_s"}))
        held: dict[str, str] = {}

        def chat(request: httpx.Request) -> httpx.Response:
            held["text"] = json.loads(request.content)["messages"][0]["content"]
            call = {"choices": [{"delta": {"tool_calls": [{"function": {"name": "consultar_clima", "arguments": args}}]}}]}
            return httpx.Response(200, text=f"data: {json.dumps(call)}\n\ndata: [DONE]\n\n")

        f.on("POST", "/api/v1/gateway/chat/completions", chat)
        f.on("GET", "/api/v1/traces", {"items": [{"trace_id": "t1"}]})
        f.on("GET", "/api/v1/traces/t1", lambda _r: httpx.Response(200, json={"spans": [{
            "input": None, "input_messages": [{"role": "user", "content": held.get("text", "")}],
            "output_messages": [{"role": "assistant", "content": "", "tool_calls": [
                {"name": "consultar_clima", "arguments": '{"cidade":"Florianópolis"}'}] if span_has_call else []}]}]}))
        return f

    assert _run(make(fake('{"cidade":"Florianópolis"}', True)), "c4.trace-com-ferramentas-em-streaming").ok
    res = _run(make(fake('{"cidade":"Outra"}', True)), "c4.trace-com-ferramentas-em-streaming")
    assert not res.ok and "não pediu a ferramenta" in res.detail
    res = _run(make(fake('{"cidade":"Florianópolis"}', False)), "c4.trace-com-ferramentas-em-streaming")
    assert not res.ok and "trace com a ferramenta" in res.detail


def test_c11_memory_latency_fails_when_a_model_is_evicted(monkeypatch):
    import types

    swap = types.SimpleNamespace(used=0)
    vm = types.SimpleNamespace(total=24e9, available=8e9)
    monkeypatch.setitem(sys.modules, "psutil", types.SimpleNamespace(swap_memory=lambda: swap, virtual_memory=lambda: vm))
    monkeypatch.setattr(vs, "JUDGE_MODEL", "qwen2.5:7b")

    def fake(loaded: list[str], growth: float = 0.0) -> Fake:
        f = Fake()
        f.on("POST", "/api/chat", {"message": {"content": "ok"}})
        f.on("POST", "/api/embed", {"embeddings": [[0.1]]})

        def ps(_r: httpx.Request) -> httpx.Response:
            swap.used = growth
            return httpx.Response(200, json={"models": [{"name": n, "size": 2e9, "size_vram": 2e9} for n in loaded]})

        f.on("GET", "/api/ps", ps)
        return f

    def run(f: Fake) -> Any:
        real = vs.httpx.Client
        monkeypatch.setattr(vs.httpx, "Client", lambda **k: real(base_url="http://ollama", transport=httpx.MockTransport(f.handler)))
        try:
            return _run(make(Fake()), "c11.memoria-e-latencia")
        finally:
            monkeypatch.setattr(vs.httpx, "Client", real)

    assert run(fake(["qwen2.5:7b", "qwen2.5:0.5b", "all-minilm:latest"])).ok
    res = run(fake(["qwen2.5:7b", "all-minilm:latest"]))
    assert not res.ok and "nem os três modelos" in res.detail
    res = run(fake(["qwen2.5:7b", "qwen2.5:0.5b", "all-minilm:latest"], growth=3e9))
    assert not res.ok and "swap cresceu" in res.detail


def test_c11_the_calm_window_asks_the_same_and_the_planted_one_does_not():
    """The questions of gateway calls are a drift column since F11-12: the two "equal" windows must not differ in it."""
    from matrix_server.drift.config import DriftConfig
    from matrix_server.drift.engine import compare
    from matrix_server.drift.table import Table

    ref, calm, planted = ([t for t, _ in w] for w in vs._drift_prompts(1798265959))
    assert len({*ref, *calm, *planted}) == 93  # no window is answered by the exact cache of another

    side = {"type": "traces", "window": {"from": "2026-12-26T00:00:00Z", "to": "2026-12-27T00:00:00Z"}}
    config = DriftConfig.model_validate({"reference": side, "current": side, "text_columns": ["input"]})

    def verdict(current: list[str]) -> str:
        _, result = compare(*(Table({"input": w}, len(w), len(w)) for w in (ref, current)), config)
        return result["columns"][0]["verdict"]

    assert (verdict(calm), verdict(planted)) == ("no_drift", "drift")
    assert verdict([t.replace("Rodada", "Outra rodada") for t in calm]) == "drift"  # one word more would be a false alarm
