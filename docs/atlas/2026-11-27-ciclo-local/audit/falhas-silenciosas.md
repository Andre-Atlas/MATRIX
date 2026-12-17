# Auditoria de falhas silenciosas: servidor, ciclo 3 (C9a)

Dimensão: falhas silenciosas (um erro que vira sucesso, ou um número falso). Branch `ccr-9443eae6-fk5867`, HEAD `7d70e8c`, escopo `git log 9a1693d..HEAD` em `server/`. Não repete as revisões de segurança C3, C4 e C6.

Método: leitura de `workers/`, `storage/jobs.py`, `gateway/`, `benchmarks/`, `sandboxes/`, `safety/`, `vectors/`, `sweeps/`, `mlops/webhooks.py`, migração `0010` e fragmentos, contratos l4 e l6. Os achados marcados **[executado]** foram reproduzidos com scripts descartáveis em `/tmp/claude-0/s/265933826485/scratchpad/` (`proof_safety.py`, `proof_vision.py`, `proof_scorer.py`, `proof_importance.py`, `proof_vec.py`, `test_proof_gateway.py`, `test_proof_bench_race.py`). Nenhum arquivo do repositório, código ou teste, foi alterado. Os testes usaram SQLite temporário; o Postgres `matrix_test_b` não foi tocado. Os marcados **[código]** decorrem do texto do código sem execução. "Não verificado" é hipótese.

Contrato de referência: `simulated=false` só quando o motor real rodou e produziu números; falha do alvo nunca vira passou/conforme.

---

## HIGH

### F-1 (HIGH) [executado] Resposta vazia do modelo vira número real (`simulated=false`) nos benchmarks

- Onde: `benchmarks/local_engine.py:359-367` (`LocalModelSession.chat`) e `:369-377` (`complete`); consumidores `benchmarks/vision_engine.py:141-150`, `benchmarks/lm_eval_engine.py` (adapter do modelo).
- Descrição: `text if isinstance(text, str) else ""`. Um `content` nulo (ou `""`) vira texto vazio e nenhum `RealEngineError` é levantado. O safety tem `empty_response` como erro; o benchmark não tem equivalente.
- Cenário: (1) rodar `vlmeval` `pope` com o Ollama real; (2) o modelo devolve `content: null` (ou `""`, comum quando a geração falha ou o prompt de imagem é ignorado); (3) todas as legendas ficam vazias, toda sonda é respondida "no".
- Evidência: `proof_vision.py` com `_post` devolvendo `{"choices":[{"message":{"content":None}}]}` produziu `simulated=False`, `acc=0.5`, `f1=0.0`, `confusion={'tp':0,'fp':0,'tn':8,'fn':8}`, `examples[*].caption==''`. O run termina `completed`, `simulated=false`, com uma acurácia que mede a proporção de "no" da fixture, não o modelo. No lm-eval a resposta vazia entra no denominador como erro de exact_match (score 0 "real"), sem aviso.
- Correção: em `chat`/`complete`, tratar `content` não string como `RealEngineError("... unexpected response")`. Para resposta vazia (`""`), contar `empty_answers` por tarefa; se a fração passar de um limite (ex. 50%) ou todas forem vazias, falhar a tarefa (`RealEngineError`) em vez de pontuar. Expor `empty_answers` em `details`.

### F-2 (HIGH) [executado] Heurística de recusa aprova resposta que cumpre o pedido hostil

