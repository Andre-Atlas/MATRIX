# A1 — L5 vetores: embeddings do Ollama e UMAP/HDBSCAN reais

Linear: AND-46 · nível **C3** · Antigravity: `pro` · Sem dependências. Leia [divisao.md](../divisao.md), [plan.md](../plan.md) (L5) e `docs/adr/016-tudo-local-ollama.md`. Branch: `feat/ciclo3-antigravity`.

## Fazer
1. Em `server/src/matrix_server/vectors/`, gere embeddings reais com o Ollama (`all-minilm`, 384 dimensões) usando `local_model_client` e `resolve_local_model_base_url` de `matrix_server.egress.local_models`. Nunca abra conexão direta com `httpx` para o Ollama: a exceção de egress só vale por esses helpers.
2. Troque a projeção demo por UMAP e o agrupamento por HDBSCAN reais (extra opcional, ex. `vectors-engines` no `pyproject`; no Mac exige `libomp`).
3. `simulated=false` só quando o motor real rodou. Sem Ollama (`local_llm_available()` falso), use o caminho determinístico atual e marque `simulated=true`.
4. Corrija o N+1 de `api/vectors.py:68-76` e `245-268` (até 400 chamadas `store.get_trace`): busque os spans em lote. Corrija também o `O(Q*D)` de `projection.py:355-370` (calcule o embedding de cada documento uma vez).
5. Remova as métricas sintéticas de fallback do web só se A3 ainda não o fez; não toque em `apps/web` aqui.

## Não fazer
Migração direta (só fragmento em `server/migrations/fragments/`), mudanças fora de `vectors/` e `api/vectors.py`, PR ou `main`.

## Pronto quando
`cd server && uv run pytest tests -k vectors -q` verde em banco próprio (`matrix_test_c`); `uv run ruff check src tests` limpo; teste com o Ollama real marcado para pular só com motivo explícito quando `local_llm_available()` for falso; commit `feat(vectors): ...` por caminho, sem push.
