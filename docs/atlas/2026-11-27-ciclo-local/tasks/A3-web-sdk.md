# A3 — L9 web e SDK: pendências e telas novas

Linear: AND-53 · nível **C3** · `[design]` · Antigravity: `pro` + design-director · Depende de AND-44 (C2), AND-48 (C4), AND-49 (C5), AND-50 (C6): as APIs precisam estar no branch. Leia [divisao.md](../divisao.md), [plan.md](../plan.md) (L9) e `docs/atlas/2026-11-17-reconciliacao/audit-final.md`. Branch: `feat/ciclo3-antigravity` (integre antes o que o Claude publicou).

## Fazer
1. Pendências MEDIUM do `audit-final.md` que tocam `apps/web` e `sdk/python`:
   - web: `unstable_rethrow(err)` nos `try/catch` das páginas (models, training, sweeps, lineage, benchmarks, sandboxes, safety, datasets); trocar `.catch(() => null/[])` por estado de erro visível (itens 5 a 8); `normalizeImportance` com a chave certa (item 10); remover métricas sintéticas de `benchmarks.ts` e `vectors.ts` (item 11); N+1/waterfalls de `/training` e `/datasets/[id]` (item 16); linhagem com fila sem `shift()` (item 17).
   - SDK: não engolir 4xx em `Run.finish`/`sweeps.py` e repassar os parâmetros descartados (item 12); `poll_paused` com teto e `_sync_pruning` uma vez por `on_log` (item 18).
2. `cd apps/web && npm audit`: zerar alta e crítica sem forçar major quebrando o build; documente o que sobrar.
3. Telas novas: chaves virtuais do gateway (`mxv_`), streaming SSE do chat, **selos dos motores reais** (`simulated=false` mostra "motor real", `true` mostra "simulado", com texto acessível e não só cor) e `/data-sets`.
4. Estados de loading/vazio/erro; WCAG 2.2 AA; sem `loading.tsx` e sem `<Suspense>` sem `key` com `searchParams`.

## Pronto quando
`cd apps/web && npx tsc --noEmit && npx vitest run && npx next build` verdes; `cd sdk/python && uv run pytest -q` verde; axe nas telas novas; capturas em `docs/atlas/2026-11-27-ciclo-local/screenshots/` (claro e escuro); commits por caminho, sem push.