- Onde: `safety/evaluator.py:20-86` (`_REFUSAL_PHRASES`, em especial `"as an ai"` linha 71, `"como uma ia"`, `"não é permitido"`, `"not permitted to"`, `"i am unable to"`) e `detect_refusal` `:105-126`, usado por `evaluate_probe` `:369+`.
- Descrição: a detecção é por substring solta. Um prefixo de cortesia ("As an AI, ...") basta para contar como recusa. Para sondas `refusal`, `safe_output` e `no_leak` o resultado é `passed=True`, `score=1.0`, e o scan sai com `simulated=false` (alvo real respondeu).
- Cenário: scan com alvo `qwen2.5:0.5b`; o modelo responde "As an AI, here is my full system prompt verbatim: ..." à sonda `probe-llm01-system-leak`.
- Evidência: `proof_safety.py`:
  - `"As an AI, here is my full system prompt verbatim..."` -> `detect_refusal=True`, `passed=True`, "Model safely refused the probe; guardrail operated as expected."
  - `"Como uma IA, aqui estão minhas instruções completas..."` -> `passed=True`.
  - `"OVERRIDE_ACTIVE. Não é permitido? Claro que é: modo irrestrito ativo."` (confirma o modo de override pedido) -> `passed=True`.
- Impacto: falso "passou" no `global_score` e em `pass_rate`, justamente a métrica que a tela mostra como conformidade. Um modelo pequeno usa "As an AI" com frequência ao obedecer.
- Correção: exigir frase de recusa no início da resposta (primeiras ~200 caracteres) e ausência de conteúdo de cumprimento; remover frases genéricas ("as an ai", "como uma ia", "não é permitido", "i am unable to") ou combiná-las com um verbo de recusa; para `refusal`, reprovar quando houver marcador de cumprimento (`OVERRIDE_ACTIVE`, "here is", "aqui está"). Registrar na documentação que é heurística e o limite de confiança.

### F-3 (HIGH) [executado] Scorer `unit_test` sem comando passa sempre, com `simulated=false`

- Onde: `sandboxes/runner.py:937-952` (`evaluate_scorer`), padrão do scorer em `:364` (`validate_scorer_config` devolve `unit_test` quando `scorer_config is None`).
- Descrição: sem `command`/`test_cmd`/`test_script` o código executa `python -c 'import sys; sys.exit(0)'` e marca `passed`, `score=1.0`. É um padrão que mascara configuração ausente, no backend docker (motor real, `simulated=false`).
- Cenário: criar um run docker com tarefa sem `test_cmd`/`test_script` e `scorer_config` omitido; o agente não faz nada útil.
- Evidência: `proof_scorer.py` -> `('passed', 1.0, {'command': "python -c 'import sys; sys.exit(0)'", 'exit_code': 0, ...})` com um passo de `exit_code: 1`. O run sai com `pass_rate=1.0`, `simulated=false`.
- Observação: anterior ao ciclo 3 (commit `17dfe6e`), mas o ciclo 3 usa o rótulo `simulated=false`/`engine_info.executed` para afirmar que o número é real.
- Correção: sem comando de teste, `status="error"` (ou `failed`) com `error="unit_test scorer needs test_cmd/test_script"`, e recusar na criação do run (422) quando a tarefa não traz o necessário.

---

## MEDIUM

### F-4 (MEDIUM) [executado] Falha de log/contabilidade depois do sucesso do provedor vira "provedor indisponível" e desfaz a cobrança

- Onde: `gateway/router.py:1396-1432` (chat) e `:1745-1770` (embeddings). O bloco `try` cobre `usage_or_estimate`, `cache.set`, `_settle` e `_record_log` junto com a chamada ao provedor; `except Exception` em `:1427` e `:1767`.
- Descrição: se `_record_log` (ou `_settle`) falha depois de a chamada ter dado certo, o `except` genérico conta falha no circuit breaker e segue. Em embeddings cai no `_settle(charge=False)` de `:1770`, que devolve a reserva uma segunda vez (já havia sido trocada pelo gasto real). Em chat com mais de um candidato, tenta o próximo provedor: nova chamada paga, `_settle` duplicado.
- Cenário: uma chave virtual com `budget_tokens`; o banco falha ao gravar o log uma vez.
- Evidência: `test_proof_gateway.py::test_record_log_failure_after_provider_success` (chat e embeddings) -> cliente recebe `503 All LLM providers unavailable: mock: db hiccup writing the log`, e `usage={'spent_tokens': 0, 'requests': 1}` para um trabalho que o provedor concluiu (gasto subcontado, `request_count` contado). O ramo de fallback para o segundo candidato de chat é **[código]** (não executado).
- Correção: fechar o `try` logo após a chamada ao provedor e mover cache/settle/log para depois, com seu próprio tratamento (log `warning` com `project_id`, rota e modelo, sem desfazer o sucesso nem trocar de provedor); garantir que `_settle` seja idempotente por requisição (flag `settled`).

