# Ciclo 6 — Fila e gateway firmes, banco sem superusuário e dependências em dia

`ATLAS · fix+refactor · arquitetura, dados, auditoria, design · standard → plano, execução por tarefas, revisão, auditoria final · lanes: arquitetura, dados, auditoria, design`

## Contexto
O Ciclo 5 fechou tudo o que roda na nuvem (K0, J1, J3, J4, D1, D2, S1, T1, T2, O1 e Z1 mesclados no `main`, `fccf5bb`). A auditoria final ([auditoria-final-z1.md](../2026-12-19-ciclo5/auditoria-final-z1.md)) terminou com 0 CRITICAL e 0 HIGH abertos e deixou um backlog com destino. Este ciclo pega o que pode andar sem o André e sem o Mac:

1. **Lease do job decidido por quem o recebe** (K1, AND-84, Z1-M3 do ciclo 4): um worker de lease curto rouba jobs saudáveis de outro e, na última tentativa, marca `failed` um job que ainda roda. Junto, Z1-L14 do ciclo 4: job devolvido à fila no desligamento continua no processo que sai, e `attempts-1` faz um job que sempre estoura o prazo nunca esgotar tentativas.
2. **Gateway com 5 a 10 idas ao banco por requisição** (resto do R-10, K3, AND-86): `pool_pre_ping` no caminho quente e `_admit`/`_settle`/`_record_log` em transações separadas; cache do gateway sem teto em bytes (resto do Z1-L11 do ciclo 4).
3. **Resíduos do Z1 do Ciclo 5** (Z1-L1 a Z1-L5) e `/vectors/drift` (Z1-L1 do ciclo 4): contagem do alerta de `not_evaluated` varre `scores`; motivo do `NotEvaluatedBadge` em `aria-label`; valores fixos na linha do tempo do drift; "I cannot share…" não conta como recusa; testes do worker da R1 com `time.sleep`; drift com papel VIEWER e cache contornável variando janelas.
4. **PostgreSQL com superusuário** (S-6, K4, AND-87): o compose usa o superusuário do contêiner; uma role de aplicação sem superusuário pede dois URLs (migração e aplicação).
5. **Majors adiados na O1** (PR #11): `next` 16 (traz o conserto oficial do `postcss` que hoje vem por `overrides`), `tailwindcss` 4, `jsdom` 31 e `typescript` 7. Junto, `sqlitedict` 2.1.0 sem correção (PYSEC-2026-1939, só na extra `engines`, via `lm-eval` 0.4.13).

**Fora deste ciclo, como pendências do Ciclo 5** (não bloqueiam o Ciclo 6): J2 (AND-79, download do modelo maior e revisão das 24 notas humanas), T3 (AND-81, disparo do job `engines`), V1 (AND-82, `make verify-local` no Mac, com a V2 do ciclo 4 e o Z1-L6) e K2 (AND-85, decisão sobre o limite de projetos). Ficam na lista de aprovações em lote do André. O que este ciclo mudar no compose e no banco entra na conferência da V1.

**Regras que continuam valendo:** tudo local, sem custo de deploy, nuvem ou API paga. Cada fase num branch próprio com PR; o PR é mesclado quando o CI inteiro passa (regra do André de 2026-12-19). Aprovações que forem mesmo necessárias vão para o lote no fim. Commit por caminho.

## Decisões de arquitetura
1. **Lease gravado por quem segura o job.** `lease_expires_at` é gravado no claim e em cada heartbeat com o lease do worker que segura o job; o claim compara só esse campo com `now`. Nenhum worker usa o próprio `MATRIX_WORKER_LEASE_SECONDS` para julgar o job de outro.
2. **Migração 0015 é da F1.** Ela leva também o índice `scores (project_id, name, created_at)` do Z1-L1. Outras fases que precisarem de schema entregam fragmento em `server/migrations/fragments/`.
3. **Duas credenciais de banco.** `MATRIX_DATABASE_URL` vira a role da aplicação (sem superusuário, sem `CREATEROLE`, dona de nada); `MATRIX_MIGRATION_DATABASE_URL` é a role dona do schema, usada só pelo Alembic. Sem a segunda, o comportamento atual continua, com aviso no `check_compose.py`.
4. **Majors um de cada vez,** na ordem Next 16 → Tailwind 4 → jsdom/TypeScript, cada um no seu PR, porque todos mexem em `package.json` e no lock. TypeScript 7 só entra se estiver estável e o `tsc` e o `next build` passarem; se não, fica registrado como "não agora", com o motivo.

## Tarefas
| # | Tarefa | Onde roda | Lane | Nível | Modelo/esforço |
|---|---|---|---|---|---|
| F1 | Lease gravado por quem segura o job (K1); job liberado no desligamento sem órfãos e com tentativas que esgotam (Z1-L14 do ciclo 4); migração 0015 com o índice de `scores` (Z1-L1) | Nuvem (PG no CI) | `[data]` | C4 | opus/medium + database-reviewer |
| G1 | Gateway: menos idas ao banco por requisição (resto do R-10) e teto em bytes do cache, com benchmark antes e depois | Nuvem | `[arch]` | C4 | opus/medium |
| W1 | Resíduos do Z1 do Ciclo 5: Z1-L2 a Z1-L5; `/vectors/drift` com MEMBER e janelas restritas (Z1-L1 do ciclo 4) | Nuvem | `[core]` | C3 | sonnet/medium + a11y |
| B1 | PostgreSQL sem superusuário (S-6): role de aplicação, dois URLs, compose, `check_compose.py`, CI e `docs/local.md` | Nuvem (PG no CI); conferência no Mac entra na V1 | `[data]` | C4 | opus/medium + segurança |
| U1 | Next 16 com o React compatível; tirar o `overrides` do `postcss` | Nuvem | `[arch]` | C4 | opus/medium |
| U2 | Tailwind 4: migração da configuração e revisão visual das telas principais | Nuvem | `[design]` | C3 | sonnet/medium + design-director + a11y |
| U3 | jsdom 31; TypeScript 7 se estável (ou registro do motivo); `sqlitedict` reavaliado contra a versão atual do `lm-eval` | Nuvem | `[core]` | C3 | sonnet/medium |
| Z1 | Auditoria final, relatório e PR | Nuvem | `[audit]` | C5 | opus/high |

## Critério de pronto
- **F1:** teste com dois workers de lease diferente não rouba job saudável; job liberado no desligamento não deixa contêiner órfão e esgota tentativas; 0015 sobe e desce em SQLite e PG (jobs `migrations`); database-reviewer sem HIGH; CI verde.
- **G1:** benchmark de idas ao banco por requisição no relatório, antes e depois; teste que falhava antes para o teto em bytes; CI verde.
- **W1:** cada item com teste que falhava antes; axe em `moderate` sem apontar o badge; drift sem VIEWER e sem janelas livres; CI verde.
- **B1:** com as duas URLs, a aplicação sobe sem superusuário e o Alembic migra com a dona; sem a segunda URL, nada quebra e o `check_compose.py` avisa; revisão de segurança sem HIGH; CI verde.
- **U1:** `next build`, `tsc`, Vitest e e2e (Playwright e axe) verdes; `npm audit` sem vulnerabilidade e sem o `overrides` do `postcss`.
- **U2:** e2e e axe verdes; capturas das telas principais antes e depois no PR, sem regressão visual sem explicação.
- **U3:** Vitest verde com jsdom 31; TypeScript 7 adotado com `tsc` e `next build` verdes, ou motivo registrado no ledger; `sqlitedict` corrigido, trocado ou com o motivo de continuar ignorado atualizado no `audit.yml`.
- **Z1:** zero CRITICAL e HIGH abertos, relatório em `docs/atlas/2026-12-19-ciclo6/`, backlog com destino.

## Ordem
1. F1 ∥ G1 ∥ W1 ∥ B1 ∥ U1 (cinco em paralelo, módulos disjuntos: fila e worker; gateway; evals, web dos alertas e vetores; deploy e config do banco; dependências da web).
2. U2 depois de U1 e W1 (Tailwind mexe nas classes das telas que a W1 toca).
3. U3 depois de U2.
4. Z1 depois de todas.

| Tarefa | Bloqueada por |
|---|---|
| F1, G1, W1, B1, U1 | — |
| U2 | U1, W1 |
| U3 | U2 |
| Z1 | todas as outras |

## Riscos
- **F1 mexe em fila e schema:** é a fase de maior risco de regressão. Roda primeiro, com testes de concorrência e os jobs de migração.
- **B1 muda como o banco sobe:** a nuvem só prova no CI; o compose de verdade é conferido na V1, no Mac.
- **Majors da web:** Next 16 e Tailwind 4 podem quebrar telas sem quebrar teste. Por isso U2 exige capturas antes e depois.
- **Ordem de corte:** U3, depois U2.

## Nenhuma fase só do Mac
Todas as fases rodam na nuvem. O que precisa do Mac (V1 com o compose novo e o banco sem superusuário) fica na V1 do Ciclo 5, na lista de aprovações.

## Linear
Projeto **MATRIX · Ciclo 6 — fila, gateway, banco sem superusuário e dependências**. K1, K3 e K4 do Ciclo 5 passaram para este projeto como F1, G1 e B1.

| Tarefa | Issue |
|---|---|
| F1 | AND-84 |
| G1 | AND-86 |
| W1 | AND-88 |
| B1 | AND-87 |
| U1 | AND-89 |
| U2 | AND-90 |
| U3 | AND-91 |
| Z1 | AND-92 |
