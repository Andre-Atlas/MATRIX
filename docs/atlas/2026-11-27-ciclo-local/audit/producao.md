# Auditoria de produção (C9a, ciclo 3, AND-55)

Dimensão: prontidão para rodar de verdade em produção local ("tudo local", sem deploy pago).
Base: branch `ccr-9443eae6-fk5867`, HEAD `7d70e8c`. Servidor em `server/`. Nenhum código de produção, teste ou commit foi alterado; só este relatório foi escrito.

## Como foi verificado

- Banco descartável `matrix_c9_prod` (criado e apagado por mim): `alembic upgrade head` do zero, 0009 para 0010 com dados semeados, ciclo downgrade/upgrade, `alembic check`, comparação modelos x esquema com `compare_metadata`.
- App real (`matrix-api` + `matrix-worker`) em uvicorn contra esse banco, com o Ollama de verdade (`http://127.0.0.1:11434`) e a imagem `matrix-sandbox-inspect:0.3.293` já presente. Chamadas reais a gateway (JSON, SSE, cancelamento), safety, benchmarks (lm-eval) e sandbox Inspect.
- Imagem do servidor (`server/Dockerfile`) construída de uma cópia em scratchpad (só com o CA do proxy do ambiente injetado como secret) e a stack `api` + `worker` + `postgres` + `clickhouse` do `deploy/compose.yaml` subida num projeto compose próprio (`matrix-c9prod`, volumes próprios), derrubada e removida no fim. O serviço `web` não foi construído (fora do escopo servidor; não verificado).
- Nada de `matrix_test_c` foi alterado: usei-o só para rodar dois arquivos de teste de benchmark (P-1). Não parei nem removi `matrix-ollama-dev`.
- Restos: apaguei por engano o arquivo `probe.py` do scratchpad compartilhado (um glob `probe*.py` pegou o de outro agente). Era descartável, mas fica o aviso.

## O que está correto (verificado)

- Migração 0010: do zero até `0010` em 1,5 s; de 0009 com dados, converte os dados como o contrato L6/L4 descreve (`passed` com 0 sondagem vira `not_evaluated`, linhas antigas viram `simulated=true` com mensagem legada, chaves `null` removidas de `sandbox_policy`); upgrade repetido é no-op; downgrade avisa o que descarta (`downgrade 0010 -> 0009 discards: data_sets=1, mlops_artifact_lineage (data_set_version edges)=1, safety_scans (L6 columns)=2`); ciclo upgrade/downgrade/upgrade/upgrade sem erro. `alembic check`: `No new upgrade operations detected`; `compare_metadata` sem diferenças (tipos incluídos).
- Contratos L2, L3, L4 e L6 batem com o OpenAPI e com as respostas reais: todas as rotas existem; campos do scan, do achado, de `engine_info`, de `details` do benchmark, de `/benchmarks/engines`, chaves virtuais (`mxv_`, 401 em rotas fora da inferência, 403 para chave de API, 404 com projeto diferente), SSE (`text/event-stream`, `x-accel-buffering: no`, chunk final com `usage` e `[DONE]`), cancelamento de stream gravado como `CANCELLED`/499, `x-matrix-warnings`, validação de `sandbox_policy` (`null`, `network_mode`, `mounts`, ReDoS) e limites de safety. Selo `simulated` é preservado em cache HIT do mock.
- Motores reais funcionam ponta a ponta quando configurados: gateway com `qwen2.5:0.5b`, embeddings 384d, safety (2 sondagens, `simulated=false`), benchmark gsm8k real (`engine=lm_eval`, `require_real=true`), sandbox Inspect (`status=completed`, `engine_info.executed=true`, `pass_rate=1.0`).
- Imagem do Inspect: o digest fixado em `deploy/sandbox-inspect/Dockerfile` bate com o `python:3.12-slim` local; roda com `--network none --read-only --user 65534:65534` e importa `inspect_ai 0.3.293`, `openai`, `regex`.
- Compose (`api` + `worker` + bancos): `docker compose config` ok, `alembic upgrade head` roda no contêiner (0001 a 0010 em ~12 s), usuário `matrix` (uid 10001) escreve em `/app/artifacts`, healthcheck passa, `matrix-admin create-user/create-project` funcionam como no README, worker sobe depois da API saudável. `scripts/check_compose.py` retorna `compose OK`.
- Nada exige serviço pago ou externo: sem chave, `gpt-4o` responde 503 `provider_not_configured` (fail-closed), webhooks sem `MATRIX_SECRET_KEY` respondem 503 com mensagem clara, ClickHouse indisponível derruba o start (falha rápida, o `restart` do compose repete).