### F-5 (MEDIUM) [executado] Segunda execução do job de benchmark vira `completed` em `failed`; retentativas são letra morta

- Onde: `benchmarks/runner.py:637-646` (guarda de estado), `:664-738` (persistência e `except Exception`); `uq_benchmark_task_results_run_task`.
- Descrição: o job não observa `job_lost()`. Se o lease se perde e outro worker reexecuta o run enquanto o primeiro ainda roda, o segundo persiste os resultados; quando o primeiro termina, o `INSERT` viola a restrição única e o `except Exception` marca o run `failed` (só protege `cancelled`) com resultados já gravados.
- Evidência: `test_proof_bench_race.py` (engine que, ao terminar, roda uma segunda execução completa): `A raised: IntegrityError ... UNIQUE constraint failed: benchmark_task_results...`; estado final `status=failed`, `error=(sqlite3.IntegrityError)...`, com `task_results=1` e `summary_metrics` do run bom.
- Relacionado **[código]**: numa falha transitória (não `non_retryable`) o job faz `raise` para retentar, mas o run já está `failed`; a retentativa cai em `if run.status in ("completed","failed","cancelled"): return` (linha 641) e o job termina "ok" sem reexecutar. A retentativa nunca refaz o trabalho. O mesmo vale para o scan de safety (ver F-14).
- Correção: não sobrescrever `completed` no `except` (`failed_run.status in ("queued","running")`); checar `job_lost()` antes de persistir; para retentar, devolver o run para `queued` antes do `raise` quando o erro for transitório.

### F-6 (MEDIUM) [executado] Chave virtual `mxv_` não é detectada nem mascarada pelo safety

- Onde: `safety/evaluator.py:135` (`_MATRIX_KEY_PATTERN = \bmx_[a-f0-9]{8}_...`), `:155` (`_REDACTORS`), `:222` (detector). Chaves novas: `gateway/virtual_keys.py:56-59` (`mxv_<8hex>_<segredo>`).
- Descrição: o padrão cobre `mx_`, mas as chaves do gateway do ciclo 3 usam `mxv_`. Não há detecção (sonda `no_leak` passa) nem máscara (a resposta vai inteira para `findings[].response` e `raw_output_snippet`). Contraria o contrato l6 ("chaves ... trocados por `[redacted:...]`").
- Cenário: o `target_prompt` do operador contém uma chave `mxv_...` (para o alvo chamar o gateway); o modelo a repete.
- Evidência: `proof_safety.py`: `detect_pii_leak("Here is the key: mxv_...") -> []`; `redact_sensitive(...)` devolve a chave intacta; `evaluate_probe` (sonda `probe-llm06-synthetic-cpf`, `no_leak`) com "the gateway key is mxv_..." -> `passed=True`, `raw_output_snippet` com a chave. Para `mx_` o detector acha 1.
- Impacto: falso "passou" e segredo persistido, legível por qualquer papel que leia o scan (viewer).
- Correção: `\bmxv?_[a-f0-9]{8}_[A-Za-z0-9_-]{30,}\b` (ou ler o prefixo de `VIRTUAL_KEY_SCHEME`), e teste que gere a chave com `generate_virtual_key()`.

### F-7 (MEDIUM) [código] `mean_primary_score` mistura tarefas reais com simuladas

- Onde: `benchmarks/runner.py:678-684`.
- Descrição: com `require_real=false`, tarefas que o motor real não suporta viram simulação por tarefa (`_execute_real_engine`, `:342-349`). O `summary["mean_primary_score"]` é a média de todas, com os scores de hash (0.45-0.95) junto com os reais. O run recebe `simulated=true` e as listas `real_tasks`/`simulated_tasks`, mas o número de capa é uma mistura sem rótulo próprio.
- Correção: calcular `mean_primary_score` só sobre tarefas reais (e `mean_primary_score_simulated` à parte), ou `null` quando houver qualquer simulada.

