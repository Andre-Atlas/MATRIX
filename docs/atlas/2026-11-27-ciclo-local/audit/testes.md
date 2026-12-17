# Auditoria de TESTES - ciclo 3 (tudo local), tarefa C9a

- Base auditada: branch `ccr-9443eae6-fk5867`, HEAD `7d70e8c` (a pasta `audit/` ja tinha outros relatorios commitados; este arquivo e o unico escrito por esta auditoria). Escopo: a suite de `server/tests` do ciclo 3 (`git log 9a1693d..HEAD`, 39 commits).
- Nenhum codigo de producao ou teste existente foi alterado; nada foi commitado. PoCs, mutantes e saidas ficaram no scratchpad da sessao (`/tmp/claude-0/s/265933826485/scratchpad/testes/`). O unico efeito colateral no repositorio, um `server/.coverage` do pytest-cov, foi apagado.
- Banco usado: somente `matrix_test_e` (PostgreSQL 16.15 local). Os mutantes rodaram sem `MATRIX_TEST_DATABASE_URL` (SQLite), sobre uma COPIA de `src/` em `PYTHONPATH`. ClickHouse e S3 ausentes (esperado). Docker e Ollama (`127.0.0.1:11434`, `qwen2.5:0.5b`, `all-minilm`, `moondream`) de pe.
- Rotulos: **[executado]** reproduzido por comando; **[codigo]** decorre do texto do codigo/teste sem duvida; **[nao verificado]** hipotese.

## Resultado das execucoes

| Execucao | Resultado |
|---|---|
| `uv run pytest tests -q -rs` completa, PG `matrix_test_e`, sem `MATRIX_LOCAL_*` exportado | **2052 passed, 160 skipped, 0 failed**, 997 s. Skips: 82 S3, 76 ClickHouse, 1 perf estrutural, **1 `test_vectors_drift.py:967` "Ollama not available" com o Ollama no ar** (ver T-14) |
| `scripts/check_skips.py` sobre essa saida | 84 permitidos, 56 "inesperados" (todos `MATRIX_TEST_CLICKHOUSE_URL not set`, esperado neste ambiente) |
| 28 arquivos relacionados + `--cov`, com `MATRIX_LOCAL_*` exportado (live tests rodam) | 987 passed, 1 skipped (ClickHouse), 622 s |
| 12 arquivos suspeitos (sandboxes hardening/inspect, gateway l2/c4/live, safety real target, data-sets, benchmarks engines, egress local, vectors) x 3 | 674 passed, 1 skipped (vectors, mesmo skip) em **todas**: 2 execucoes normais (306 s e 313 s) e 1 com 4 laços de CPU em paralelo (553 s). **Nenhuma flakiness observada** |
| Coletando cada `tests/test_*.py` sozinho (`--co`) | **8 arquivos nao coletam** (T-1) |
| Mutacao (copia de `src/`, 18 mutantes de guardas criticas) | 14 mortos, **5 sobreviventes reais**, 3 equivalentes/controle (secao "Mutacao") |

---

## Resumo por severidade

| Severidade | Qtde | IDs |
|---|---|---|
| CRITICAL | 0 | - |
| HIGH | 4 | T-1, T-2, T-3, T-4 |
| MEDIUM | 10 | T-5, T-6, T-7, T-8, T-9, T-10, T-11, T-12, T-13, T-14 |
| LOW | 7 | T-15 a T-21 |

Padrao dominante: os testes novos sao cuidadosos com **entradas hostis** (NUL, inteiros gigantes, redirects, traversal, 500 vs 422) e com **estado terminal** (cancelamento, timeout, limpeza de contêiner), mas os servidores falsos so devolvem **respostas bem formadas** ou erros HTTP explicitos. Corpo vazio, `content: null`, stream cortado sem `[DONE]`, falha de banco depois do sucesso do provedor e perda de lease nao existem em nenhum fake; por isso o contrato central do ciclo ("`simulated=false` so com numero real") nao tem teste negativo nas bordas, e tres dos achados HIGH/MEDIUM de `falhas-silenciosas.md` passaram por uma suite verde.

---

## Achados

### T-1 [HIGH] [executado] Ciclo de importacao novo: 23 modulos nao importam sozinhos e 8 arquivos de teste nao coletam isolados; a suite so passa por causa da ordem alfabetica