## Resumo por severidade

| Severidade | Quantidade | IDs |
|---|---|---|
| CRITICAL | 0 | |
| HIGH | 2 | P-1, P-2 |
| MEDIUM | 5 | P-3, P-4, P-5, P-6, P-7 |
| LOW | 8 | P-8 a P-15 |
| Não verificado | 2 | N-1, N-2 |

---

## HIGH

### P-1. `make verify-local` termina em FAIL por desenho: o `uv sync` exato remove o lm-eval

- Severidade: HIGH
- Onde: `Makefile:61-62`, `scripts/verify_local.py:246-253` e `:475`, `scripts/check_skips.py:22-40`, `server/tests/test_benchmarks_real_engines.py:39`, `server/tests/test_benchmarks_real_ollama.py:60-61`, `docs/local.md` §2.5 e README ("roda a suíte completa sem skips").
- Descrição: o alvo faz `uv sync --frozen --extra vectors-engines` (sync exato) e depois `uv run --frozen --extra vectors-engines pytest`. O extra `engines` (lm-eval) nunca é pedido, então o sync o remove (ou nunca o instala numa máquina nova). Os testes dos motores reais de benchmark pulam com "lm-eval is not installed (uv sync --extra engines)", motivo que NÃO está em `ALLOWED` nem em `STRICT_LOCAL_ALLOWED` de `check_skips.py`, e o passo "zero skips inesperados" reprova.
- Cenário: operador roda `make verify-local` exatamente como o README manda e obtém FAIL (e, na máquina que já tinha lm-eval, ele é desinstalado do `.venv` do servidor, o que também desliga o benchmark real no `make dev-api`).
- Evidência (não alterei o `.venv`; usei `--dry-run` e simulei a ausência do pacote):
  ```
  $ cd server && uv sync --frozen --extra vectors-engines --dry-run
  Would uninstall 51 packages
   - lm-eval==0.4.13
   ...
  $ PYTHONPATH=<plugin que faz find_spec("lm_eval") devolver None> pytest -p nolmeval \
      tests/test_benchmarks_real_engines.py tests/test_benchmarks_real_ollama.py -q -rxXs
  1 passed, 42 skipped
  $ python3 scripts/check_skips.py --strict-local saida.txt
  FAIL  skip/xfail/xpass inesperado: SKIPPED [11] tests/test_benchmarks_real_engines.py:432: lm-eval is not installed (uv sync --extra engines)
  skips permitidos: 0; inesperados: 15        (rc=1)
  ```
  (O passo `--extra engines` aparece só na mensagem do skip; o Makefile e o `verify_local.py` não o usam.)
- Correção sugerida: `make verify-local` e `_ensure_extras` devem usar `--extra engines --extra vectors-engines` (sync e run), e `_ensure_extras` deve checar também `lm_eval` via `find_spec`. Documentar `uv sync --extra engines` no README para quem roda a API no host.

### P-2. A stack do compose não executa nenhum dos três motores que dependem de pacote ou de Docker; README e `docs/local.md` sugerem que sim