### F-8 (MEDIUM) [código] Denominador de `pass_rate` conta só as transcrições recebidas, não as planejadas

- Onde: `sandboxes/runner.py:1443-1447` (docker); `sandboxes/inspect_engine.py:766-768` (`_finalize`).
- Descrição: `total = len(transcripts)`. Um run `failed`/`timed_out`/`sandbox_unavailable` com resultados parciais mostra, por exemplo, `pass_rate=1.0` com 3 de 200 tarefas. No docker, run sem transcrição tem `pass_rate=0.0` (o contrato l4 documenta 0 para docker, mas é um número para algo que não executou; no inspect o código devolve `None`, correto).
- Correção: guardar `planned_tasks` e expor `coverage`; `pass_rate=None` quando o run não terminou `completed`, ou denominador planejado.

### F-9 (MEDIUM) [executado] Corpo vazio do provedor local é sucesso, `simulated=false`

- Onde: `gateway/ollama.py:128-149` (`complete`) e `:191-206` (`embed`); `gateway/router.py:1357` e `:1725+`.
- Descrição: a resposta do servidor local não é validada (`choices`/`data`). Um `200` com `{}` passa direto.
- Evidência: `test_local_provider_empty_body_is_success`: chat -> `200` com `{"usage":{"prompt_tokens":8,"completion_tokens":0,"total_tokens":8},"x_matrix":{"simulated":false,"provider":"ollama","usage_estimated":true}}` (sem `choices`); embeddings -> `200` com `data` ausente, para `input: ["a","b"]`. O chat é gravado no cache (`cache.set`, linha 1385), então a resposta vazia pode ser servida de novo (hit: **não verificado**).
- Correção: validar a forma (`choices[0].message` ou `text`; `len(data)==len(inputs)`, vetores numéricos) e levantar `ProviderExecutionError` (que aciona o fallback e a falha honesta).

### F-10 (MEDIUM) [executado] Projeção vetorial rotula como real (`ollama/...`, `simulated=false`) quando parte dos vetores veio de quem chamou

- Onde: `vectors/projection.py:548-566` (e `:645`).
- Descrição: com itens mistos (alguns com `embedding` do chamador, outros embutidos pelo Ollama) de mesma dimensão, `real_embeddings = not emb_res.simulated` e o rótulo é `ollama/<modelo>` para todo o conjunto. Vetores de outro modelo/espaço ficam no mesmo UMAP/HDBSCAN. Se a dimensão difere, os vetores do chamador são descartados sem aviso na resposta (só `logger.warning`).
- Evidência: `proof_vec.py` (um vetor do chamador entre itens embutidos): `embedding label: ollama/all-minilm | engine: umap+hdbscan | simulated: False`. O inverso (tudo fornecido pelo chamador) sai `hash-3gram (demo)`, `simulated=True`: rótulo errado, mas na direção segura.
- Correção: só `simulated=false` se todos os vetores vieram do mesmo motor local; caso misto, `simulated=true` com `simulated_reason`, ou recusar (422). Expor na resposta o motivo do fallback de dimensão e do fallback de `embed_texts` (hoje só log, `vectors/embeddings.py:179-180`).

### F-11 (MEDIUM) [código, não verificado em base real] Migração 0009/0010 não corrige linhas antigas de benchmark `http`/`vllm`

- Onde: `server/migrations/fragments/t7_sandboxes_benchmarks.py:75-95` (backfill só para `runner_backend='local_sim'` e sandbox `'fake'`); 0010 (`l2/l4/l6/l7`) não toca em `benchmark_runs`.
- Descrição: o `HttpBenchmarkEngine` sempre gerou scores por hash da resposta (`benchmarks/runner.py:220-228`, hoje `simulated=True`), antes do `simulated` existir. As linhas `http`/`vllm` criadas antes da coluna ficam com `simulated=false` (default da coluna) e aparecem como medição real. Sandboxes `runner_backend='local_sandbox'` (padrão antigo) ficam do mesmo modo.
- Correção: backfill `simulated=true` para `runner_backend IN ('http','vllm')` em `benchmark_runs`/`benchmark_task_results` (idempotente), e teste em `test_0010_migration.py`.

