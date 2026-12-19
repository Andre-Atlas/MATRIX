# D1 · Migração (0014): estatísticas de online-evals, purga de jobs e índices (AND-78)

O plano reservava a 0013 para a D1. A J1 entrou antes no `main` (PR #8) com a sua 0013; a D1 virou a revisão
**0014** (`versions/20261219_0014_ciclo5_d1.py`, sobre a 0013 da J1).

Branch `claude/ciclo5-d1-migracao-0013`, a partir do `main` em `0ac50ad` (PR #6, T2).

## O que entrou

| Item | Mudança | Onde |
|---|---|---|
| Estatísticas de online-evals | Tabela `online_eval_stats` (uma linha por avaliação, FK com `ON DELETE CASCADE`) com `scored`, `scored_simulated` e `not_evaluated`. O worker soma na mesma transação da nota ou do registro "não avaliado"; `GET /online-evals` lê uma linha por avaliação | `storage/online_eval_stats.py`, `workers/online_handlers.py`, `api/online_evals.py` |
| Backfill e reparo | A 0014 recalcula os contadores a partir de `scores` e `online_eval_not_evaluated`; `matrix-admin recount-online-eval-stats [--project]` faz o mesmo se um dia divergirem | `migrations/fragments/d1_performance.py`, `cli.py` |
| Purga de jobs | Índices parciais `ix_jobs_finished_purge (status, finished_at, created_at)` e `ix_jobs_unfinished_purge (status, created_at) WHERE finished_at IS NULL`, só nos estados finais; a busca virou faixas por status, ordenadas, e o reaper chama `purge_until_empty` (lotes de 1000 até esvaziar, no máximo 50 por chamada) | `storage/job_retention.py`, `workers/run_handlers.py` |
| `jobs(project_id, locked_at)` | `ix_jobs_project_locked_at`, que substitui `ix_jobs_project_id` (mesma coluna na frente) | `storage/models.py`, fragmento |
| R-9 | `ix_jobs_queued_project_created (project_id, created_at) WHERE status = 'queued'`; o claim no PostgreSQL consulta cada ramo (fila e lease vencido) à parte e fica com o mais antigo | `storage/jobs.py`, modelos, fragmento |
| R-8 | A lista de scans não carrega `findings`: conta os itens no banco (`json_array_length`) e adia a coluna | `api/safety.py` |
| P-11 | Scan antigo (sem `config`) em `not_evaluated`, sem sondagem contada e sem `message`, recebe uma mensagem própria | fragmento (dado, idempotente) |

## Medição

PostgreSQL 16.16 local (contêiner da nuvem), um projeto, 5 avaliações, 500 mil notas online, 50 mil notas humanas e
20 mil registros "não avaliado", `VACUUM ANALYZE` depois da carga. Script: `scripts/bench_online_evals.py`
(`seed` na 0012, `measure` antes e depois do `alembic upgrade head`; medido quando a D1 ainda vinha logo após a 0012, sem a tabela da J1, que não altera essa consulta). Corpo da rota `GET /online-evals`, 30
chamadas depois de 3 de aquecimento:

| | Mediana | p95 |
|---|---|---|
| Antes (0012, agregação sobre `scores`) | 187,6 ms | 191,1 ms |
| Depois (`online_eval_stats`) | 1,4 ms | 1,7 ms |

As contagens devolvidas são idênticas antes e depois. O número de 493 ms do plano veio de outra máquina; aqui a
mesma consulta deu 188 ms. A meta de 50 ms vale com folga nos dois casos, porque a leitura nova não depende do
número de notas. A migração da D1 com essas 570 mil linhas levou 1,4 s.

Purga, com 300 mil jobs finalizados e 20 mil na fila: `purge_until_empty` apaga 50 mil por chamada em cerca de
0,5 s. Em regime (500 vencidos entre 100 mil), o plano antigo fazia `Seq Scan` em `jobs` (13 ms); cada faixa nova
usa `Index Scan using ix_jobs_finished_purge` e para no tamanho do lote (0,2 ms). A faixa dos cancelados sem
`finished_at` (50 mil vencidos) passou de `Seq Scan` com ordenação (25 ms) para `Index Scan using
ix_jobs_unfinished_purge` (0,4 ms). O ramo da fila do claim, com 400 jobs na fila do projeto, é um `Index Scan
using ix_jobs_queued_project_created` que para na primeira linha (0,2 ms); com o `OR` dos dois ramos era BitmapOr
e ordenação da fila inteira.

## Testes

- `tests/test_0014_migration.py`: `0013 -> 0014 -> 0013 -> 0014` com dados anteriores (nota de avaliação apagada,
  chave que só começa com o id de outra avaliação, registros "não avaliado", scans antigos e do L6, jobs), em
  SQLite e PostgreSQL; SQL offline.
- `tests/test_d1_online_eval_stats.py`: o worker mantém os contadores (não avaliado, troca por nota, entrega
  repetida, falha final repetida), apagar a avaliação apaga os contadores, `bump` e `recount`, comando de
  administração, purga em laço e por horário de término, R-8 sem carregar `findings`, e um guarda para que só o
  handler escreva nessas tabelas.
- Ajustados: `test_r4_online_eval_stats.py` (agora pelo `recount`), `test_0010_migration.py` (no PostgreSQL a
  cadeia passa pela 0014 e o P-11 dá `message` a um scan antigo, um valor a mais descartado no downgrade da 0010),
  `test_r1_queues_fairness.py` (o falso `Session` aceita o `bump`), `migration_helpers.HEAD = "0014"`.
- Suíte do servidor com PostgreSQL local: 2486 passam. `test_r3_vectors_cache_audit::test_cache_is_isolated_between_projects`
  falha também no `main` neste ambiente (sem o extra `vectors-engines`, que o CI instala).

## Revisão de banco (database-reviewer)

Aprovado com ressalvas, sem CRITICAL nem HIGH. Corrigido neste PR:

- MEDIUM: o `OR` de `_claimable` impedia a varredura ordenada da fila; o claim no PostgreSQL agora consulta cada
  ramo à parte.
- MEDIUM: a faixa `finished_at IS NULL` da purga ordenava todos os cancelados; ganhou o índice
  `ix_jobs_unfinished_purge`.
- MEDIUM: `recount()` com workers rodando podia perder um `bump`; no PostgreSQL ele trava `online_eval_stats` em
  SHARE ROW EXCLUSIVE antes de contar.
- LOW: o comentário de locks da migração agora cita o ACCESS EXCLUSIVE do `DROP INDEX` e o lock em `online_evals`.
- LOW: avaliação apagada no meio do job (FK do contador) vira rollback e retorno, sem erro falso no log.

Ficam registrados: a linha do contador é ponto quente por avaliação (jobs da mesma avaliação passam em fila pelo
commit; aceitável no volume atual) e não há teste de concorrência real para os contadores (os casos de corrida
foram conferidos pela leitura do código).

## Decisões (Ruling)

- Ruling: contadores materializados em vez de índice por `(online_eval_id, created_at)`. `scores` não tem
  `online_eval_id` (o id está dentro de `dedup_key`) e, mesmo com a coluna, contar 500 mil entradas de índice por
  chamada fica perto de 50 ms e depende do mapa de visibilidade. Os contadores leem uma linha por avaliação.
- Ruling: os contadores são escritos só por `online_eval_stats.bump`, na transação da linha que contam, e o
  handler soma por último para segurar o lock da linha do contador o mínimo. Quem passar a escrever em
  `online_eval_not_evaluated` ou notas `online:` (a J3, na reingestão) precisa chamar `bump`; o teste guarda acusa
  um escritor novo.
- Ruling: o P-11 é corrigido na 0014, não reordenando os `UPDATE` do fragmento `l6_safety` (0010). Assim um banco
  migrado antes e um banco novo terminam com as mesmas linhas.
- Ruling: a D1 é a revisão 0014, não um fragmento a mais na 0013 da J1. A 0013 já estava mesclada no `main`
  e pode ter sido aplicada em bancos de desenvolvimento e no CI; reescrever uma revisão mesclada deixaria esses
  bancos com o esquema errado sem aviso. Isso substitui, para a D1, a regra de revisão única da ADR-019.
- Ruling: a purga apaga na mesma transação do reaper (sem commit por lote). Jobs finalizados não são mais
  atualizados, então segurar o lock dessas linhas até o commit não bloqueia ninguém, e no SQLite uma segunda
  sessão de escrita travaria.
- Ruling: no SQL offline (`alembic upgrade --sql`) o backfill dos contadores não roda (precisa ler linhas); depois
  dele, `matrix-admin recount-online-eval-stats`.

## Fica para depois

- Pontuações escritas por um worker ainda na versão antiga entre a migração e o deploy do código novo não entram
  nos contadores; o deploy do compose roda a migração antes de subir API e workers, e o comando de recontagem
  conserta.