- Severidade: HIGH
- Onde: `server/Dockerfile` (`uv sync --frozen --no-dev`, sem extras, sem CLI do Docker), `deploy/compose.yaml:80-143` (api/worker sem `/var/run/docker.sock`), README "Modelos locais" ("Os motores reais (benchmarks, sandboxes, vetores, safety) usam um servidor de modelo local... do compose"), `docs/local.md` §2.3.
- Descrição: a imagem de `api`/`worker` não traz lm-eval, umap-learn nem scikit-learn, nem o CLI `docker`, e o compose não monta o socket. Só gateway e safety (que usam o Ollama por HTTP) funcionam. O contrato L4 item 4 diz que "o worker precisa falar com o Docker", mas nenhum arquivo de deploy provê isso. `docs/local.md` admite só o caso de vetores ("use a `.venv` local"); nada diz para benchmarks e sandboxes, e não há instrução de rodar o worker no host.
- Cenário: operador sobe `docker compose --profile llm up -d --build`, faz `make llm-pull`, cria um run `inspect` ou `lm_eval` e recebe `sandbox_unavailable` / simulação, achando que o Ollama está errado.
- Evidência (contêiner `worker` do compose, projeto `matrix-c9prod`):
  ```
  $ docker compose ... exec worker python -c "import importlib.util as u; [print(m, u.find_spec(m) is not None) for m in ('lm_eval','umap','sklearn')]"
  lm_eval False / umap False / sklearn False
  $ docker compose ... exec worker sh -c 'which docker || echo "no docker CLI"; ls /var/run/docker.sock'
  no docker CLI
  ls: cannot access '/var/run/docker.sock': No such file or directory
  POST /api/v1/sandboxes/runs (backend docker)  -> status: sandbox_unavailable, error: "Docker daemon is not available"
  GET  /api/v1/benchmarks/engines -> lm_eval.package_version: null, available: false
  ```
  (O motivo mostrado em `/benchmarks/engines` nessa subida foi `local model server unreachable (dns_failure)` porque o serviço `ollama` não estava no projeto; com o Ollama de pé o motivo passa a ser a falta do pacote, pelo código de `api/benchmarks.py`.)
- Correção sugerida: decidir e documentar o modo suportado. Opção A: `docs/local.md` e README dizem explicitamente que benchmarks reais, sandboxes e vetores reais exigem API e worker no host (`uv sync --extra engines --extra vectors-engines`, Docker local), e o compose serve só para gateway/safety/dados. Opção B: build arg `--extra engines --extra vectors-engines` na imagem e um serviço `worker-engines` com o socket montado (com o aviso de segurança de dar o socket ao worker). Em qualquer caso, `scripts/check_compose.py` deveria sinalizar a decisão.

---

## MEDIUM

### P-3. O backend `inspect` não funciona com a configuração padrão: a imagem padrão não está na allowlist padrão

- Severidade: MEDIUM
- Onde: `server/src/matrix_server/sandboxes/inspect_engine.py:74` (`DEFAULT_INSPECT_IMAGE = "matrix-sandbox-inspect:0.3.293"`) e `:103`, `server/src/matrix_server/config.py` (`sandbox_images = "python:3.12-slim"`), `deploy/compose.yaml:101`, `deploy/.env.example:40`, `Makefile:43-51`.
- Descrição: `make sandbox-image` constrói exatamente a tag que o servidor usa por padrão, mas `MATRIX_SANDBOX_IMAGES` padrão (compose, `.env.example`, `Settings`) não a inclui. O requisito só aparece no contrato L4 (item 2) e num comentário do Makefile; README, `docs/local.md` e `.env.example` não mencionam. `MATRIX_SANDBOX_INSPECT_IMAGE` não é repassada pelo compose nem documentada.
- Cenário: `make sandbox-image` e depois um run `inspect` com os defaults.
- Evidência:
  ```
  POST /api/v1/sandboxes/runs {"runner_backend":"inspect", ...}   (MATRIX_SANDBOX_IMAGES não definida)
  422 {"detail":"Sandbox image 'matrix-sandbox-inspect:0.3.293' is not in the operator allowlist"}
  ```
  Com `MATRIX_SANDBOX_IMAGES=python:3.12-slim,matrix-sandbox-inspect:0.3.293` o mesmo pedido completa (`engine_info.executed=true`).
- Correção sugerida: tratar a imagem do Inspect como implicitamente permitida para o backend `inspect` (sem entrar na lista dos outros backends), ou pôr as duas imagens no padrão de compose/`.env.example`; documentar no README e no `docs/local.md`.

### P-4. Variáveis de operador que o código e o contrato citam não chegam ao contêiner nem estão em `.env.example`/README