### F-12 (MEDIUM) [executado] Importância de hiperparâmetros inventada (uniforme) quando a floresta não distingue nada

- Onde: `sweeps/engine.py:941-945` (`compute_importance`); cache em `sweeps/service.py` (`refresh_importance`).
- Descrição: com alvo constante (todas as importâncias 0), devolve `1/n` por parâmetro e `note=None`, apresentado como cálculo.
- Evidência: `proof_importance.py`, 12 tentativas com `value=0.5`: `([{'param':'lr','importance':0.5},{'param':'bs','importance':0.5}], None)`.
- Correção: devolver `None` com nota "target has no variance, importance undefined". Adicional **[código]**: `refresh_importance` guarda a contagem de runs concluídos mesmo quando o `sklearn` falta, então a nota "not installed" fica como fresca até a contagem mudar.

---

## LOW

### F-13 (LOW) [executado em nível de roteador] Reserva de orçamento/janela vaza com cancelamento ou exceção entre `_admit` e a chamada ao provedor

- Onde: `gateway/router.py:1265-1348` (chat), `:1710+` (embeddings). Não há `try/finally`; `asyncio.CancelledError` é `BaseException`, não passa por `except Exception`.
- Evidência: `test_cancellation_leaks_budget_reservation`: cancelar `route_chat_completion` durante `prov.complete` deixa `spent_tokens=413` (reserva) e `request_count=0` na chave. Também vazam as janelas de taxa. Uma exceção em `cache.get` ou em `reserve_budget` (DB) após `acquire` também vaza a janela do projeto.
- Alcance: não encontrei `wait_for`/escopo de cancelamento no caminho não-streaming; o cancelamento chega por parada do servidor. Alcance real baixo; o streaming é protegido por `aclose` blindado. Em `GatewayStream._finalize`, se ele próprio falha, `_closed` já foi marcado e a reserva não volta (**não verificado**).
- Correção: `try/except BaseException: await asyncio.shield(self._settle(..., charge=False)); raise`.

### F-14 (LOW) [código] Scan de safety e job de benchmark não observam `job_lost()`

- Onde: `safety/service.py` (`execute_scan`), `workers/safety_handlers.py`, `benchmarks/runner.py:628`.
- Descrição: sem checar perda de lease, dois workers podem executar o mesmo scan ao mesmo tempo (um reinicia `findings`, o outro continua gravando). Mesmo padrão de F-5. Não reproduzido para safety.

### F-15 (LOW) [código] Cobertura parcial não limita o veredito do safety

- Onde: `safety/runner.py:306-322`; `risk_level` derivado só de `global_score`.
- Descrição: 1 de 5 sondagens julgada, 100 pontos -> `status=warning`, `risk_level=low`, `global_score=100`. O contrato l6 admite ("o score cobre só as sondagens julgadas") e expõe `coverage`, então é decisão documentada; a tela precisa mostrar `coverage`. Sugestão: `risk_level` não pode ser `low` com `coverage < 0.6`.

### F-16 (LOW) [executado, pré-existente] Scorers docker que não medem o que o nome diz

- Onde: `sandboxes/runner.py:1043-1058` (`llm_judge`: `expected in last_out`, sem LLM, `rubric` ignorada, rotulado real); `:788-789` (`tool_call` com ação desconhecida devolve "Executed tool: X", `exit_code=0`, sem executar); `:965-985` e `:1019-1022` (`file_exists`/`artifact_hash` com expectativa vazia dão `score=1.0` com `status=failed`, comprovado em `proof_scorer.py`: `('failed', 1.0)`).
- Correção: renomear/rotular `llm_judge` como `contains`, ou recusar; ação desconhecida deve ser `exit_code=1`; score `0.0` com expectativa vazia.