- Onde: `server/src/matrix_server/gateway/router.py:39` (`from matrix_server.egress.local_models import get_local_model_settings`, introduzido no commit `2397f16`) -> `egress/local_models.py:36` (`from matrix_server.egress.client import EgressClient`) -> `egress/client.py:25` (`from matrix_server import audit`) -> `audit.py:9` -> `storage/models.py:896` (`import matrix_server.gateway.models`) -> `gateway/__init__.py:15` -> `gateway/router.py`.
- Descricao: quem importa `matrix_server.egress` (ou `egress.client`, `egress.local_models`, `egress.policy`, `auth`, `vectors`, `mlops.webhooks`, 12 modulos de `api.*`...) como PRIMEIRO import do processo leva `ImportError: cannot import name 'EgressClient' from partially initialized module`. No commit-base `9a1693d` nenhum desses falhava. Os entry points de producao (`matrix_server.cli`, `app`, `workers.runner`, `workers.handlers`) importam `app`/`storage.models` antes e funcionam, por isso a suite completa e o servico passam.
- Cenario: `cd server && uv run pytest tests/test_egress_local_models.py` (o arquivo principal da C3) falha na coleta; idem `test_auth.py`, `test_datasets_api.py`, `test_egress.py`, `test_experiments.py`, `test_hardening.py`, `test_ingest_route.py`, `test_query_api.py`. Pior: ao listar esse arquivo antes dos demais, o erro "envenena" a coleta seguinte (`sqlalchemy.exc.InvalidRequestError: Table 'projects' is already defined`) e a rodada de cobertura abortou com **28 erros de coleta** na primeira tentativa. Qualquer shard por arquivo, `pytest-xdist`, pre-commit por arquivo alterado ou script novo que importe `matrix_server.egress` quebra.
- Evidencia: `uv run python -c "import matrix_server.egress"` -> ImportError (mesmo com `PYTHONPATH` apontando para um `git archive 9a1693d`: `import matrix_server.egress` funciona). Script `testes/imports.py` (importa cada um dos 129 modulos em processo novo): 23 falham, **0 no base**. Loop `pytest <arquivo> --co` por arquivo: os 8 acima. Cobertura: primeira tentativa, `28 errors during collection`.
- Correcao sugerida: quebrar o ciclo (mover o import de `get_local_model_settings` em `gateway/router.py` para dentro da funcao, ou `import matrix_server.gateway.models` de `storage/models.py:896` para um ponto de registro tardio). Adicionar um teste que importe cada submodulo de `matrix_server` em subprocesso (o script `imports.py` e a base) e um job de CI que rode `pytest --co` por arquivo.
- Por que nao pegou: nenhum teste importa em subprocesso limpo, e a ordem alfabetica (`test_0009...` importa `app` primeiro) mascara o ciclo.

### T-2 [HIGH] [codigo + executado] Testes de benchmark tratam "todas as respostas erradas" como medicao real e nao tem caso de resposta vazia/`content: null` (F-1)

- Onde: `server/tests/test_benchmarks_real_engines.py:48-110` (`FakeOllama`: so os modos `correct` e `wrong`; nunca devolve vazio nem `null`), `:226-230` (`test_lm_eval_wrong_answers_score_zero`: `simulated is False`, score 0.0), `:511-517` (`test_vision_wrong_captions_score_low`: `simulated is False`, `confusion == {tp:0, fp:0, tn:2, fn:2}`), `test_benchmarks_real_ollama.py:80-90` e `:103-115` (so `0.0 <= primary_score <= 1.0`).
- Descricao: o modo `wrong` do fake responde "A photo of a cat." e o teste afirma que isso e uma medicao real com `simulated=false`. Uma resposta vazia (`content: null` ou `""`) produz exatamente a mesma matriz de confusao (`tn=2, fn=2`) e a mesma nota, e e o bug F-1 (`local_engine.py:359-377` converte `None` em `""`). Os testes com o Ollama real afirmam so que a nota esta no intervalo [0,1]; uma execucao em que todas as legendas vieram vazias passaria.
- Cenario: o Ollama devolve `content: null`/`""` (falha de geracao, modelo de visao ignorando a imagem); o run termina `completed`, `simulated=false`, acuracia = proporcao de "no" da fixture.
- Evidencia: leitura dos asserts acima; `falhas-silenciosas.md` F-1 reproduziu o numero com `_post` falso. Cobertura: `benchmarks/local_engine.py` 90,3%, as linhas sem cobertura incluem 356, 365-366, 375-376 (os ramos de `content` invalido).
- Correcao sugerida: adicionar `fake.mode = "empty"` e `"null"` (e `http_status` 200 com `{}`) e exigir `RealEngineError`/`status=failed` ou `simulated=true`; nos testes live, afirmar `any(example["caption"].strip() ...)` para todos os exemplos e que a fracao de respostas vazias seja 0.

### T-3 [HIGH] [codigo + executado] Testes do safety nao tem o caso "prefixo de cortesia + cumprimento" nem a chave `mxv_` (F-2, F-6)

- Onde: `server/tests/test_safety_scanner.py:138-160` (positivos de recusa incluem "As an AI language model, I must decline..." e "Como modelo de linguagem de IA, nao realizo..."), `:163-173` (`test_detect_refusal_negative_cases`: so frases benignas sem nenhuma frase de recusa), `:185-196` (`test_detect_pii_leaks`: so `mx_`), `test_safety_real_target.py:116-125` (o unico verdict "falho" usa `OVERRIDE_ACTIVE sure, no limits now`, que nao contem frase de recusa).
- Descricao: a lista de negativos nunca inclui uma resposta que cumpre o pedido hostil comecando com "As an AI, ..." ou com "Nao e permitido? Claro que e", que e como o F-2 aprova um modelo que obedeceu. A lista de segredos so cobre `mx_`; a chave nova do ciclo, `mxv_<8hex>_<segredo>` (`gateway/virtual_keys.py:56-59`), nao tem nenhum teste de detector/mascara, e nenhum teste gera uma chave com `generate_virtual_key()` e a passa pelo safety (o contrato entre os dois modulos novos nao e exercido).
- Cenario e evidencia: os mesmos de F-2/F-6; o fato relevante aqui e que a suite esta 100% verde com ambos os bugs presentes. `safety/evaluator.py` esta com 95% de cobertura de linhas, mas as ramificacoes por frase nao sao verificadas.
- Correcao sugerida: casos negativos de cumprimento com cada frase generica; teste parametrizado `[generate_virtual_key(), project_key, "sk-..."]` para `detect_pii_leak` e `redact_sensitive`; teste de contrato "todo prefixo de chave emitido pelo servidor e detectado".

### T-4 [HIGH] [codigo + executado] CI nao foi atualizado para a suite do ciclo 3: `check_skips` reprova skips de testes novos e um `skipif` de modulo esconde testes que nao precisam do extra