- Severidade: MEDIUM
- Onde: `deploy/compose.yaml:86-111` (lista fechada de variáveis), `deploy/.env.example`, README (tabela de variáveis), `scripts/check_compose.py:62-100`.
- Descrição: o compose repassa só uma lista fixa. Ficam de fora e sem documentação de usuário: `MATRIX_GATEWAY_LOCAL_MODELS` (a própria mensagem 400 `model_not_allowed` manda o operador usá-la), `MATRIX_GATEWAY_LOCAL_TIMEOUT_SECONDS`, `MATRIX_GATEWAY_LOCAL_STREAM_IDLE_SECONDS`, `MATRIX_LOCAL_BENCHMARK_MODELS` (contrato L3), `MATRIX_SANDBOX_INSPECT_IMAGE`, `MATRIX_DATA_SET_MAX_FILES`, `MATRIX_ENV`. O README documenta `MATRIX_EGRESS_MODE`, `MATRIX_EGRESS_ALLOW_PRIVATE`, `MATRIX_EGRESS_*`, limites de artefato e sessão, mas o compose também não os repassa. `check_compose.py` não exige nenhuma delas.
- Cenário: no compose, o operador quer um segundo modelo de chat para o gateway. A API responde `Allowed: qwen2.5:0.5b, all-minilm, moondream. The operator adds models with MATRIX_GATEWAY_LOCAL_MODELS`, mas pôr a variável em `deploy/.env` não tem efeito (só editando o `compose.yaml`).
- Evidência: `docker compose exec api env | grep ^MATRIX_` no projeto de teste lista apenas `MATRIX_ADMIN_TOKEN, ARTIFACT_*, CLICKHOUSE_URL, DATABASE_URL, LOCAL_*, MAX_*_RUNS_PER_PROJECT, PASSWORD_HASH_CONCURRENCY, SANDBOX_IMAGES, SECRET_KEY, SPAN_STORE, TRUSTED_PROXIES, TRUSTED_PROXY_HEADER`. Varredura `grep MATRIX_[A-Z_]*` em `server/src` contra README/local.md/`.env.example`/compose: `MATRIX_DATA_SET_MAX_FILES MATRIX_GATEWAY_LOCAL_MODELS MATRIX_GATEWAY_LOCAL_STREAM_IDLE_SECONDS MATRIX_GATEWAY_LOCAL_TIMEOUT_SECONDS MATRIX_LOCAL_BENCHMARK_MODELS MATRIX_SANDBOX_INSPECT_IMAGE MATRIX_ENV MATRIX_BENCHMARK_ALLOWED_ENV_VARS` só existem no código.
- Correção sugerida: repassar as variáveis (`${VAR:-}`), listá-las em `.env.example` e na tabela do README, e fazer `check_compose.py` conferir a lista contra `Settings` e as constantes `*_ENV` do código.

### P-5. `/health` é constante: não reflete banco, ClickHouse, Ollama nem Docker

- Severidade: MEDIUM
- Onde: `server/src/matrix_server/app.py:65-67`; healthcheck do `api` em `deploy/compose.yaml:116`; `worker` sem healthcheck (`:127-143`).
- Descrição: `health()` devolve `{"status":"ok"}` sempre. O compose considera a API saudável com o banco morto, o `depends_on: service_healthy` do worker perde o sentido depois do start, e o worker nem tem healthcheck (um laço travado em erro de DB fica "Up"). Não há endpoint de prontidão que diga se Ollama/Docker estão disponíveis (só `GET /benchmarks/engines`, que exige sessão).
- Cenário: Postgres cai ou perde a conexão; `docker compose ps` continua `healthy` enquanto toda rota autenticada devolve 500.
- Evidência (API apontando para o Postgres por um proxy TCP meu, que matei em seguida):
  ```
  antes: GET /health -> 200 {"status":"ok"}   POST /auth/login -> 401 (banco responde)
  depois de derrubar o banco: GET /health -> 200 {"status":"ok"}   POST /auth/login -> 500 Internal Server Error
  ```
- Correção sugerida: `/health` (liveness) pode ficar simples, mas adicionar `/ready` com `SELECT 1` no banco e ping do span store, usá-lo no healthcheck do compose, e um healthcheck do worker (por exemplo, arquivo de heartbeat ou consulta ao `locked_at` do último job). Expor `ollama`/`docker` como campos informativos (não bloqueantes).

