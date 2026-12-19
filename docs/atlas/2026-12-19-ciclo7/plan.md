# Ciclo 7 — Operação local: backup, métricas da plataforma, carga e SDK TypeScript

`ATLAS · feature+ops · arquitetura, operação, auditoria, design · standard → plano, execução por tarefas, revisão, auditoria final · lanes: arquitetura, auditoria, design`

## Contexto
O Ciclo 5 fechou por inteiro (nuvem e Mac: V1, J2 e T3 mesclados) e o Ciclo 6 está no fim: F1, G1, W1, B1, U1 e K2 no `main` (`502527a`); rodam a U2 (Tailwind 4, PR #37) e a troca do juiz padrão para `qwen2.5:7b`; faltam a U3 (AND-91) e o Z1 (AND-92). A pedido do André (2026-12-19 13h44), o Ciclo 7 é planejado agora e começa enquanto o Ciclo 6 termina.

O backlog de auditoria está quase vazio. O que sobra:

1. **Resíduos do Ciclo 6:** G1 deixou a autenticação da chave virtual numa transação própria e o caminho "todos os provedores falharam" acertando e registrando em duas (`g1-relatorio.md`); F1 deixou `lease_expires_at` preenchido em cancelamentos e o lease no relógio de cada host (`f1-relatorio.md`); B1 aceitou API e worker como superusuário quando falta `POSTGRES_APP_PASSWORD` (`b1-revisao-seguranca.md`). O Z1 do Ciclo 6 ainda vai somar o que achar.

Por isso o ciclo abre uma frente nova, de operação, com lacunas conferidas no `main`:

2. **Sem backup nem restauração.** Não há `make backup`/`make restore` nem guia para PostgreSQL, ClickHouse e RustFS; perder o volume é perder tudo.
3. **A plataforma não mede a si mesma.** Não há `/metrics` (Prometheus) para HTTP, fila de jobs, vagas do worker, gateway e juiz; só há os números que o gateway calcula sobre os próprios logs (M1 do Ciclo 4).
4. **Sem teste de carga.** Os benchmarks existentes (`bench_gateway_roundtrips.py`, `bench_online_evals.py`) medem uma requisição ou uma consulta; ninguém mediu vazão e p99 com concorrência no gateway e na ingestão OTLP.
5. **SDK só em Python.** O blueprint pede "SDK unificado leve (Python / TS)"; `sdk/` só tem `python`.

**Regras que continuam valendo:** tudo local, sem custo. Cada fase num branch próprio com PR, mesclado quando o CI inteiro passa. Aprovações que forem mesmo necessárias vão para o lote no fim (regra do André de 2026-12-19). Nenhuma fase deste ciclo toca `apps/web/` antes de a U3 e o Z1 do Ciclo 6 terminarem.

**Migrações:** o `main` está na 0015. A 0016 pode ser usada pela troca do juiz. Nenhuma fase planejada aqui precisa de schema; se precisar, usa a próxima livre depois de rebasear no `main`.

## Decisões de arquitetura
1. **Backup lógico e portátil.** PostgreSQL por `pg_dump -Fc` com a role dona do schema; ClickHouse por `BACKUP ... TO Disk` (ou export em Native por tabela, se o disco de backup não estiver configurado); RustFS por cópia do bucket. Um manifesto com versões, revisão do Alembic e checksums acompanha cada backup. A restauração recusa backup de revisão de schema mais nova que o código.
2. **`/metrics` fechado por padrão.** Desligado sem `MATRIX_METRICS_TOKEN`; com ele, exige `Authorization: Bearer`. Sem rótulos de alta cardinalidade (nada de `project_id`, chave ou modelo livre nos rótulos). API e worker expõem cada um o seu.
3. **SDK TypeScript mínimo e sem dependências pesadas.** `fetch` nativo, ESM, tipos gerados do contrato OpenAPI do servidor; cobre tracing (OTLP/OpenInference), prompts, data-sets e experimentos. Publicação em registro público fica fora do ciclo (seria ação pública, pede o André).
4. **Carga reproduzível.** Script em Python (sem serviço externo) com provedor mock do gateway; relatório com vazão, p50, p95 e p99 por cenário, e uma linha de base versionada para comparar ciclos.

## Tarefas
| # | Tarefa | Onde roda | Toca a web? | Lane | Nível | Modelo/esforço |
|---|---|---|---|---|---|---|
| H1 | Backup e restauração local: `make backup`/`make restore`, manifesto, guia em `docs/local.md`, prova no job `deploy` do CI (backup, volume novo, restauração, `verify_mvp`) | Nuvem (CI); prova real no Mac na V1 | Não | `[arch]` | C4 | opus/medium + database-reviewer |
| M1 | `/metrics` Prometheus na API e no worker: HTTP, fila e idade dos jobs, vagas do worker, gateway (requisições, erros, cache), juiz (chamadas, `not_evaluated`, latência); token obrigatório | Nuvem | Não | `[arch]` | C4 | opus/medium + segurança |
| X1 | SDK TypeScript em `sdk/typescript`: cliente, tracing OTLP/OpenInference, prompts, data-sets e experimentos; testes contra o servidor no CI | Nuvem | Não (pacote novo) | `[core]` | C4 | opus/medium |
| C1 | Teste de carga local do gateway (provedor mock) e da ingestão OTLP, com linha de base em `docs/atlas/2026-12-19-ciclo7/` e um smoke curto no CI | Nuvem; rodada com Ollama no Mac na V1 | Não | `[core]` | C3 | sonnet/medium |
| R1 | Resíduos do Ciclo 6 (G1, F1, B1 acima) e triagem do backlog do Z1 do Ciclo 6, com destino para cada item | Nuvem | Talvez (o que o Z1 achar) | `[core]` | C4 | opus/medium |
| W1 | Tela de operação na web: saúde da API e do worker, fila e vagas, último backup, erros do gateway e do juiz, a partir de `/metrics` e `/ready` | Nuvem | Sim | `[design]` | C3 | sonnet/medium + design-director + a11y |
| V1 | `make verify-local` no Mac com os Ciclos 6 e 7: Tailwind 4 e Next 16 de verdade, backup e restauração no compose real, carga com Ollama, SDK TS contra o servidor local | **Só Mac** | — | `[core]` | C3 | sonnet/medium |
| Z1 | Auditoria final, relatório e PR | Nuvem | — | `[audit]` | C5 | opus/high |

## Critério de pronto
- **H1:** no CI, backup → volume novo → restauração → `verify_mvp` verde; restauração recusa backup de schema mais novo; manifesto com checksums conferido; database-reviewer sem HIGH.
- **M1:** sem token, `/metrics` responde 404; com token errado, 401; os nomes e rótulos estão listados em `docs/` e cobertos por teste; nenhum rótulo com `project_id`, chave ou modelo livre; revisão de segurança sem HIGH.
- **X1:** `npm test` do SDK verde; teste de integração contra o servidor no CI (trace enviado aparece na API; prompt lido; experimento criado); tipos gerados do OpenAPI e conferidos no CI.
- **C1:** relatório com vazão e p50/p95/p99 de pelo menos 4 cenários (chat sem cache, chat com cache, stream, ingestão OTLP), com concorrência declarada; smoke no CI em menos de 2 minutos.
- **R1:** cada resíduo com teste que falhava antes; tabela de destino de cada item do Z1 do Ciclo 6 no plano.
- **W1:** Vitest, Playwright e axe (incluindo `moderate`) verdes; campo ausente aparece como "—".
- **V1:** `make verify-local` termina em OK; backup e restauração provados no compose real; números da carga com Ollama no relatório.
- **Z1:** zero CRITICAL e HIGH abertos, relatório em `docs/atlas/2026-12-19-ciclo7/`, backlog com destino.

## Ordem
1. **Já, em paralelo com o fim do Ciclo 6:** H1 ∥ M1 ∥ X1 ∥ C1. Nenhuma toca `apps/web/`, as dependências da web ou os arquivos da U2, da U3 e do Z1 do Ciclo 6. H1 e X1 acrescentam jobs ao `ci.yml`: quem mesclar depois traz o `main` antes.
2. R1 depois do Z1 do Ciclo 6 (AND-92), porque o Z1 pode mexer no gateway e na fila.
3. W1 depois de M1, H1, U3 (AND-91) e Z1 do Ciclo 6.
4. V1 no Mac, depois de todas as fases de nuvem.
5. Z1.

| Tarefa | Bloqueada por |
|---|---|
| H1, M1, X1, C1 | — |
| R1 | Z1 do Ciclo 6 (AND-92) |
| W1 | M1, H1, U3 do Ciclo 6 (AND-91), Z1 do Ciclo 6 (AND-92) |
| V1 | H1, M1, X1, C1, R1, W1 |
| Z1 | todas as outras |

## Riscos
- **Restauração destrói dados:** `make restore` pede confirmação explícita (`CONFIRM=1`) e só roda contra o compose local.
- **`/metrics` vaza informação:** por isso fica desligado sem token e sem rótulos de alta cardinalidade.
- **SDK TS cresce demais:** o escopo fica nos quatro módulos acima; o resto entra no backlog.
- **Números de carga na nuvem não valem como absolutos:** servem para comparar ciclos; os números de referência saem do Mac na V1.
- **Ordem de corte:** W1, depois C1.

## Triagem do backlog do Z1 do Ciclo 6 (R1, AND-97)

Cada item que a auditoria final do Ciclo 6 (`docs/atlas/2026-12-19-ciclo6/auditoria-final-z1.md`) e as fases do
Ciclo 7 deixaram, com o destino. As correções da R1 têm teste que falhava antes.

| Item | Achado | Destino |
|---|---|---|
| G1-L2 | Busca da chave virtual em transação própria; "todos os provedores falharam" em duas transações | Corrigido na R1, PR #57: busca em autocommit, devolução e linha `ERROR` numa transação |
| G1-L3 | Janela do projeto travada 1 a 2 idas a mais | Corrigido na R1, PR #57: janela do projeto é o último comando da admissão e do acerto; ordem das recusas mantida |
| G1-L4 | Sem `pool_pre_ping`, 500 na primeira requisição depois de reiniciar o PostgreSQL | Aceito; registrado em `docs/local.md` (PR #57) |
| F1-L1 | Job que passa do `release_wait` voltava à fila enquanto o processo ainda o rodava; contêiner órfão | Corrigido na R1 (PR da fila): fica `running` até o lease vencer; o worker remove os contêineres de sandbox que ainda segura antes de sair |
| F1-L2 | Lease no relógio de cada máquina | Corrigido na R1 (PR da fila): no PostgreSQL, claim, heartbeat, falha, devolução e `enqueue` usam o relógio do banco |
| F1 (cancelamento) | Cancelamento deixava `lease_expires_at` | Corrigido na R1 (PR da fila): `jobs.cancel_queued` limpa lease e dono |
| B1 | Sem `POSTGRES_APP_PASSWORD`, API e worker como superusuário | Corrigido na R1 (PR da fila): o `make up` gera a senha quando a linha falta; linha vazia só avisa (escolha explícita); `docker compose` direto segue a regra antiga |
| B1-L1 | `matrix_app` cria tabela temporária (`TEMPORARY` de `PUBLIC`) | Corrigido na R1 (PR da fila): `REVOKE TEMPORARY` de `PUBLIC` e da role; teste no PostgreSQL e checagem no job `deploy` |
| J-L5 | `make llm-pull` ignorava `MATRIX_JUDGE_MODEL` e baixava o juiz com provedor remoto | Corrigido na R1 (PR da fila) |
| H1 | Teste de prontidão instável (contagem de threads do processo) | Corrigido na R1 (PR da fila): conta as threads da checagem pelo nome e as consultas enviadas |
| C1, item 3 | Piso de ~200 ms da ingestão OTLP no ClickHouse | Resolvido pela O1 do Ciclo 8 (PR #52, modo `queued` opcional); ligar no compose é decisão do André, na lista de aprovações |
| C1, item 1 | Teto de ~110 req/s por processo da API | E1 do Ciclo 8 (AND-104), que espera esta fase |
| Baselines do 1.5b | Aparecem como não comparáveis com o juiz 7b | V1 do Ciclo 7 no Mac (AND-99) e J1 do Ciclo 8 (rejulgar) |
| W-L2, W-L3, W-N1, W-N2 | Web | W1 do Ciclo 7 (AND-98), sem mudança |

## Só no Mac
V1. Junta a prova real do backup, a carga com Ollama e o SDK TS contra o servidor local. Entra no lote de aprovações só se precisar de algo do André.

## Linear
Projeto **MATRIX · Ciclo 7 — operação local: backup, métricas, carga e SDK TypeScript**.

| Tarefa | Issue |
|---|---|
| H1 | AND-93 |
| M1 | AND-94 |
| X1 | AND-95 |
| C1 | AND-96 |
| R1 | AND-97 |
| W1 | AND-98 |
| V1 | AND-99 |
| Z1 | AND-100 |