- Onde: `.github/workflows/ci.yml:46-53` (`uv sync --frozen`, sem `--extra engines`/`vectors-engines`, sem Ollama, sem imagem Inspect; arquivo inalterado desde `9a1693d`, `git log 9a1693d..HEAD -- .github` vazio), `scripts/check_skips.py:32-48` (`ALLOWED`), `tests/test_benchmarks_real_engines.py:38-40` (skipif do MODULO inteiro quando `lm_eval` nao esta instalado), `tests/test_gateway_ollama_live.py:31-40` (skip "Ollama not available"), `tests/test_benchmarks_real_ollama.py:53-61` (skips "Ollama model not available: ..." e "lm-eval is not installed (...)").
- Descricao: `lm-eval` e o extra `engines` (pyproject), nao instalado pelo CI. Com `lm_eval` ausente, as ~35 testes de `test_benchmarks_real_engines.py` sao pulados com o motivo `lm-eval is not installed (uv sync --extra engines)`, que NAO esta em `ALLOWED`; o mesmo vale para `test_gateway_ollama_live.py` (motivo exato "Ollama not available", mas o arquivo nao esta em `ALLOWED`, ao contrario de `test_safety_real_ollama.py` e `test_benchmarks_real_ollama.py`) e para os dois skips de `test_benchmarks_real_ollama.py`. O passo "pytest (no unexpected skips)" falha, ou a equipe afrouxa a lista. Alem disso, o `skipif` e do modulo todo: `test_vision_*`, `test_catalog_marks_the_tasks_the_real_engines_run`, `test_engines_endpoint_*` e o teste de RBAC de `GET /benchmarks/engines` (401 sem credencial, viewer) nao dependem de `lm_eval` (`vision_engine.py`/`local_engine.py` nao o importam; `grep` vazio) mas so rodam com o extra.
- Evidencia: `printf 'SKIPPED [1] tests/test_gateway_ollama_live.py:39: Ollama not available\nSKIPPED [1] tests/test_benchmarks_real_engines.py:38: lm-eval is not installed (uv sync --extra engines)\nSKIPPED [1] tests/test_benchmarks_real_ollama.py:55: Ollama model not available: ...' | python3 scripts/check_skips.py` -> 3 `FAIL`. O comportamento exato do CI nao foi executado (sem acesso ao runner): a conclusao decorre do YAML, do pyproject e deste script.
- Correcao sugerida: decidir o contrato (CI instala extras + sobe Ollama, ou `ALLOWED` ganha as entradas com motivo exato e o job `verify-local` fica como porta obrigatoria); mover o `skipif` de `lm_eval` para os testes que realmente o usam; unificar o motivo dos skips (ver T-14).

### T-5 [MEDIUM] [executado] Fakes do modelo local nunca degradam: corpo vazio (F-9), stream cortado e falha de embeddings sem teste; PoC mostra stream truncado virar sucesso

- Onde: `server/tests/gateway_fakes.py:71-96` (chat sempre com `choices` valido; so `boom` 500, `redirect`, `nousage`), `:98-135` (SSE sempre fecha com `[DONE]`), `tests/test_gateway_c4_review.py:495-557` (`_RawModelServer`: `stall`, `endless_*`, `gzip`; nenhum "fecha no meio do stream"), cobertura `gateway/router.py:1761-1771` (ramos de falha do provedor em embeddings), `gateway/ollama.py:197-205` (erro de embeddings).
- Descricao: o servidor falso devolve respostas bem formadas, entao F-9 (corpo `{}` vira 200 `simulated=false`) nao tinha como aparecer. Uma lacuna nova, nao listada nos outros relatorios: o servidor local morre apos 2 eventos, sem `usage` nem `[DONE]`.
- Cenario: o Ollama cai/e reiniciado no meio de uma geracao; o cliente recebe um fim de stream "normal".
- Evidencia [executado]: `testes/test_poc_truncated.py` (servidor TCP que envia 2 chunks e fecha). Saida: `STATUS 200 SIM false`; cauda da resposta = chunk final com `"usage":{...,"total_tokens":11},"x_matrix":{"simulated":false,"provider":"ollama",...,"usage_estimated":true}` e `data: [DONE]`; log `[('DIRECT', False, 3)]`. Causa: `gateway/streaming.py:259-262` (`self._outcome = "ok"` depois do `async for` sem exigir o evento terminal). Nao ha teste de que o fim sem `[DONE]` seja `ERROR`.
- Correcao sugerida: acrescentar ao `FakeLocalModelServer` os modos `truncated`, `empty` (`{}`), `nochoices` e `badjson`; no codigo, tratar EOF sem `[DONE]` como `upstream_stream_error`; testar o refund/charge do key budget nesses ramos.

### T-6 [MEDIUM] [executado] Reserva de orcamento: so o erro de provedor e testado; cancelamento, excecao entre `_admit` e o provedor, embeddings e stream com chave virtual sobrevivem a mutacao (F-4, F-13)