### P-6. Caminho de arquivo de data-set com caracteres multibyte dá 500 no PostgreSQL (limite do btree)

- Severidade: MEDIUM
- Onde: `server/src/matrix_server/data_sets/service.py:29` e `:94-95` (limite em caracteres: 1024), `server/migrations/fragments/l7_data_sets.py:66` e `server/src/matrix_server/data_sets/models.py` (PK `(version_id, path)` com `path` de até 1024 caracteres).
- Descrição: a validação conta caracteres, mas o índice btree da PK aceita no máximo 2704 bytes por entrada. Um caminho de 1003 caracteres CJK (3003 bytes) passa na validação e estoura no insert. Em SQLite (testes) não acontece, então a suíte não pega.
- Cenário: data-set com nomes de arquivo longos em chinês, japonês, emoji ou acentos em volume.
- Evidência:
  ```
  POST /api/v1/data-sets/d1/versions  files:[{path: <4 segmentos de 250 ideogramas aleatórios = 1003 chars / 3003 bytes>, sha256, size:1}]
  -> 500 Internal Server Error
  psycopg.errors.ProgramLimitExceeded: index row size 3056 exceeds btree version 4 maximum 2704 for index "pk_data_set_files"
  ```
  (O mesmo caminho com um caractere repetido deu 201 porque o índice comprime; é preciso texto não repetitivo.)
- Correção sugerida: limitar também em bytes (por exemplo 600 bytes UTF-8 por caminho, ou 2000 no total) e devolver 422; ou trocar a PK por `(version_id, path_sha256)`.

### P-7. Worker único e serial: um job longo bloqueia todos os outros (reaper, webhooks, GC, scans)

- Severidade: MEDIUM
- Onde: `server/src/matrix_server/workers/runner.py:186-203` (`run_forever` processa um job por vez), `server/src/matrix_server/cli.py:36-69`, `deploy/compose.yaml:127-143` (uma réplica, sem fila por tipo).
- Descrição: com os motores reais os jobs passam a durar minutos a horas (`benchmark.run` até 3600 s, `sandbox.run` até 3600 s, `safety.scan` até 1800 s). Enquanto um roda, nada mais anda: nem `runs.reaper` (que falha runs sem heartbeat), nem `webhooks.deliver`, nem `artifacts.gc`, nem scans de outros projetos. A claim já usa `FOR UPDATE SKIP LOCKED`, então mais réplicas seriam seguras, mas nada documenta isso nem oferece concorrência no processo.
- Cenário: um benchmark de 10 minutos atrasa em 10 minutos o reaper e as entregas de webhook de todos.
- Evidência: com o worker ocioso, enfileirei um benchmark gsm8k (16 amostras) e logo depois um scan de safety de 1 sondagem; o scan ficou `queued` até o benchmark terminar: `safety left queued at 82.8 s; benchmark status then: completed`.
- Correção sugerida: documentar `docker compose up --scale worker=2` (ou N workers), e/ou aceitar `MATRIX_WORKER_KINDS` para separar filas (um worker só para jobs curtos/de sistema).

---

## LOW

### P-8. Compose sem `stop_grace_period`: o worker espera o job terminar, o Docker o mata em 10 s, e a recuperação leva 5 minutos

- Severidade: LOW
- Onde: `deploy/compose.yaml:127-143` (sem `stop_grace_period`), `server/src/matrix_server/cli.py:46-69` (SIGTERM só pede parada depois do job atual), `server/src/matrix_server/workers/runner.py:126` (`lease_seconds=300`, fixo).
- Evidência: SIGTERM no worker 6 s depois de iniciar um benchmark: `worker exited after 22.5 s` (terminou o job). Com SIGKILL (o que o `docker compose stop` faz após 10 s): o job ficou `running` por 300 s e o run mostrou `running` sem progresso (`locked_at 09:03:39`, reclaim às `09:08:40`, `attempts=2`), depois completou sozinho.
- Cenário: `docker compose stop`/`down` no meio de um benchmark ou sandbox: o run parece travado por 5 minutos, e um contêiner Inspect só sai por conta própria em `timeout_seconds + 30`.
- Correção sugerida: `stop_grace_period` maior no `worker` (por exemplo 120 s) e/ou o handler checar `stop_event` entre amostras; tornar o lease configurável (`MATRIX_JOB_LEASE_SECONDS`).

