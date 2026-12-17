# A4 — L11 testes e CI

Linear: AND-54 · nível **C3** · Antigravity: `pro` · Depende de AND-53 (A3). Leia [divisao.md](../divisao.md), [plan.md](../plan.md) (L11), `docs/atlas/2026-11-17-reconciliacao/tasks/T11-ci-compose-e2e.md` e `audit-final.md`. Branch: `feat/ciclo3-antigravity`.

## Fazer
1. Lacunas de teste de T5 a T8 do `audit-final.md`: SDK sem `MockTransport` escondendo bugs (`log_uniform`/`uniform` rejeitados pelo servidor; `_sweep_metric_key` nunca preenchido); `test_rbac.py` cobrindo `GET` admin-only de webhooks e os prefixos `sweeps`, `models`, `lineage`; downgrade da migração em PostgreSQL real.
2. `.github/workflows/ci.yml`: Docker obrigatório no job do servidor; `scripts/check_skips.py` com o motivo "Docker daemon not available" e a rota local do S3 em `ALLOWED`; job `sdk` próprio; jobs pesados (motores reais, Ollama) só por `workflow_dispatch`.
3. Vitest e Playwright (`--trace off`) das telas novas de A3; e2e: runs → sweep → registry → promoção, e o fluxo com selo "simulado".
4. No Mac, confira OrbStack/LinuxKit (sandboxes Docker endurecidos) e anote diferenças no `docs/local.md`.

## Pronto quando
CI verde no branch (`gh api repos/Andre-Atlas/matrix/commits/<sha>/check-runs`); `python3 scripts/check_compose.py` ok; e2e verde localmente; nenhum teste pulado sem motivo; commits por caminho e push.

## Acréscimos das revisões C5 e C6 (2026-12-17)
1. **CI e motores reais:** os testes de `tests/test_benchmarks_real_engines.py` pulam inteiros sem o extra. Crie um job `engines` só por `workflow_dispatch` com `uv sync --frozen --extra engines` e o Ollama (`docker compose --profile llm`), e nele rode `tests/test_benchmarks_real_*.py` e `tests/test_sandboxes_inspect.py`. O job comum continua sem o extra; `scripts/check_skips.py` já aceita "Ollama not available" para esses arquivos.
2. **Imagem do Inspect:** `make sandbox-image` constrói `matrix-sandbox-inspect:0.3.293` (atrás de proxy: `SANDBOX_BUILD_CA=...`). O job pesado precisa construí-la antes dos testes reais de sandbox. `inspect-ai` **não** entra no extra `engines`: ele só roda dentro dessa imagem.
3. **Worker no compose e sandbox (decisão do usuário):** o serviço `worker` de `deploy/compose.yaml` não tem o socket do Docker nem `MATRIX_SANDBOX_IMAGES` com a imagem do Inspect, então o backend `inspect` responde `sandbox_unavailable` dentro do compose. Montar `/var/run/docker.sock` no worker equivale a dar root do host a ele; não faça isso sem o usuário aprovar. Opção recomendada: rodar o worker no host (`cd server && uv run matrix-worker`, com `MATRIX_SANDBOX_IMAGES` apontando para a imagem do Inspect) quando se quiser sandbox real, e documentar isso em `docs/local.md`. Se o usuário preferir o compose, use um serviço separado `sandbox-runner` (perfil `sandbox`) que é o único com o socket.