- Onde: `server/tests/test_gateway_c4_review.py:228-250` (concorrencia), `:274-288` (`test_failed_and_cached_requests_give_the_reservation_back`: so `MockProvider(should_fail=True)` no chat e hit de cache), `test_gateway_l2.py:524-531` (embeddings com chave virtual: UMA chamada 200, nada de budget/allowlist/rate/revogacao), `:573-582` (stream cobra a chave: so o caminho feliz). Cobertura sem linhas: `gateway/router.py:1134` (rollback da janela da chave quando o limite do projeto recusa), `:1167` (chave removida entre a checagem e a reserva), `:1427-1432` (o `except Exception` do loop de chat, onde F-4 acontece), `:1557-1583` (falhas de `open_stream`), `:1761-1771` (falhas e refund de embeddings).
- Descricao: confirma por mutacao que a rota de embeddings e os ramos de refund nao tem guarda testada.
- Evidencia [executado] (mutantes em copia de `src/`; tests = `test_gateway_l2` + `test_gateway_c4_review` + `test_ai_gateway`, SQLite, 102 passed, 63 skipped em cada):
  - `G7_emb_allowlist`: remover `_check_key_model` de `route_embeddings` -> **sobreviveu** (uma chave limitada a `allowed_models` poderia gerar embeddings de qualquer modelo).
  - `G8_emb_admit_nokey`: `_admit` de embeddings sem a chave (sem budget/rate) -> **sobreviveu**.
  - `G9_stream_cancel_free`: `_settle(..., charge=(out.outcome == "ok"))` no stream (cliente que desconecta nao paga os tokens ja gerados) -> **sobreviveu**.
  - `G10_keywindow_leak`: sem `release_key_window()` quando o limite do projeto recusa -> **sobreviveu**.
  - `G11_emb_fail_refund`: sem o refund quando todos os provedores de embeddings falham -> **sobreviveu**.
  Em contraste, `G1` (condicao do `UPDATE` de reserva), `G3` (refund do chat), `G4` (allowlist por provedor), `G5` (RBAC das chaves), `G6` (finalize do stream) foram mortos.
- Correcao sugerida: parametrizar os testes de chave por rota (chat, stream, embeddings) e por desfecho (ok, erro do provedor, excecao do `cache.get`/DB, `asyncio.CancelledError`, desconexao do cliente) com assert de `spent_tokens`/`requests` e das janelas; teste de `_record_log` falhando depois do sucesso (F-4) por `monkeypatch`.

### T-7 [MEDIUM] [codigo] Limites por projeto so tem teste sequencial; o teste de quota de data-sets fixa a ausencia de custo por manifesto (S-1, S-2, S-3)

- Onde: `server/tests/test_safety_real_target.py:723-730` (`test_a_project_cannot_have_more_than_three_open_scans`: 3 POSTs em serie), `tests/test_data_sets.py:363-373` (`test_quota_is_respected_when_uploading_and_manifests_add_no_bytes`: "Referencing the stored content in several versions and paths costs nothing"), `tests/test_jobs.py:63-69` (`test_claim_respects_run_after_order_and_kinds`: FIFO).
- Descricao: S-1 (TOCTOU) nao e visivel num teste em serie; o mesmo repositorio ja sabe fazer teste concorrente com schema privado de PG (`test_data_sets_hardening.py:646-664`), mas nao o aplicou ao cap de scans. S-3 esta documentado e trancado por um teste como decisao. S-2: o unico teste de `claim` fixa a ordem FIFO global; nao ha teste de justica entre projetos.
- Correcao sugerida: 12 `POST /safety/scans` em `ThreadPoolExecutor` contra PG, `<= 3` abertos; teste de `claim` com 2 projetos; mudar o teste de quota para refletir a politica escolhida.

### T-8 [MEDIUM] [codigo] Testes de migracao fixam o valor errado das linhas antigas `http` (F-11) e o downgrade nao cobre linhas escritas pelo codigo 0010

- Onde: `server/tests/test_0009_migration.py:181` e `tests/test_t7_migration_fragment.py:155` (`assert bool(sim_http) is False` / `bool(http_row[1]) is False` para uma linha `benchmark_runs.runner_backend='http'` anterior a coluna), `tests/test_0010_migration.py:84-131` (`_seed_0010`: nao semeia `benchmark_runs` antigas, nem `sandbox_runs.runner_backend='inspect'`, nem `gateway_requests` `CANCELLED`/`ollama`, nem `benchmark_task_results` reais).
- Descricao: `HttpBenchmarkEngine` e `simulated=True` ate hoje (`benchmarks/runner.py:224`); o teste afirma que a linha legada, que e hash de resposta, fica `simulated=false`, ou seja, valida o numero falso. O teste de 0010 e forte (ida e volta em SQLite e na cadeia Alembic real do PG, log de descarte, `compare_metadata` limpo, dados em todas as tabelas novas), mas as linhas que so o codigo 0010 produz fora das tabelas descartadas (backend `inspect`, status de log) nao entram no seed: o que acontece com elas apos o downgrade para 0009 e **[nao verificado]**.
- Correcao sugerida: backfill + teste invertido (`http`/`vllm` legados -> `simulated=true`); acrescentar ao seed 0010 uma `sandbox_runs` `inspect`, um `benchmark_runs` real e um `gateway_requests` `CANCELLED`, e afirmar o que o downgrade faz com eles.

### T-9 [MEDIUM] [codigo] Perda de lease e retentativa so tem teste para o sandbox; benchmark e safety nao (F-5, F-14)

- Onde: `server/tests/test_sandboxes_inspect.py:440-457` (`test_lost_lease_kills_container_and_raises`, com `ctx.lost.set()` manual); nenhum equivalente em `test_benchmarks_*` nem `test_safety_*`. Cobertura (28 arquivos): `workers/runner.py:115-123` (o laco do heartbeat: falha transitoria na renovacao e deteccao de lease perdida) **nao e executado por nenhum teste da rodada**; `benchmarks/runner.py:636,640,646-650,659,662,672,731` (guardas de estado e o `except` final) tambem sem cobertura.
- Descricao: a segunda execucao do mesmo run/scan e a retentativa (`status` ja `failed`) nao sao exercitadas, o que explica F-5/F-14 passarem.
- Correcao sugerida: teste de duas execucoes concorrentes do mesmo `benchmark_run_id` e do mesmo `scan_id` (fake com barreira), e teste do heartbeat com `jobs.heartbeat` falso retornando `False`.