### P-9. A tabela `jobs` cresce sem limite (um registro por minuto só do reaper)

- Severidade: LOW
- Onde: `server/src/matrix_server/runs/service.py:59` (`REAPER_INTERVAL = 1 min`) e `:396` (cada tick insere um job novo); não há DELETE de jobs `done`/`failed` em `server/src`.
- Evidência: três minutos depois de subir o worker havia `runs.reaper done=3 queued=1`, `artifacts.gc done=1 queued=1`. Projeção: cerca de 1 440 linhas por dia (525 mil por ano) só do reaper, além dos jobs de trabalho.
- Correção sugerida: job periódico de purga (por exemplo `done` com mais de 7 dias) ou reaproveitar a mesma linha reagendando-a (`run_after`).

### P-10. Migração 0010: o fragmento L4 percorre `sandbox_runs` linha a linha, dentro da transação que segura o lock exclusivo

- Severidade: LOW
- Onde: `server/migrations/fragments/l4_sandboxes.py:40-60` (`SELECT` de todas as linhas e um `UPDATE` por linha alterada); `server/migrations/fragments/l6_safety.py:36-56` (três `UPDATE` em `safety_scans`); `server/migrations/env.py` (DDL transacional, sem `lock_timeout`).
- Descrição: `ALTER TABLE ... ADD COLUMN` (rápido no PG16: coluna nula e `server_default` constante) segura `ACCESS EXCLUSIVE` em `sandbox_runs`/`safety_scans` até o commit, e o laço Python roda dentro da mesma transação. No compose a API ainda não subiu, então só atrasa o start.
- Evidência: 100 000 linhas em `sandbox_runs` com chaves nulas e 100 000 em `safety_scans` legadas: `alembic upgrade head` (0009 para 0010) levou 20,7 s (`real 0m20.755s`). Reversível e idempotente confirmados (ver "O que está correto"). Um healthcheck do `api` de 5 s x 20 tentativas (100 s) cobre esse caso, mas não uma tabela dez vezes maior.
- Correção sugerida: um único `UPDATE` com `jsonb_strip_nulls`-like em SQL no PostgreSQL (o Python fica só para SQLite), e `start_period` no healthcheck do `api`.

### P-11. Scan antigo `passed` sem sondagem vira `not_evaluated` sem `message`

- Severidade: LOW
- Onde: `server/migrations/fragments/l6_safety.py:44-55` (a ordem dos `UPDATE`s: o status muda antes de a condição do `message` ser avaliada).
- Descrição: a regra de ouro do contrato L6 manda o web mostrar `status` e `message` quando `global_score` é `null`; essas linhas migradas ficam com `message` nulo e o selo `simulated` sem motivo.
- Evidência: `s1 | not_evaluated | simulated t | global_score NULL | message NULL` depois de `upgrade` (a mesma linha `s2 failed` e `s3 passed` recebem `Judged before real-target scans existed...`).
- Correção sugerida: inverter a ordem dos `UPDATE`s ou dar a esses registros uma mensagem própria ("no probe was counted").

### P-12. `server/.env.example` obsoleto, com token de admin conhecido e variáveis JWT que o código não usa

- Severidade: LOW
- Onde: `server/.env.example` (`MATRIX_ADMIN_TOKEN=matrix-admin-dev-token`, `MATRIX_JWT_SECRET=matrix-insecure-dev-secret-change-in-prod`, `MATRIX_JWT_EXP_HOURS=72`).
- Descrição: `grep -rn JWT server/src` não acha nada (o login é por sessão `mxs_`). Quem copiar o arquivo e exportar as variáveis habilita `/api/v1/admin/*` com um token público e acredita ter um segredo JWT que não existe.
- Correção sugerida: apagar o arquivo ou apontar para `deploy/.env.example`; nunca trazer um token real de exemplo.

### P-13. Higiene de build: `server/Dockerfile` sem suporte a CA e sem `.dockerignore`, web como root, base sem digest

