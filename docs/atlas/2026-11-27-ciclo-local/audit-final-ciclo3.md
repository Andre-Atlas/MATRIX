# Auditoria final Ciclo 3 (C9, AND-55) — 2026-12-17

Escopo: `origin/main..HEAD` no branch `feat/ciclo3-antigravity` (`db57e32`), cobrindo web (`apps/web`), SDK Python (`sdk/python`), CI (`.github/workflows/ci.yml`), infra/local (`Makefile`, `deploy/`, `scripts/`, `docs/local.md`) e vetores/server · Dimensões: segurança, testes, falhas silenciosas, performance

Resumo: 0 CRITICAL, 6 HIGH (todos confirmados), 1 MEDIUM refutado/fundido (`security-reviewer` — parte `check_skips` fundida no HIGH de CI `engines`/`server-s3`; parte `uv run` refutada), 4 LOW detalhados e confirmados (`security-reviewer`) + 1 LOW de ambiente reproduzido (`test_integrations.py` SIGSEGV) · Achados não detalhados na consolidação (contagens reportadas pelos auditores paralelos): `pr-test-analyzer` (+3 MEDIUM, 1 LOW inclui `test_integrations.py`), `silent-failure-hunter` (+6 MEDIUM, 2 LOW), `performance-optimizer` (+8 MEDIUM, 2 LOW) · Servidor (`server/`): consolidado em [audit-servidor.md](audit-servidor.md) (0 CRITICAL, todos os 10 HIGH fechados no `HEAD`; seguem abertos os resíduos MEDIUM/LOW lá catalogados).

---

## Resumo executivo

1. **Fechamento do servidor (`audit-servidor.md`):** os 10 achados `HIGH` levantados na auditoria C9a do servidor (`F-1`, `F-2`, `F-3`, `T-1`, `T-2`, `T-3`, `T-4`, `P-1`, `P-2`, `R-1`) estão fechados no `HEAD` (`db57e32`), incluindo os fechamentos finais em `0bb5ff3` (exports sob demanda em `server/src/matrix_server/gateway/__init__.py`, marcadores de recusa em `server/src/matrix_server/safety/evaluator.py` e passo a passo de host/compose em `docs/local.md`). Os testes de regressão `test_c9_high_fixes.py`, `test_c9_audit_fixes.py` e `test_check_skips.py` passaram (`36 passed in 6.44s`), `import matrix_server.auth` isolado passou (`AUTH_IMPORT_OK`), e o residual conhecido do servidor permanece listado como `MEDIUM`/`LOW` em [audit-servidor.md](audit-servidor.md).
2. **Ciclo completo (web, SDK, CI, infra):** após fusão de duplicatas e verificação adversarial no código e em execução local, restam **6 achados `HIGH` confirmados** que impedem sinal verde no Gate 2:
   - O **job `sdk` no CI falha deterministicamente** em `scripts/check_skips.py` porque `test_data_sets_live.py` pula por falta de `server/.venv`, bloqueando o job `e2e`.
   - Os **jobs `engines` e `server-s3` do CI permitem skips silenciosos** de Ollama, `lm-eval` e S3 passarem em `scripts/check_skips.py` (a hipótese de que `uv run` sem `--no-sync` desinstalava `--extra engines` foi **refutada** em teste empírico com `uv 0.13.5`).
   - A **UI do Gateway fabrica `p99`, `uptime` e `99.8% SLO`** quando o servidor real (`BaseProvider.to_dict()`) não envia esses campos, e **oculta o banner/selo simulado de `MockProvider`** quando `MATRIX_MOCK=0` e `logs` está vazio.
   - A suíte **`DataSetsClient` do SDK** cria um novo `httpx.Client` + `SSLContext` por arquivo sequencialmente em `pull()`/`download()` (quando há redirect S3) e usa timeout padrão de `10.0s` em `POST /_files/missing` e `POST /versions`, falhando em manifestos grandes.
   - Os fluxos **E2E A3 (`a3-flows.spec.ts` e `a3-a11y-shots.cjs`)** estão ausentes do CI e só exercitam `MATRIX_MOCK=1`.
   - **`sdk/python/tests/`** (MLOps, Sweeps, Tracking) usa apenas `MockTransport`, sem testes de contrato live contra `matrix_server` (mitigado apenas parcialmente no fluxo feliz de `scripts/run_e2e_reconciliation.py`).