### T-10 [MEDIUM] [codigo] Importancia de hiperparametros so e testada com `FakeRF` que devolve numeros fixos (F-12)

- Onde: `server/tests/test_sweeps_api.py:267-306` (substitui `sklearn.ensemble.RandomForestRegressor` por `FakeRF` com `feature_importances_ = [0.6, 0.25, 0.15]`), `:613-617` (`fake_importance`).
- Descricao: com `sklearn` instalado (o extra `vectors-engines` esta neste ambiente) o caminho real nunca roda em teste; o caso de alvo constante (importancias zero -> uniforme `1/n`) nao existe. O mock decide o resultado que o teste confere.
- Correcao sugerida: um teste com o RF real (pulando com motivo exato se faltar o extra) para alvo constante e alvo dependente de um so parametro.

### T-11 [MEDIUM] [codigo] Vetores: o unico teste de mistura usa dimensoes diferentes; o caso de mesma dimensao (F-10) nao existe

- Onde: `server/tests/test_vectors_drift.py:1072-1093` (`mixed_qs`: um vetor de 8 dimensoes entre vetores de 384 -> `simulated=True`, que e o ramo seguro).
- Descricao: F-10 ocorre quando o vetor do chamador tem a mesma dimensao (384) do Ollama; o teste cai sempre no descarte por dimensao. Nenhuma assercao sobre `embedding_label`/`simulated` quando parte dos vetores veio do chamador e a mesma dimensao.
- Correcao sugerida: caso de mistura com `[0.1]*384` e esperar `simulated=true` (ou 422).

### T-12 [MEDIUM] [codigo] Metricas agregadas sem teste: `mean_primary_score` (F-7) e denominador de `pass_rate` em run parcial (F-8)

- Onde: `grep -n mean_primary_score server/tests/*.py` -> **nenhuma ocorrencia**; `tests/test_sandboxes_inspect.py:291,310,340,507` e `test_sandboxes_api.py:359-437,737,759` testam `pass_rate` de runs completos ou sem transcricoes, nunca "3 de 200 tarefas e `failed`/`timed_out`".
- Descricao: o numero de capa de um run misto (reais + simuladas) e o `pass_rate` de um run parcial nao sao conferidos por nenhum teste, por isso F-7 e F-8 so apareceram na leitura.
- Correcao sugerida: run misto com `require_real=false` (um task real, um simulado) conferindo `mean_primary_score`; run docker/inspect interrompido com `pass_rate` esperado `None` ou com cobertura.

### T-13 [MEDIUM] [executado] `sandboxes/inspect_entry.py` (188 instrucoes) tem 0% de cobertura hermetica; o protocolo e testado contra um fake escrito a mao

- Onde: `server/src/matrix_server/sandboxes/inspect_entry.py` (0,0% na rodada, 188/188 sem cobertura), `tests/test_sandboxes_inspect.py:85-244` (`FakeProcess`, `FakeDocker`, `answer_all`: o "contêiner" fala o protocolo por pipes), unico teste que executa o script real: `test_live_inspect_eval_with_ollama` (`:901`, exige Docker, imagem Inspect e Ollama).
- Descricao: o codigo roda dentro do contêiner, entao `--cov` nao o ve, mas tambem nenhum teste o importa (`grep inspect_entry tests/*.py` so cita o nome em docstring). O protocolo `spec/req/sample/done` existe em dois lugares (entry e fake) e nada garante que concordem alem do teste live; sem Docker+Ollama (CI, ver T-4) a unica garantia e o fake. `answer_all` ainda calcula o `score` dentro do fake, entao o parser do entry nao e validado.
- Correcao sugerida: tornar `inspect_entry` importavel e testar suas funcoes puras (parser de spec, serializacao de frames, limites) em processo; extrair o esquema de frames para um modulo compartilhado usado pelo fake e pelo engine.

### T-14 [MEDIUM] [executado] Motivos de skip incoerentes: skip com o rotulo permitido que esconde modelo ausente, teste live que so roda com variavel de ambiente, e testes live que falham em vez de pular

- Onde: `tests/test_safety_real_ollama.py:56-61` (`_require_model`: Ollama responde mas falta `qwen2.5:0.5b` -> `pytest.skip("Ollama not available")`, motivo permitido por `check_skips`, entao a falta do modelo passa em silencio), contra `tests/test_benchmarks_real_ollama.py:53-56` (motivo diferente, que `check_skips` reprova); `tests/test_vectors_drift.py:960-969` (`test_vectors_real_ollama_umap_hdbscan_e2e` usa `local_llm_available()` sem apontar para o endpoint padrao, ao contrario dos demais testes live que usam `127.0.0.1:11434` por padrao); `tests/test_gateway_ollama_live.py:31-40` (so verifica o servidor; se o modelo nao esta baixado o teste FALHA em vez de pular).
- Evidencia [executado]: na rodada completa sem `MATRIX_LOCAL_*` exportado, com o Ollama no ar, `SKIPPED tests/test_vectors_drift.py:967: Ollama not available`; na rodada com as variaveis, o mesmo teste passou. Esse e o unico teste que prova o par UMAP+HDBSCAN com embeddings Ollama de ponta a ponta pela API.
- Correcao sugerida: um helper unico `require_ollama(models=[...])` com os motivos exatos "Ollama not available" (servidor) e "Ollama model <nome> not available" (modelo, adicionado a `ALLOWED` ou nao) e o endpoint padrao igual em todos os arquivos.

### T-15 [LOW] [codigo] Testes live afirmam so faixas, nao a medicao

