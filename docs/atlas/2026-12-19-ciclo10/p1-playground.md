# P1 · Playground lado a lado (AND-122)

`ATLAS · feature · core · C3 → execução, testes, PR`

## O que entrou
- `POST /api/v1/playground/runs` (member): o mesmo pedido em até 4 modelos pelo gateway. A origem pode ser:
  - `span` (`trace_id`, `span_id`): as mensagens do span (`input_messages`; senão o `input` como `{"messages": [...]}` ou como uma mensagem do usuário) e as variáveis gravadas em `llm.prompt_template.variables`;
  - `prompt` (`name` e `version` ou `label`; sem os dois, a última versão), renderizado com `variables` por cima das do span;
  - `messages` dadas na hora; com `span`, ficam ligadas a ele (o span editado).
- Cada modelo devolve `output`, `prompt_tokens`, `completion_tokens`, `total_tokens`, `latency_ms`, `ttft_ms`, `simulated`, `served` (para `matrix/<modelo>@<alias>`), `status` (`ok`, `error`, `timeout`) e o erro sanitizado. Um modelo que falha ou estoura o tempo não derruba os outros.
- `temperature` e `max_tokens`: o pedido, senão o `config` do prompt, senão os parâmetros do span.
- `GET /api/v1/playground/runs` (filtros `trace_id`, `span_id`) e `GET /api/v1/playground/runs/{id}` (viewer).
- `POST /api/v1/playground/runs/{id}/cases` (member): salva a rodada como item de dataset ligado ao span de origem (`source_trace_id`, `source_span_id`), com `result_index` (a resposta daquele modelo vira o esperado) ou `expected_output` à mão. O contexto recuperado do trace entra como no "adicionar do span".
- Tabela `playground_runs` (migração 0023, fragmento `p1_playground`).

## Regras
- **Só modelos locais.** Aceita uma tag do Ollama liberada pelo operador, `ollama/<nome>`, `local` ou `matrix/<modelo>@<alias>`, e provedores marcados como simulados (`mock` e os falsos dos testes, que voltam com `simulated: true`). `openai`, `anthropic` ou um nome que cairia neles dá 422 antes de qualquer chamada.
- **Um modelo por vez** por padrão (o Ollama no Mac atende uma chamada por vez, Ciclo 7). `MATRIX_PLAYGROUND_MAX_PARALLEL` (1 a 4) libera paralelo.
- **Limite de tempo por modelo:** `timeout_seconds` no pedido, limitado por `MATRIX_PLAYGROUND_TIMEOUT_SECONDS` (padrão 120 s, máximo 600 s).
- Cada chamada passa pelo caminho normal do gateway (admissão, limites, log com rota `/api/v1/playground/runs`, circuit breaker), em streaming para medir o TTFT; um provedor sem streaming é chamado sem ele e fica sem TTFT. A rota não segura sessão de banco enquanto os modelos respondem.

## Testes
- `tests/test_p1_playground.py`: dois modelos falsos pelo gateway, span de origem, prompt com as variáveis do span, mensagens editadas, falha e queda no meio do stream de um modelo sem derrubar os outros, tempo esgotado, fila de um por vez e paralelo pelo operador, recusa de provedor pago antes de chamar, salvar como caso ligado ao span, isolamento por projeto e papéis, limpeza ao apagar o projeto, e o caminho local (tag do Ollama e `matrix/demo@champion`) contra um servidor local falso.
- `tests/test_0023_migration.py`: 0022 → 0023 → 0022 → 0023 em SQLite e PostgreSQL, SQL offline.
- `tests/test_p1_playground_live.py` (`engines`): dois modelos locais reais lado a lado; pula sem Ollama.

## Fica para o Mac (V1, AND-128)
- Rodar o playground com `qwen2.5:7b` e um `@champion` servido, no Ollama nativo com Metal: saída, tokens, latência e TTFT de cada um.
- Medir a memória com juiz e candidato carregados juntos e confirmar que um modelo por vez é o padrão certo.
- Salvar uma rodada como caso e conferir o item ligado ao span no inspector.

A tela fica na W1 (AND-126).
