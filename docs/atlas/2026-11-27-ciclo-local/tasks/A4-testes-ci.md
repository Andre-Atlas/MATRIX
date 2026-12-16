# A4 — L11 testes e CI

Linear: AND-54 · nível **C3** · Antigravity: `pro` · Depende de AND-53 (A3). Leia [divisao.md](../divisao.md), [plan.md](../plan.md) (L11), `docs/atlas/2026-11-17-reconciliacao/tasks/T11-ci-compose-e2e.md` e `audit-final.md`. Branch: `feat/ciclo3-antigravity`.

## Fazer
1. Lacunas de teste de T5 a T8 do `audit-final.md`: SDK sem `MockTransport` escondendo bugs (`log_uniform`/`uniform` rejeitados pelo servidor; `_sweep_metric_key` nunca preenchido); `test_rbac.py` cobrindo `GET` admin-only de webhooks e os prefixos `sweeps`, `models`, `lineage`; downgrade da migração em PostgreSQL real.
2. `.github/workflows/ci.yml`: Docker obrigatório no job do servidor; `scripts/check_skips.py` com o motivo "Docker daemon not available" e a rota local do S3 em `ALLOWED`; job `sdk` próprio; jobs pesados (motores reais, Ollama) só por `workflow_dispatch`.
3. Vitest e Playwright (`--trace off`) das telas novas de A3; e2e: runs → sweep → registry → promoção, e o fluxo com selo "simulado".
4. No Mac, confira OrbStack/LinuxKit (sandboxes Docker endurecidos) e anote diferenças no `docs/local.md`.

## Pronto quando
CI verde no branch (`gh api repos/Andre-Atlas/matrix/commits/<sha>/check-runs`); `python3 scripts/check_compose.py` ok; e2e verde localmente; nenhum teste pulado sem motivo; commits por caminho e push.