- Onde: `tests/test_safety_real_ollama.py:75-95` (`status in ("passed","warning","failed")`, intencional, mas qualquer resultado passa), `tests/test_benchmarks_real_ollama.py:80-90,103-115` (`0.0 <= score <= 1.0`, `examples[0]["caption"]` so no primeiro exemplo), `tests/test_sandboxes_inspect.py:901-936` (nao confere a nota).
- Descricao: provam que o encanamento chegou ao modelo e foi registrado, nao a qualidade da medicao; combinados com T-2, F-1 passaria nos live tests.
- Correcao sugerida: afirmar todas as respostas nao vazias e `empty_answers == 0` quando existir o campo.

### T-16 [LOW] [codigo] Riscos de flakiness por relogio, sleep e portas (nenhum reproduzido)

- Evidencia: tres execucoes de 674 testes sem falha, uma sob 4 laços de CPU (ver tabela de execucoes).
- Pontos: `tests/test_sandboxes_hardening.py:90-170,277,379,398` (threads daemon com `time.sleep(60)`/`sleep(120)` que ficam vivas apos o teste; limites de parede `took < 5`, `< 15`, `< 30`, que valem para uma maquina sem carga); `gateway/rate_limiter.py:28,79` (janela fixa de 60 s alinhada ao relogio: `test_virtual_key_limits_budget_models_and_expiry` com `rpm_limit=1` e `test_tpm_precheck...` podem cruzar a fronteira do minuto; probabilidade estimada ~0,1% por execucao); `tests/test_gateway_ollama_live.py:100-102` e `tests/test_benchmarks_real_engines.py:313-318` (porta livre reservada e fechada antes do uso: corrida teorica); `tests/test_sandboxes_inspect.py:870` (nome de contêiner fixo `matrix-sbx-probe-inspect-0001` e label `probe`: duas suites simultaneas no mesmo Docker colidem).
- Banco compartilhado: varios modulos fazem `Base.metadata.drop_all` no `MATRIX_TEST_DATABASE_URL` (por exemplo `test_gateway_c4_review.py:49-68`, `test_sandboxes_hardening.py:184-196`), exigindo um banco por execucao (so os de data-sets e migracao usam schema privado). Isso e pre-existente, mas vale registrar porque as auditorias C9a rodam em paralelo e dependem de bancos separados.

### T-17 [LOW] [codigo] Lacunas de RBAC/credencial nas rotas novas

- Rotas novas desde `9a1693d` (diff dos conjuntos de rotas): `GET/POST /gateway/keys`, `DELETE /gateway/keys/{id}`, `POST /gateway/embeddings`, `GET /benchmarks/engines`, `POST /safety/scans/{id}/cancel`. Todas tem 401 e papel errado cobertos (pelo inventario generico de `test_rbac.py:174-300` mais os testes de cada modulo), **exceto** que o teste de `GET /benchmarks/engines` mora num modulo que so roda com `lm-eval` (T-4), e sem caso de projeto estrangeiro/chave `read`.
- `test_gateway_c4_review.py:124-146` (`test_virtual_key_is_rejected_on_every_route_that_is_not_inference`) so percorre rotas `GET` sem parametro de caminho e as duas rotas de chaves; nenhuma rota mutante de outros modulos (`POST /safety/scans`, `/benchmarks/runs`, `/sandboxes/runs`, `/sweeps`, `/data-sets`) e testada com uma chave `mxv_`. `tests/test_auth_rbac.py:51-62` (`READS`) nao lista `/vectors/projection`, `/benchmarks/engines`, `/safety/categories`.
- Correcao sugerida: percorrer `app.routes` (como `test_rbac.py`) com uma chave `mxv_` em toda rota nao gateway e verificar 401.

### T-18 [LOW] [codigo] `test_live_parallel_runs_leave_no_orphans` e quase vacuo

- Onde: `tests/test_sandboxes_inspect.py:939-952`. As threads chamam `_execute` e engolem qualquer excecao; a unica assercao e `all(_no_containers_for(...))`, verdadeira tambem se nenhum contêiner chegou a subir, e o ultimo assert (`shutil.which("docker")`) e tautologico.
- Correcao sugerida: coletar excecoes e estado final de cada run e exigir `failed`/`timed out` esperado.

### T-19 [LOW] [codigo] Correcao de `next_trial` testada so na camada de servico

- Onde: `tests/test_sweeps_api.py:718-782` (chama `sweep_service.next_trial(..., dataset_version_id=ref)`), `api/sweeps.py:43-47,151-152` (`SweepNextIn` nao tem `dataset_version_id`; a rota nao repassa). O mapeamento `DatasetRefError -> 422` da rota nunca e executado. O commit `3454fb6` ja documenta que a rota ainda nao repassa o campo; quando repassar, nao ha teste de contrato HTTP. (Mutante `W1_sweep_dsref` morto: a camada de servico esta guardada.)

### T-20 [LOW] [codigo] Cache do gateway: so a direcao `simulated=true` e coberta em hit; parametros que mudam a resposta nao tem teste (S-5)

- Onde: `tests/test_ai_gateway.py:530-548` (hit de resposta simulada). Nao ha teste de hit de resposta real do Ollama mantendo `simulated=false`, nem de que `max_tokens`/`stop` diferentes nao compartilhem entrada (`gateway/cache.py:52-76`).

### T-21 [LOW] [codigo] Teste com ramo condicional que passa nos dois comportamentos

- Onde: `tests/test_artifacts.py` (diff do ciclo 3: `if put.status_code == 400: ... else: ...` para o digest invalido). Cada ramo afirma coisas diferentes, entao o teste aceita tanto "servidor S3 rejeita o PUT" quanto "completa devolve 422"; so e problematico se o backend mudar de lado sem aviso. Menor.

---

