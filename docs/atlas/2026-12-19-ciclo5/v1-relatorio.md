# V1 (AND-82) — `make verify-local` no Mac com o ciclo 5

Executado em 2026-12-19 no Mac, a partir do `main` (fccf5bb), branch `claude/ciclo5-v1-mac`. Docker Desktop estava parado e foi ligado; Ollama nativo em `127.0.0.1:11434`.

## Resultado

| Passo | Resultado |
|---|---|
| `make verify-local` (1ª execução) | 9 de 10 passos; pytest com **25 falhas** (2971 passaram, 2 pulados) |
| `make verify-local` (2ª, depois da correção) | **10 de 10**: 2996 passaram, 2 pulados permitidos, `check_skips --strict-local` com 0 inesperados, `ruff` limpo, compose OK, Ollama chat e embedding OK (`embed_dim=384`) |
| `make demo` | **7 de 7 critérios** (depois de duas correções locais, abaixo) |
| Playwright em modo real (`run_e2e_reconciliation.py`, PG + ClickHouse reais) | 1 passou |
| Playwright mock com axe WCAG 2.2 AA (`a3-flows`, `judge-calibration`, `judge-provenance`) | 10 passaram (a 1ª execução teve 2 falhas de axe no E3, corrigidas) |
| Web: `tsc`, Vitest, `next build` | limpos; 62 arquivos, 676 testes |

## O que quebrou e como foi resolvido

1. **25 testes do servidor** (9 módulos). O `verify-local` exporta `MATRIX_LOCAL_MODEL_ENDPOINTS` e `MATRIX_LOCAL_LLM_URL` para os testes ao vivo, o que torna o juiz padrão um Ollama; os módulos que testam o juiz heurístico padrão assumiam o contrário. Correção: fixture `_no_ambient_local_model` em `server/tests/conftest.py` para esses módulos.
2. **`make demo`, PostgreSQL**: `CREATE DATABASE` falhava com "collation version mismatch" no `template1` (volume criado com outra glibc). Correção local: `ALTER DATABASE template1 REFRESH COLLATION VERSION` (e `postgres`). Não é mudança de código.
3. **`make demo`, ClickHouse**: `verify_mvp.py` usava `http://localhost:8123` sem credencial, mas o compose exige `CLICKHOUSE_PASSWORD`. Correção: `_clickhouse_url()` lê a senha de `deploy/.env`.
4. **E3 na web (axe)**: contraste do chip "n/a" e do auto-refresh (`text-zinc-500` → `400`) e região rolável da tabela de variantes sem foco (`tabIndex`, `role="region"`, `aria-label`). `judge-provenance.spec.ts` entrou no job `web` do CI; antes nunca rodava lá.

## Fora do escopo desta execução

- Z1-L6 (skips de Docker de `test_sandboxes_hardening` fora de `DOCKER_SKIPS`): o `--strict-local` não acusou nada, então não há o que corrigir.
- `localhost` → `::1` no Ollama: os testes ao vivo passaram com `127.0.0.1`; o caminho `localhost` está coberto pelos testes da S1, não por uma chamada real nesta execução.
- Imagens do compose por digest: `check_compose.py` OK; não houve `docker compose pull` por digest nesta execução.