3. **Verificações executadas nesta consolidação (`HEAD db57e32`):**
   - `server`: `uv run --no-sync pytest -q tests/test_c9_high_fixes.py tests/test_c9_audit_fixes.py tests/test_check_skips.py` → `36 passed in 6.44s`; `python -c "import matrix_server.auth"` → `AUTH_IMPORT_OK`.
   - `sdk/python`: `uv run --no-sync pytest -q tests/test_data_sets_live.py` → `8 passed in 2.33s` (com `server/.venv` presente); com `MATRIX_SERVER_DIR=/tmp/nonexistent-server-dir` → `8 skipped` e `scripts/check_skips.py` falhou (`exit 1`, `8` skips inesperados). Demais testes unitários excluindo `test_integrations.py` e `test_data_sets_live.py` → `119 passed in 8.57s`. Execução de `tests/test_integrations.py` no macOS Python 3.14.9 → `RC 139` (`Segmentation fault` em `xgboost/data.py:277`).
   - `apps/web`: `npx tsc --noEmit` → passou (`exit 0`); `npm run test` → `50 passed (50), 561 passed (561)`; `npm audit --omit=dev` → 2 vulnerabilidades (`postcss`/`next`).

---

## Tabela de fusão de duplicatas e verificação dos HIGHs

| ID | Auditores de origem | Tema consolidado | Severidade final | Status adversarial |
|---|---|---|---|---|
| C3-H1 | `pr-test-analyzer` (#1), `silent-failure-hunter` (#1) | Job `sdk` do CI falha em `check_skips.py` (`test_data_sets_live.py` sem `server/.venv`) + `pandas` transitivo | **HIGH** | Confirmado (reproduzido com `exit 1`) |
| C3-H2 | `pr-test-analyzer` (#3), `silent-failure-hunter` (#2), `security-reviewer` (MEDIUM) | Jobs `engines` e `server-s3` do CI permitem skip silencioso em `check_skips.py` (`--require-docker` não barra Ollama/`lm-eval`; `server-s3` sem `--strict-local`) | **HIGH** | Confirmado na parte `check_skips`/CI; parte `uv run` sem `--no-sync` **refutada** |
| C3-H3 | `silent-failure-hunter` (#3) | Gateway UI fabrica `p99`, `uptime` e `99.8% SLO` e omite banner simulado de `MockProvider` | **HIGH** | Confirmado por leitura cruzada UI ↔ `BaseProvider.to_dict()` |
| C3-H4 | `performance-optimizer` (#1) | `DataSetsClient`: `pull()`/`download()` recria `httpx.Client` e `SSLContext` por arquivo sequencialmente; `upload_version()` com timeout de `10s` em `POST /versions` | **HIGH** | Confirmado por leitura de `data_sets.py`, `_net.py` e `client.py` |
| C3-H5 | `pr-test-analyzer` (#2) | E2E A3 (`a3-flows.spec.ts` e `a3-a11y-shots.cjs`) fora do CI e restrito a `MATRIX_MOCK=1` | **HIGH** | Confirmado por leitura de `ci.yml`, `run_e2e_reconciliation.py` e specs |
| C3-H6 | `pr-test-analyzer` (#4) | `sdk/python/tests/` (MLOps, Sweeps, Tracking) usa apenas `MockTransport`, sem testes de contrato live contra `matrix_server` | **HIGH** | Confirmado em `sdk/python/tests/` (ressalva: fluxo básico existe em `run_e2e_reconciliation.py`) |

---

## Achados

### HIGH — C3-H1: Job `sdk` do CI falha em `check_skips.py` por `test_data_sets_live.py` sem virtualenv do servidor (e `pandas` transitivo em `pyproject.toml`)
Dimensões: testes, falhas silenciosas · Status: confirmado (reproduzido)
Evidência:
- `.github/workflows/ci.yml:113-128`: o job `sdk` roda `uv sync --frozen` apenas em `sdk/python` (sem sincronizar `server/`) e em seguida executa `uv run pytest -q -rxXs` e `python3 ../../scripts/check_skips.py "$RUNNER_TEMP/pytest-sdk.out"`.
- `sdk/python/tests/test_data_sets_live.py:27-32`: `SERVER_PYTHON = SERVER_DIR / ".venv" / "bin" / "python"` e `pytestmark = pytest.mark.skipif(not SERVER_PYTHON.exists(), reason="matrix-server virtualenv not found")`.
- `scripts/check_skips.py:32-49`: `("tests/test_data_sets_live.py", "matrix-server virtualenv not found")` não faz parte de `ALLOWED`.
- Reprodução no `HEAD`: `MATRIX_SERVER_DIR=/tmp/nonexistent-server-dir uv run --no-sync pytest -q -rxXs tests/test_data_sets_live.py` gera `8 skipped` (`matrix-server virtualenv not found`) e `python3 ../../scripts/check_skips.py` falha com código `1` (`skips permitidos: 0; inesperados: 8`). Com `server/.venv` existente localmente, os 8 testes passam (`8 passed in 2.33s`).
- Dependência transitiva: `sdk/python/tests/test_evaluation.py:143,238` usa `pd = pytest.importorskip("pandas")`, mas `pandas` não está declarado em `sdk/python/pyproject.toml:6-33`, chegando apenas como dependência transitiva de `shap` (`sdk/python/uv.lock:1523`).
Impacto: o job `sdk` falha em todo push/PR no GitHub Actions e bloqueia o job `e2e` (`.github/workflows/ci.yml:147`), além de nunca validar o contrato live L7 (`data-sets`) no job `sdk`. Se `shap` deixar de puxar `pandas`, `test_evaluation.py` também pulará e quebrará `check_skips.py`.
Correção sugerida: sincronizar `server/` no job `sdk` (`(cd ../server && uv sync --frozen --no-dev)` ou manter esse grupo apenas em step com `server/.venv`) para executar `test_data_sets_live.py` de verdade no CI, e declarar `pandas` (e `numpy`) explicitamente em `[dependency-groups] dev` de `sdk/python/pyproject.toml`.

### HIGH — C3-H2: Jobs `engines` e `server-s3` do CI permitem skip silencioso de Ollama, `lm-eval` e S3 em `check_skips.py`
Dimensões: testes, falhas silenciosas, segurança · Status: confirmado (parte de `uv run` sem `--no-sync` **refutada**)
Evidência:
- **Refutado na verificação adversarial:** o `security-reviewer` apontou que `.github/workflows/ci.yml:242` (`engines`) e `Makefile:53` (`worker-host`) usam `uv run` sem `--no-sync`, o que desinstalaria `--extra engines`. Teste empírico com `uv 0.13.5` após `uv sync --frozen --extra ext` mostrou que `uv run --frozen` usa `--inexact` por padrão e **preserva** extras instalados (`OK_FROZEN`), enquanto `uv sync --frozen --dry-run` (sem `--extra`) é quem remove extras. Ressalva operacional: rodar `make worker-host` sem ter executado `uv sync --frozen --extra engines --extra vectors-engines` antes não instalará os extras.
- **Confirmado (job `engines`):** `.github/workflows/ci.yml:203-247` roda apenas em `workflow_dispatch` e valida a saída do pytest com `python3 ../scripts/check_skips.py --require-docker "$RUNNER_TEMP/pytest-engines.out"` (`.github/workflows/ci.yml:247`). Em `scripts/check_skips.py:26-49,66-67`, `--require-docker` remove apenas `DOCKER_SKIPS` de `ALLOWED`, deixando liberados todos os skips de Ollama e `lm-eval`:
  - `("tests/test_sandboxes_inspect.py", "Ollama not available")` (`scripts/check_skips.py:38`)
  - `("tests/test_benchmarks_real_ollama.py", "Ollama not available")` (`scripts/check_skips.py:40`)
  - `("tests/test_benchmarks_real_engines.py", "lm-eval is not installed (uv sync --extra engines)")` (`scripts/check_skips.py:42`)
  - `("tests/test_benchmarks_real_ollama.py", "lm-eval is not installed (uv sync --extra engines)")` (`scripts/check_skips.py:43`)
  - `("tests/test_benchmarks_real_ollama.py", "Ollama model not available")` (`scripts/check_skips.py:44`)
  - `("tests/test_safety_real_ollama.py", "Ollama not available")` (`scripts/check_skips.py:47`)
- **Confirmado (job `server-s3`):** `.github/workflows/ci.yml:71-111` (condicionado a `workflow_dispatch` ou label `ci-s3`) executa `python3 ../scripts/check_skips.py "$RUNNER_TEMP/pytest-s3.out"` (`.github/workflows/ci.yml:111`), sem `--strict-local` nem flag equivalente, mantendo `("tests/test_artifacts.py", "MATRIX_TEST_S3_ENDPOINT not set")` permitido em `scripts/check_skips.py:34` (embora `MATRIX_TEST_S3_ENDPOINT` hoje esteja definido em `.github/workflows/ci.yml:95`).
Impacto: os jobs dedicados a provar motores reais (`lm-eval`, Ollama, Inspect) e S3 real (RustFS) no CI podem passar verdes com `exit 0` mesmo se todos os testes reais pularem por falha de serviço, modelo ausente ou falta de dependência/variável.
Correção sugerida: adicionar `--require-engines` (ou `--strict-local` com validação dedicada) em `scripts/check_skips.py` para rejeitar qualquer skip de Ollama, modelo ausente e `lm-eval` no job `engines`, aplicar `--strict-local` (ou `--require-s3`) no job `server-s3`, e passar `--extra engines --extra vectors-engines` (ou checagem prévia) em `Makefile:52-53`.

### HIGH — C3-H3: Gateway UI fabrica `p99`, `uptime` e `99.8% SLO` e omite selo simulado de `MockProvider` com payload real do servidor
Dimensões: falhas silenciosas · Status: confirmado
Evidência:
- `server/src/matrix_server/gateway/router.py:308-319` (`BaseProvider.to_dict()`): `GET /api/v1/gateway/providers` retorna apenas `name`, `circuit_breaker`, `failure_count`, `failure_threshold`, `avg_latency_ms`, `total_requests`, `models`, `simulated`, `supports_stream` e `supports_embeddings`. O servidor **não** envia `provider`, `latency_p50_ms`, `latency_p99_ms` nem `uptime_percentage`.
- `apps/web/src/components/gateway/provider-circuit-board.tsx:65-67,135-150`: sem esses campos, o card sempre fabrica `p50Ms = p.latency_p50_ms ?? p.avg_latency_ms ?? 150`, `p99Ms = p.latency_p99_ms ?? Math.round((p.avg_latency_ms ?? 150) * 2.5)` e `uptime = p.uptime_percentage ?? (circuit.key === "open" ? 94.1 : circuit.key === "half_open" ? 98.5 : 99.98)`, exibindo valores sintéticos como `p99 Latência` e `Disponibilidade`.
- `apps/web/src/components/gateway/gateway-metrics.tsx:16,127`: fallback `Math.round(stats.avg_latency_ms * 2.5)` na linha 16 quando `latency_p99_ms` está ausente e texto fixo `99.8% SLO` na linha 127 (ao lado de `Cache: <15ms` na linha 126), sem cálculo real sobre erros/latência.
- `apps/web/src/components/gateway/gateway-dashboard.tsx:46-55,87-107`: `showSimulatedBanner` verifica `providers.some((p) => p.provider?.toLowerCase() === "mock")`, ignorando `p.simulated === true` e `p.name.toLowerCase() === "mock"`. Como `MockProvider.to_dict()` (`server/src/matrix_server/gateway/router.py:309,316,347,352`) envia `name: "mock"` e `simulated: true` sem `provider`, em `MATRIX_MOCK=0` com `logs` vazio `showSimulatedBanner` resulta `false`; se outro provedor (ex.: `ollama`) também estiver registrado, `hasLiveProvider` fica `true` e exibe o banner verde `"AI Gateway connected to configured live provider(s)."` ocultando `MockProvider`. Além disso, `provider-circuit-board.tsx:93` verifica apenas `(p.provider ?? p.name).toLowerCase() === "mock"`, ignorando `p.simulated === true` para outros provedores simulados.
Impacto: operadores recebem métricas inventadas de `p99`, disponibilidade e `99.8% SLO` como se fossem dados reais de produção e não veem aviso de simulação quando `MockProvider` está ativo sem logs recentes.
Correção sugerida: remover os valores fabricados em `provider-circuit-board.tsx` e `gateway-metrics.tsx` (mostrar `—` ou ocultar métricas não fornecidas pelo backend, e remover `99.8% SLO` estático) e atualizar `gateway-dashboard.tsx:46-55` e `provider-circuit-board.tsx:93` para detectar simulação via `p.simulated === true || (p.provider ?? p.name).toLowerCase() === "mock"`, cobrindo o payload exato de `BaseProvider.to_dict()` em `gateway/page.test.tsx`.

### HIGH — C3-H4: `DataSetsClient.pull()`/`download()` recria `httpx.Client` e `SSLContext` por arquivo sequencialmente, e `upload_version()` usa timeout de `10s` no `POST /versions`
Dimensões: performance · Status: confirmado
Evidência:
- `sdk/python/src/matrix_sdk/data_sets.py:287-296`: `pull()` percorre `for entry in self.list_files(name, version):` e chama `self.download(...)` sequencialmente para cada arquivo.
- `sdk/python/src/matrix_sdk/data_sets.py:270-274` e `sdk/python/src/matrix_sdk/_net.py:79-85`: quando o servidor retorna redirect presigned (backend S3/RustFS), `download()` executa `with httpx.Client(**client_kwargs()) as external:` por arquivo; `client_kwargs()` chama `httpx.create_ssl_context(trust_env=True)` e `proxy_mounts(verify=verify)` a cada arquivo, impedindo reuso de conexões TCP/TLS e recarregando a cadeia CA a cada transferência.
- `sdk/python/src/matrix_sdk/data_sets.py:207,218` vs `33,235,253` e `sdk/python/src/matrix_sdk/client.py:55`: `MatrixClient` usa `timeout=10.0` por padrão; `_upload_blob` (linha 235) e `download` (linha 253) aplicam `_TRANSFER_TIMEOUT` (`30s` connect, `600s` read/write), mas `POST /api/v1/data-sets/_files/missing` (linha 207) e `POST /api/v1/data-sets/{name}/versions` (linha 218) não passam `timeout=`, herdando o limite de `10.0s`. Em manifestos grandes, o próprio servidor leva ~7s + ~5,2s de espera de trava (achado `R-3` em [audit-servidor.md](audit-servidor.md)), levando o cliente a estourar `ReadTimeout` após o upload dos blobs (inclusive `test_data_sets_live.py:124` precisou usar `timeout=30.0`).
Impacto: downloads via `pull()` sobre S3 degradam severamente por falta de pooling TLS/SSL e execução serial; `upload_version()` em manifestos grandes falha por timeout de 10s no commit da versão.
Correção sugerida: reutilizar um único `httpx.Client` (e `SSLContext`) compartilhado em `pull()` para redirects externos, adicionar concorrência limitada (ex.: `ThreadPoolExecutor` com `max_workers` configurável) e passar `timeout=_TRANSFER_TIMEOUT` em `POST /_files/missing` e `POST /versions` em `upload_version()`.

### HIGH — C3-H5: E2E A3 (`a3-flows.spec.ts` e `a3-a11y-shots.cjs`) não roda no CI e cobre apenas `MATRIX_MOCK=1`
Dimensões: testes · Status: confirmado
Evidência:
- `.github/workflows/ci.yml:129-201`: o job `web` executa apenas `tsc --noEmit`, `npm run test` (Vitest) e `npm run build`; o job `e2e` executa apenas `scripts/run_e2e_reconciliation.py`, que (`scripts/run_e2e_reconciliation.py:239`) chama apenas `npx playwright test e2e/reconciliation.spec.ts --trace off`.
- Busca em `.github/`, `Makefile`, `scripts/` e `apps/web/package.json` retorna zero referências a `a3-flows.spec.ts` e `a3-a11y-shots.cjs`.
- `apps/web/e2e/a3-flows.spec.ts:8-42` e `apps/web/e2e/a3-a11y-shots.cjs:1,76-116`: ambos autenticam com `demo@example.com` / `demo-password-123` (`apps/web/src/lib/mock-auth.ts`) e verificam exclusivamente fixtures estáticas do mock (`Support Copilot`, `Mock gateway streaming response.`, `support-corpus`, `train/shard-000.jsonl`, `Llama-3.1-8B-Instruct`).
Impacto: regressões nas telas A3 (`/gateway` chaves virtuais `mxv_` + SSE, `/data-sets`, `/vectors`, `/benchmarks`, `/sandboxes`, `/safety`) não são detectadas no CI, e incompatibilidades reais com a API do servidor (como C3-H3) escapam da validação E2E.
Correção sugerida: incluir `e2e/a3-flows.spec.ts` no CI (em modo mock para smoke visual/a11y) e estender `scripts/run_e2e_reconciliation.py` + `e2e/reconciliation.spec.ts` para exercitar fluxos A3 contra `matrix-api` real (`MATRIX_MOCK=0`).

### HIGH — C3-H6: `sdk/python/tests/` (MLOps, Sweeps, Tracking) usa apenas `MockTransport`, sem testes de contrato live contra `matrix_server`
Dimensões: testes · Status: confirmado (com cobertura parcial de fluxo básico em `scripts/run_e2e_reconciliation.py`)
Evidência:
- Em `sdk/python/tests/`: `test_mlops_sdk.py:17-22,383`, `test_sweeps_sdk.py:107,168,192,225`, `test_tracking.py` (via `conftest.py:77`), `test_registry_sdk.py:24`, `test_sota_sdk.py:24` e `test_sdk.py:134` utilizam exclusivamente `httpx.MockTransport`.
- Apenas `sdk/python/tests/test_data_sets_live.py` sobe `uvicorn matrix_server.app:create_app` (cobrindo L7 `data_sets` e uma única chamada `start_run` para lineage na linha 309 — e hoje falha no CI por C3-H1).
- Ressalva de proteção parcial fora de `sdk/python/tests/`: `scripts/run_e2e_reconciliation.py:166-225` (rodado no job `e2e` do CI) executa contra `matrix-api` + `matrix-worker` reais um fluxo básico de `start_run`, `sweep` + `agent` (random), `registry.log_model` e `benchmarks.run`. Porém não cobre `client.mlops`, `sweeps` com `poll_paused`/pruning/`should_stop()`, erros/conflitos de `tracking` nem webhooks/estágios de `registry`.
Impacto: quebras de contrato HTTP, validação ou schema entre `matrix_sdk` e `matrix_server` em MLOps, Sweeps e Tracking passam despercebidas pela suíte do SDK.
Correção sugerida: extrair uma fixture `live` compartilhada (como em `test_data_sets_live.py`) e adicionar testes de contrato live em `sdk/python/tests/` para `tracking`, `sweeps` (incluindo `poll_paused` e pruning) e `mlops`.

---

### LOW — C3-L1: Segmentos `.` e `..` não são rejeitados em `data-sets/[name]` e `datasets/[datasetId]` antes de `new URL()`
Dimensões: segurança · Status: confirmado (`security-reviewer`)
Evidência: `apps/web/src/app/(app)/data-sets/[name]/page.tsx:26-31` (`safeDecode` seguido de `encodeURIComponent(decodedName)` ainda preserva `"."` e `".."`), `apps/web/src/app/(app)/datasets/[datasetId]/page.tsx:9-14` (`encodeURIComponent("..") === ".."`), e `apps/web/src/lib/api.ts:88` (`new URL(`${base()}${path}`)` normaliza `/api/v1/data-sets/..` para `/api/v1/data-sets/`).
Impacto: path traversal de segmento na URL interna de chamada SSR contra a API (ex.: `/datasets/../branches`).
Correção sugerida: validar e rejeitar `decodedName` / `datasetId` iguais a `.` ou `..` (ou contendo `/`) retornando `notFound()`.

### LOW — C3-L2: `apps/web/Dockerfile` executa processo Node como `root` (sem `USER`)
Dimensões: segurança, produção · Status: confirmado (`security-reviewer`; sobreposição com `P-13` em [audit-servidor.md](audit-servidor.md))
Evidência: `apps/web/Dockerfile:12-19` copia artefatos no estágio `run` (`node:22-alpine`) e executa `CMD ["node", "server.js"]` sem instrução `USER node`.
Impacto: superfície elevada em caso de comprometimento do processo Next.js no contêiner.
Correção sugerida: ajustar permissões de `/app` e adicionar `USER node` antes de `CMD` em `apps/web/Dockerfile`.

### LOW — C3-L3: `npm audit` reporta vulnerabilidades em `postcss` (via `next`) e pacotes de dev (`vitest`/`tinypool`/`esbuild`)
Dimensões: segurança · Status: confirmado (`security-reviewer`; reproduzido)
Evidência: `apps/web/package.json:15,28` (`"next": "15.5.29"`, `"postcss": "8.4.49"`); `npm audit --omit=dev` em `apps/web` reporta 2 vulnerabilidades (`postcss <=8.5.22`, high/moderate via `next`, correção sugerida `next@16.5.3` breaking); `npm audit` completo reporta 8 vulnerabilidades incluindo `vitest`/`tinypool`/`esbuild` (devDependencies).
Impacto: `postcss` atua em tempo de build sobre CSS local do repositório (risco operacional reduzido em runtime).
Correção sugerida: planejar atualização de `next` (e `vitest` em dev) fora do patch emergencial.

### LOW — C3-L4: `mock-auth.ts` `ADMIN_DATA` não exige papel `admin` em `/api/v1/gateway/keys`
Dimensões: segurança · Status: confirmado (`security-reviewer`)
Evidência: `apps/web/src/lib/mock-auth.ts:270,285-287` define `ADMIN_DATA = /^\/api\/v1\/(rules|online-evals)(\/|$)|^\/api\/v1\/prompts\/.*\/labels/` e libera `GET` para `viewer` e mutações fora de `ADMIN_DATA` para `member`. No servidor real (`server/src/matrix_server/api/gateway.py:377-435`), `GET`, `POST` e `DELETE /api/v1/gateway/keys` exigem `AdminAuth` (`Role.ADMIN`).
Impacto: divergência de autorização apenas no modo `MATRIX_MOCK=1`.
Correção sugerida: incluir `/api/v1/gateway/keys` no controle de `admin` (inclusive `GET`) em `apps/web/src/lib/mock-auth.ts`.

### LOW — C3-L5: `sdk/python/tests/test_integrations.py` sofre `Segmentation fault` no macOS Python 3.14.9
Dimensões: testes · Status: confirmado (reproduzido)
Evidência: `uv run --no-sync pytest -q tests/test_integrations.py` em `sdk/python` (macOS, CPython 3.14.9) abortou com `RC: 139` (`Fatal Python error: Segmentation fault` em `xgboost/data.py:277` `_from_numpy_array`, chamado a partir de `xgboost/core.py:825`). Demais 119 testes unitários sem `test_integrations.py` passaram em `8.57s`.
Impacto: bloqueia execução local completa da suíte do SDK em macOS Python 3.14.9 (compatibilidade nativa `xgboost`/`libomp`).
Correção sugerida: isolar/investigar conflito `xgboost` + `libomp` (ou pin/compatibilidade no macOS Python 3.14) e documentar workaround se aplicável.

---

## Achados não detalhados na consolidação (contagens brutas dos auditores)

Além dos 6 `HIGH` consolidados e verificados acima e dos 4 `LOW` de `security-reviewer` + `C3-L5`, os auditores paralelos reportaram as seguintes contagens adicionais de `MEDIUM` e `LOW` cujas listas detalhadas não acompanharam o resumo consolidado (e portanto não são inventadas aqui):
- `pr-test-analyzer`: 3 `MEDIUM`, 1 `LOW` (inclui `C3-L5` `test_integrations.py` no macOS Python 3.14.9).
- `silent-failure-hunter`: 6 `MEDIUM`, 2 `LOW`.
- `performance-optimizer`: 8 `MEDIUM`, 2 `LOW`.
- Servidor (`server/`): 33 `MEDIUM` e 30 `LOW` seguem registrados em [audit-servidor.md](audit-servidor.md) (já deduzidos os fechamentos de `0bb5ff3` sobre T-1, F-2 e P-2).

---

## Backlog

Priorizado para fechamento antes do Gate 2 por severidade e, dentro dela, menor esforço:

- fix · small — C3-H1: sincronizar `server/` no job `sdk` do CI para rodar `test_data_sets_live.py` sem quebrar `check_skips.py`, e declarar `pandas`/`numpy` em `sdk/python/pyproject.toml` (HIGH, confirmado)
- fix · small — C3-H2: adicionar `--require-engines` (e `--strict-local`/`--require-s3` em `server-s3`) em `scripts/check_skips.py` e `.github/workflows/ci.yml` para impedir skips silenciosos de Ollama, `lm-eval` e S3 (HIGH, confirmado)
- fix · small — C3-H3: remover fabricação de `p99`, `uptime` e `99.8% SLO` em `provider-circuit-board.tsx`/`gateway-metrics.tsx` e detectar `MockProvider` por `simulated === true || name === "mock"` em `gateway-dashboard.tsx` (HIGH, confirmado)
- fix · small — C3-H4: reutilizar `httpx.Client` e `SSLContext` (com paralelismo limitado) em `DataSetsClient.pull()`/`download()` e aplicar `_TRANSFER_TIMEOUT` em `POST /_files/missing` e `POST /versions` em `upload_version()` (HIGH, confirmado)
- fix · standard — C3-H5: integrar `e2e/a3-flows.spec.ts` no CI e estender `scripts/run_e2e_reconciliation.py` para cobrir fluxos A3 em `MATRIX_MOCK=0` (HIGH, confirmado)
- fix · standard — C3-H6: adicionar testes de contrato live contra `matrix_server` em `sdk/python/tests/` para MLOps, Sweeps e Tracking (HIGH, confirmado)
- fix · small — C3-L1: rejeitar `.` e `..` em `apps/web/src/app/(app)/data-sets/[name]/page.tsx` e `datasets/[datasetId]/page.tsx` antes de `new URL()` (LOW, confirmado)
- fix · small — C3-L4: exigir papel `admin` em `/api/v1/gateway/keys` no `apps/web/src/lib/mock-auth.ts` (LOW, confirmado)
- fix · small — C3-L2: adicionar usuário não-root (`USER node`) em `apps/web/Dockerfile` (LOW, confirmado; sobreposição com P-13)
- fix · small — C3-L5: investigar/mitigar crash SIGSEGV de `xgboost` em `sdk/python/tests/test_integrations.py` no macOS Python 3.14.9 (LOW, confirmado)
- fix · standard — C3-L3: atualizar `next` e dependências de `apps/web/package.json` para fechar alertas de `npm audit` (LOW, confirmado)

## Revisão dos 6 HIGH (2026-12-17, sobre `5ceed0e`)

Executado no Mac: servidor 1524 passed, 719 skipped (sem PostgreSQL, ClickHouse, S3 e Docker) e ruff limpo; SDK 129 passed sem `test_integrations.py`, `check_skips --strict-local` sem inesperados; web `tsc`, 561 testes, build, fluxo E2E A3 e axe (mock) passaram.

- CI: o job `server` falhava em 2 testes de `test_benchmarks_api.py` porque o CI não instala `lm-eval`. Corrigidos e verificados com e sem o pacote.
- `test_integrations.py` no macOS com Python 3.14: os testes de treino real de LightGBM e XGBoost causam segfault, ou travam a suíte inteira do SDK. No Linux do CI o job `sdk` passa. LOW, aberto.
- H3: `Cache: <15ms` segue fixo em `gateway-metrics.tsx`, e a correção não trouxe teste web novo.
- O job `engines` (manual) não foi executado.
- O PR #3 foi aberto antes do Gate 2.