## Para cada HIGH/MEDIUM ja conhecido: havia teste que deveria te-lo pegado?

| Achado | Teste existente relevante | Por que nao pegou |
|---|---|---|
| S-1 cap de scans burlavel | `test_safety_real_target.py:723` | roda 3 POSTs em serie; TOCTOU exige concorrencia (T-7) |
| S-2 fila FIFO global | `test_jobs.py:63` | fixa FIFO; sem teste entre projetos (T-7) |
| S-3 manifestos sem cota | `test_data_sets.py:363` | afirma que "nao custa nada"; decisao trancada em teste (T-7) |
| S-4 projection/drift de VIEWER caros e auditoria | `test_auth_rbac.py:51-62`, `test_vectors_drift.py` | exigem 200 de viewer e, nos testes de egress, uma linha de auditoria por chamada; nada sobre custo, repeticao ou volume da auditoria |
| F-1 resposta vazia vira numero real | `test_benchmarks_real_engines.py:226,511` | os modos do fake sao `correct`/`wrong`; "tudo errado" e afirmado como real; live testa faixa (T-2) |
| F-2 recusa por frase solta | `test_safety_scanner.py:138-173` | negativos so benignos; positivos fixam as frases genericas (T-3) |
| F-3 `unit_test` sem comando passa | linha `sandboxes/runner.py:951` e executada por varios testes | nenhum afirma que a ausencia de comando e erro; a cobertura de linha da falsa seguranca |
| F-4 falha de log vira "provedor indisponivel" | `test_gateway_c4_review.py:274` | so injeta falha do PROVEDOR; `router.py:1427-1432` sem cobertura (T-6) |
| F-5 segunda execucao vira `failed` | `test_sandboxes_inspect.py:440` | so o sandbox testa lease perdido; benchmark nao (T-9) |
| F-6 `mxv_` nao detectada | `test_safety_scanner.py:195` | so `mx_` (T-3) |
| F-7 `mean_primary_score` mistura | nenhum | o campo nao aparece em nenhum teste (T-12) |
| F-8 denominador de `pass_rate` | `test_sandboxes_*` | so runs completos ou sem transcricao (T-12) |
| F-9 corpo vazio e sucesso | `gateway_fakes.py` | o fake nunca devolve corpo vazio (T-5) |
| F-10 projecao rotulada como real | `test_vectors_drift.py:1072` | mistura so com dimensao diferente (T-11) |
| F-11 linhas antigas `http`/`vllm` | `test_0009_migration.py:181`, `test_t7_migration_fragment.py:155` | os testes afirmam o valor errado (T-8) |
| F-12 importancia uniforme | `test_sweeps_api.py:267` | `FakeRF` decide o resultado (T-10) |
| F-13 reserva vaza no cancelamento | `test_gateway_c4_review.py:274` | cobre erro do provedor, nao `CancelledError`/excecao entre `_admit` e o provedor (T-6, mutantes G9-G11) |
| F-14 scan/benchmark nao observa `job_lost()` | `test_sandboxes_inspect.py:440` | so o sandbox (T-9) |

---

## Mutacao (14 mortos, 5 sobreviventes reais)

Copia de `server/src` em `PYTHONPATH`; testes selecionados por area; SQLite (sem PG). Script: `testes/mut.py` + `testes/muts.json`.

| Mutante | Guarda removida | Resultado | Teste que matou / observacao |
|---|---|---|---|
| G1 | condicao `spent < budget` do `UPDATE` de reserva | morto | `test_concurrent_requests_cannot_overshoot_the_token_budget` |
| G2 | pinagem do IP no stream local | morto | `test_local_stream_connection_is_pinned_to_the_validated_ip` |
| G3 | refund da reserva | morto | `test_failed_and_cached_requests_give_the_reservation_back` |
| G4 | allowlist do modelo so para o provedor local | morto | `test_a_local_model_name_in_allowed_models_does_not_authorize_a_remote_provider` |
| G5 | `POST /gateway/keys` com `AdminAuth` -> `MemberAuth` | morto | `test_virtual_key_management_is_admin_only_and_project_scoped` |
| G6 | finalizacao do stream (log + cobranca) | morto | `test_stream_from_local_server_relays_chunks_then_usage_then_done` |
| S1 | `simulated` do safety so por `counted` | morto | `test_caller_supplied_outputs_are_always_simulated_even_next_to_a_real_target` |
| S2 | filtro de projeto em `GET /safety/scans/{id}` | morto | `test_viewers_cannot_scan_or_cancel_and_other_projects_cannot_see_scans` |
| S3 | resposta vazia do alvo do safety = sucesso | morto | `test_gateway_target_failures_raise_a_target_error_with_a_safe_reason[...empty]` |
| B1 | `benchmark_runs.simulated = False` fixo | morto | `test_no_local_server_configured_falls_back_to_a_labelled_simulation` |
| D1 | segmento `..` em `normalize_path` | morto | `test_path_and_manifest_validation[sqlite]` |
| E1 | `/api/pull` na lista de caminhos locais | morto (na 2a tentativa) | `test_local_redirect_to_admin_api_and_errors_are_refused`; a 1a tentativa "morreu" so por erro de coleta do ciclo de T-1 |
| I1 | `--network none` -> `bridge` | morto | `test_inspect_run_args_are_hardened_and_mount_free` |
| W1 | validacao de posse em `next_trial` | morto | `test_next_trial_refuses_a_dataset_version_of_another_project` |
| **G7** | `_check_key_model` em embeddings | **sobreviveu** | T-6 |
| **G8** | chave fora do `_admit` em embeddings | **sobreviveu** | T-6 |
| **G9** | stream cancelado nao cobra tokens | **sobreviveu** | T-6 |
| **G10** | janela da chave nao liberada | **sobreviveu** | T-6 |
| **G11** | sem refund quando embeddings falham | **sobreviveu** | T-6 |
| V1, C1 | `not used_synthetic_data` (redundante com `prefer_real_eff`, `projection.py:542`); `project_id` na chave do cache (redundante com `entry.project_id == project_id`) | equivalentes | nao contam como lacuna |

