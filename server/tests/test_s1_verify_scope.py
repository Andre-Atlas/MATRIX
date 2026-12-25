"""S1 (ciclo 11, AND-139): the scope script `scripts/verify_scope.py` catches a planted failure in each criterion.

A fake API (httpx.MockTransport) stands in for the server; no network, no Ollama. Each criterion has a clean run
that passes and a planted failure that must come out FALHOU with its reason, never skipped or passed."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import httpx
import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))
_spec = importlib.util.spec_from_file_location("verify_scope", SCRIPTS / "verify_scope.py")
vs = importlib.util.module_from_spec(_spec)
sys.modules["verify_scope"] = vs  # dataclasses look the module up here
assert _spec.loader is not None
_spec.loader.exec_module(vs)


class FakeApi:
    def __init__(self) -> None:
        self.routes = {"/api/v1/alpha": {"items": []}, "/api/v1/beta": {"name": "x"}}
        self.audit = [{"target": "127.0.0.1"}, {"target": "host.docker.internal"}]
        self.logs = [{"provider": "ollama", "simulated": False}]

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/v1/auth/login":
            return httpx.Response(200, json={"token": "tok"})
        if path == "/api/v1/projects" and request.method == "POST":
            return httpx.Response(201, json={"project": {"id": "p1", "name": "n"}})
        if path == "/api/v1/projects/p1/keys":
            return httpx.Response(201, json={"id": "k", "prefix": "x", "api_key": "mx_test"})
        if path == "/api/v1/projects/p1/audit-log":
            return httpx.Response(200, json={"items": self.audit, "next_cursor": None})
        if path == "/api/v1/gateway/logs":
            return httpx.Response(200, json={"logs": self.logs, "total": len(self.logs)})
        if path in self.routes:
            return httpx.Response(200, json=self.routes[path])
        return httpx.Response(404, json={})


def make(api: FakeApi, *, base: str | None = None):
    http = httpx.Client(base_url="http://fake", transport=httpx.MockTransport(api.handler))
    return vs.Ctx(
        http=http, endpoint="http://fake", origin="http://localhost:3000", email="a@b.c", password="pw",
        finetune_base=base,
    )


@pytest.fixture(autouse=True)
def _routes(monkeypatch):
    import scan_simulated

    monkeypatch.setattr(scan_simulated, "read_routes", lambda: ["/api/v1/alpha", "/api/v1/beta"])


def _run(ctx, name):
    (res,) = vs.run_steps(ctx, [name], out=lambda _s: None)
    return res


def test_private_hosts():
    for ok in ("127.0.0.1", "localhost", "host.docker.internal", "192.168.1.5", "10.0.0.2", "::1", "ollama", "[::1]"):
        assert vs.is_private_host(ok), ok
    for bad in ("api.openai.com", "8.8.8.8", "example.com", "", None):
        assert not vs.is_private_host(bad), bad


def test_criterion_2_clean_run_passes_and_planted_simulation_fails():
    api = FakeApi()
    assert _run(make(api), "c2.varredura-projeto-novo").ok
    api.routes["/api/v1/beta"] = {"data": [{"simulated": True}]}
    res = _run(make(api), "c2.varredura-projeto-novo")
    assert not res.ok and "simulated=true em /api/v1/beta" in res.detail


def test_criterion_2_with_data_fails_when_no_data_was_made_or_a_sweep_proves_nothing():
    api = FakeApi()
    res = _run(make(api), "c2.varredura-com-dados")
    assert not res.ok and "dados" in res.detail
    api.routes.clear()
    res = _run(make(api), "c2.varredura-projeto-novo")
    assert not res.ok and "não provou nada" in res.detail


def test_criterion_2_with_data_passes_after_the_loop_made_data():
    ctx = make(FakeApi())
    ctx.state["data_made"] = ["duas versões de modelo"]
    assert _run(ctx, "c2.varredura-com-dados").ok


def test_criterion_3_finetune_without_the_base_model_fails_with_the_reason(tmp_path):
    res = _run(make(FakeApi()), "c3.finetune-mlx")
    assert not res.ok and "MATRIX_FINETUNE_BASE" in res.detail and "nada é baixado" in res.detail
    res = _run(make(FakeApi(), base=str(tmp_path / "nope")), "c3.finetune-mlx")
    assert not res.ok and "não é uma pasta" in res.detail


def test_criterion_6_clean_passes_and_each_planted_failure_fails():
    api = FakeApi()
    assert _run(make(api), "c6.egress-e-provedores").ok
    api = FakeApi()
    api.audit.append({"target": "api.openai.com"})
    res = _run(make(api), "c6.egress-e-provedores")
    assert not res.ok and "api.openai.com" in res.detail
    api = FakeApi()
    api.logs.append({"provider": "openai", "simulated": False})
    res = _run(make(api), "c6.egress-e-provedores")
    assert not res.ok and "openai" in res.detail
    api = FakeApi()
    api.logs.append({"provider": "ollama", "simulated": True})
    assert not _run(make(api), "c6.egress-e-provedores").ok
    api = FakeApi()
    api.logs = []
    res = _run(make(api), "c6.egress-e-provedores")
    assert not res.ok and "nenhuma chamada" in res.detail


def test_missing_credentials_fail_the_step_instead_of_skipping_it():
    ctx = make(FakeApi())
    ctx.email = None
    res = _run(ctx, "c6.egress-e-provedores")
    assert not res.ok and "MATRIX_EMAIL" in res.detail


def test_unknown_step_is_refused_and_report_lists_failures():
    with pytest.raises(SystemExit):
        vs.run_steps(make(FakeApi()), ["nope"], out=lambda _s: None)
    results = [vs.StepResult("a", "2", True, 1.0, "ok"), vs.StepResult("b", "3", False, 2.0, "porque")]
    text = vs.markdown(results, "proj")
    assert "FALHOU" in text and "1 de 2 passos OK" in text and "Falharam: b" in text


def _experiment(**over):
    meta = {"judge_kind": "llm", "simulated": False, "cells_failed": 0}
    exp = {"status": "done", "summary": {"m@v1": {"correctness": {"mean": 0.5}}, "_meta": meta}}
    exp.update(over)
    return {"experiment": exp}


def test_criterion_3_evaluation_must_be_done_real_judged_and_not_simulated():
    assert vs._judged(_experiment(), 1) == 0.5
    for bad, reason in (
        (_experiment(status="running"), "não terminou"),
        (_experiment(simulated=True), "simulada"),
        (_experiment(summary={"m@v1": {"correctness": {"mean": 1}}, "_meta": {"judge_kind": "heuristic"}}), "juiz LLM"),
        (_experiment(summary={"m@v1": {"correctness": {"mean": 1}}, "_meta": {"judge_kind": "llm", "cells_failed": 2}}), "falharam"),
        (_experiment(summary={"_meta": {"judge_kind": "llm"}}), "sem nota"),
    ):
        with pytest.raises(vs.StepFailed, match=reason):
            vs._judged(bad, 1)