- Severidade: LOW
- Onde: `server/Dockerfile` (primeira linha `FROM python:3.12-slim`, `uv sync` sem secret de CA), ausência de `server/.dockerignore`, `apps/web/Dockerfile` (sem `USER`).
- Evidência: atrás de proxy com TLS interceptado o build do servidor falha (`invalid peer certificate: UnknownIssuer` no `uv sync --frozen --no-dev --no-install-project`), enquanto `deploy/sandbox-inspect/Dockerfile` já aceita `--secret id=ca`. Sem `.dockerignore`, o contexto inclui `server/.venv` (1 022 MB) em todo build. O serviço `web` roda como root; `server` roda como uid 10001. A falha de TLS é do ambiente de teste, não do produto; o ponto é a falta do mesmo mecanismo que o Inspect tem.
- Correção sugerida: `RUN --mount=type=secret,id=ca,required=false ...` com `SSL_CERT_FILE`, `server/.dockerignore` (`.venv`, `artifacts`, `tests`, `__pycache__`), `USER node` no estágio final do web, digest na imagem base.

### P-14. Documentação diverge do comportamento (variáveis do compose e `make demo`)

- Severidade: LOW
- Onde: README (linhas "Obrigatórias: POSTGRES_PASSWORD, CLICKHOUSE_PASSWORD e MATRIX_WEB_ORIGIN" e "`make demo`... (`matrix_demo`)"), `docs/local.md` §2.1, `Makefile` (`DEMO_DATABASE_URL ?= .../matrix`), `scripts/verify_mvp.py:108-111`.
- Descrição: (a) o compose também exige `RUSTFS_ACCESS_KEY` e `RUSTFS_SECRET_KEY` em qualquer comando, mesmo sem o perfil `dev`; o README lista só três obrigatórias (o `docs/local.md` está certo). (b) O README diz que `make demo` usa o banco `matrix_demo`, mas o padrão do PostgreSQL é o banco `matrix`, o mesmo nome do banco do compose; só o ClickHouse usa `matrix_demo`. Quem tiver senha `matrix` suja o banco real com usuários e projetos de demo.
- Evidência: `docker compose -f compose.yaml config -q` com as três variáveis: `required variable RUSTFS_ACCESS_KEY is missing a value`.
- Correção sugerida: alinhar o README e usar um banco `matrix_demo` no PostgreSQL (criado pelo próprio script).

### P-15. Contrato G3 §2 cita rotas de data-sets que não existem; lixo local não ignorado

- Severidade: LOW
- Onde: `docs/atlas/2026-11-10-plataforma-completa/contracts/g3.md:46-47` (`POST /data-sets/{name}/snapshot` e `/link`), `.gitignore` (sem `server/artifacts/`).
- Evidência: o OpenAPI não tem nenhuma rota com `snapshot` ou `link`; não achei registro de descarte nos documentos do ciclo 3 (não verificado se foi intencional). `git status` mostra `?? server/artifacts/` (diretório de dev padrão, criado ao rodar o servidor sem `MATRIX_ARTIFACT_LOCAL_DIR`).
- Correção sugerida: marcar as duas rotas como fora de escopo no contrato; adicionar `artifacts/` ao `.gitignore`.

---

## Não verificado (hipóteses)

- N-1. `matrix-api` sem variável faz bind em `0.0.0.0` (`server/src/matrix_server/cli.py:11`, `make dev-api`): exposto na LAN no desenvolvimento (a autenticação continua exigida). Não testei do outro host.
- N-2. Juiz local: `MATRIX_JUDGE_PROVIDER` vazio usa o juiz heurístico (rotulado "só teste/demo"); apontar `MATRIX_JUDGE_PROVIDER=openai` com `MATRIX_OPENAI_BASE_URL` para o `/v1` do Ollama poderia dar um juiz local, mas não sei se a política de egress deixa (o servidor de modelo só é aceito pelo `local_model_client`). Não testei experimentos nem avaliações online com Ollama; no modo "tudo local" documentado, elas pontuam com o juiz heurístico.
- O serviço `web` (build do Next, login pelo compose) e `make llm-up` / `make llm-pull` contra o compose não foram executados: o porto 11434 já está com o `matrix-ollama-dev` do orquestrador. Verifiquei só `make -n` (os comandos montam o que o README descreve) e `docker compose config`.