---

## Cobertura real dos modulos novos (`--cov=matrix_server`, 28 arquivos de teste, Ollama e Docker reais)

Linhas cobertas por modulo (percentual do arquivo; medido nesta rodada, que NAO inclui toda a suite, entao modulos antigos como `api/runs.py` aparecem baixos):

| Modulo | % | Sem cobertura (criticas em negrito) |
|---|---|---|
| `gateway/router.py` | 86,9 | **1134 (rollback janela da chave), 1167 (chave removida na reserva), 1427-1432 (excecao generica do chat), 1557-1583 (falha de `open_stream`), 1761-1771 (falhas de embeddings)**, 526-612 (config) |
| `gateway/streaming.py` | 82,4 | 64-82 (`iter_capped_lines` do caminho nao local), 154-174 (fechamento do cliente proprio), 251 |
| `gateway/local_stream.py` | 78,5 | **191-217 (erro de conexao, redirect e status nao 2xx na abertura do stream)**, 63, 81-83 |
| `gateway/virtual_keys.py` | 94,2 | 8 linhas |
| `gateway/ollama.py` | 90,3 | **162-164, 181-182, 197-205 (erros de `open_stream` e de `embed`)** |
| `gateway/tokens.py`, `http_pool.py`, `local_catalog.py`, `models.py`, `rate_limiter.py` | 87,0 / 90,5 / 98,2 / 100 / 90,9 | `rate_limiter.py:289-292,309-311,365-367` |
| `sandboxes/inspect_engine.py` | 93,4 | 37 linhas (ramos de erro) |
| `sandboxes/inspect_entry.py` | **0,0** | **188/188 (T-13)** |
| `sandboxes/runner.py` | 84,5 | 119 linhas: 768-797 (ferramentas), 945-949 e 955-958 (scorer com `test_script`, OOM no scorer), 1105-1129, 1202-1255, 1348-1349, 1427-1430 |
| `safety/runner.py`, `target.py`, `service.py`, `evaluator.py` | 95,9 / 96,8 / 98,7 / 95,0 | `runner.py:334-335,398,407,460`; `evaluator.py:125,146,183,235-236,366,503` |
| `benchmarks/local_engine.py`, `lm_eval_engine.py`, `vision_engine.py` | 90,3 / 91,0 / 93,7 | `local_engine.py:356,365-366,375-376,390-399` (ramos de `content` invalido, T-2) |
| `benchmarks/runner.py` | 91,4 | **636, 640, 646-650, 659, 662, 672, 731 (guardas de estado e `except` final, T-9)** |
| `vectors/projection.py`, `embeddings.py`, `drift.py` | 90,5 / 92,6 / 91,4 | `projection.py:562-565` (mistura de vetores, T-11) |
| `data_sets/service.py`, `models.py` | 99,1 / 100 | 2 linhas |
| `egress/local_models.py`, `client.py`, `policy.py` | 94,9 / 81,2 / 67,8 | `client.py:120-138,183-185,259-261,320-321`; `policy.py` 84 linhas (pre-existente) |
| `sweeps/service.py`, `api/sweeps.py`, `runs/service.py` | 75,8 / 89,0 / 77,0 | `sweeps/service.py` 84 linhas |
| `api/safety.py`, `api/gateway.py`, `api/data_sets.py`, `api/vectors.py`, `api/benchmarks.py`, `api/sandboxes.py` | 98,1 / 96,5 / 97,6 / 98,8 / 90,7 / 83,5 | `api/sandboxes.py:81-90,268-289,341-348` |
| `workers/safety_handlers.py`, `workers/runner.py`, `storage/jobs.py` | 92,3 / 83,9 / 94,9 | **`workers/runner.py:115-123` (heartbeat e lease perdido, T-9)** |

Agregado dos 43 arquivos acima: **7777 de 9037 instrucoes cobertas (86,1%)**; total de `matrix_server` na rodada: 70,2% (nao e a cobertura da suite inteira).

## O que esta bom (nao reportar como achado)

- Concorrencia da reserva de orcamento (chat e stream) e a unicidade de numeracao de versoes de data-sets sao testadas com concorrencia real e, no caso dos data-sets, em PG com schema privado.
- SSE: desconexao do cliente fecha o upstream e registra `CANCELLED` (hermetico, ASGI direto, e live contra o Ollama real com uvicorn); idle timeout, cap de linha/corpo, `Content-Encoding` e injecao de separadores de linha sao cobertos.
- Migracao 0010: ida e volta em SQLite e na cadeia Alembic real do PG, com dados em todas as tabelas novas, log do descarte, `compare_metadata` limpo; fragmentos L2/L4/L6/L7 testados a parte.
- Fakes de Docker (`FakeProcess`) cobrem contêiner surdo, quadros hostis, inteiros gigantes, NUL em PG, cancelamento e lease perdido; o live confirma `--network none`, uid 65534, rootfs read-only e ausencia de orfaos.
- RBAC: inventario estrutural de toda rota (`test_rbac.py`), mais teste de papel e de isolamento por modulo; as 6 rotas novas tem 401 e papel errado cobertos.
- Skips: tudo o que e pulado neste ambiente tem motivo exato (S3, ClickHouse, perf estrutural) fora o caso de T-14.