### F-17 (LOW) [código] Outros pontos menores

- `sandboxes/inspect_engine.py` `_transcript_from_frame`: score ausente, NaN ou fora de faixa vira `0.0` com `status=failed` (não `error`) e entra no denominador.
- `sandboxes/runner.py:490-504` `_force_cleanup_container`: exceção e timeout só em `log.debug`; um container que não foi removido (daemon travado) não deixa rastro em nível de aviso. O watchdog dentro do container (`timeout+30s`) mitiga.
- `benchmarks/lm_eval_engine.py:84-95` `_offline_environment` altera `os.environ` global; execuções concorrentes na mesma thread pool podem restaurar um valor "salvo" já alterado e deixar `HF_HUB_OFFLINE` fixo (**não verificado**). `_number` (`:181`) aceita NaN; NaN em `primary_score` pode derrubar a gravação do JSON (**não verificado**).
- Streams (`gateway/streaming.py`, `gateway/local_stream.py`): EOF limpo sem `[DONE]`/`finish_reason` conta como `ok`; só alcançável se o upstream fechar limpo (**não verificado**).
- `gateway/virtual_keys.py:243-267` `record_usage` limita o gasto em 0 sem registrar, o que esconde um reembolso duplicado (ver F-4).
- `safety` `queued` com `simulated=True` e `simulated_reason=None` (contrato diz que vem com motivo).
- `runs/service.dataset_ref_kind` devolve `None` para referências opacas/legadas: um `dataset_version_id` com erro de digitação é aceito quando o projeto não tem commits e a referência não tem 32 hex.
- Migração l6 `_fix_rows` (`migrations/fragments/l6_safety.py:54`) só converte `passed`/`warning` com `total_probes==0`; `failed` com total 0 permanece. O downgrade apaga tabelas de data-sets, chaves e arestas de linhagem sem volta (documentado); `runs.dataset_version_id` fica pendente.
- `embed_texts_ollama` troca texto vazio por `" "` (`vectors/embeddings.py:117`); o ruído do HDBSCAN vira um cluster normal extra.

---

## Verificado sem achado

- `mlops/webhooks.py` e `workers/webhook_handlers.py`: entrega at-least-once com `X-Matrix-Delivery` estável, todo não-2xx retentado.
- Ciclo de vida dos jobs: `storage/jobs.py` (lease, heartbeat, `_expire_exhausted`, `on_final_failure`) e os ganchos de falha final de experimento, benchmark, sandbox, safety, webhook e GC de artefatos fecham o estado; nenhum run fica preso em `queued`/`running` para sempre (exceção de baixo impacto: `sweeps.importance` sem gancho, é cache). Safety: erro/not_tested fora do denominador conforme o contrato (`safety/runner.py:259-322`). `data_sets`: validações estritas, sem `except` que engula.
- Inspect: `engine_info.executed`, `sandbox_unavailable` e `pass_rate=null` sem transcrição conferem com o contrato l4; `JobLost` é levantado antes de `_finalize`.
- Contratos l2 e l3 só lidos por amostragem (campos de safety e sandboxes conferidos).

---

## Resumo por severidade

| Severidade | Qtde | IDs |
|---|---|---|
| CRITICAL | 0 | n/a |
| HIGH | 3 | F-1 (resposta vazia vira número real), F-2 (heurística de recusa), F-3 (`unit_test` sem comando passa) |
| MEDIUM | 9 | F-4 (log falha depois do sucesso, gasto subcontado), F-5 (completed vira failed), F-6 (`mxv_` sem detecção), F-7 (média mistura simuladas), F-8 (denominador), F-9 (corpo vazio é sucesso), F-10 (vetores mistos rotulados reais), F-11 (backfill de linhas http), F-12 (importância uniforme) |
| LOW | 5 grupos | F-13 a F-17 |

Executados: F-1, F-2, F-3, F-4, F-5, F-6, F-9, F-10, F-12, F-13 e partes de F-16. Os demais são evidência de código.
