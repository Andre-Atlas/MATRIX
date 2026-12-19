# Pré-auditoria do Z1, ciclo 4 (nuvem, 2026-12-18)

Escopo: o que já está no remoto, `57eb130..af595d7` (E1, E2, R1, R4, R5, V3). Os seis itens que o Mac
ainda não subiu (R2, R3, M1, E3, M2, V1) ficam para a auditoria final do Z1. Quatro frentes, só leitura:
falhas silenciosas, segurança, concorrência e dados, testes. Corrigido aqui o que não toca arquivos dos
itens do Mac; o resto fica como backlog para o Z1 ou o próximo ciclo.

## Corrigido (branch `claude/project-thread-8yeo81`)

| Sev. | Achado | Commit |
|---|---|---|
| HIGH | Juiz fora do ar no experimento virava `passed=False` com `simulated=false`: pass_rate 0 real e regressões falsas. Agora a métrica fica `not_evaluated` com o motivo. | `860cdec` |
| MEDIUM | `judge_budget` envolvia `run_cell` inteiro: depois do prazo do job, a chamada da variante Ollama saía com timeout de 1 ms. O orçamento agora cobre só as métricas. | `860cdec` |
| MEDIUM | `answer_relevancy` com juiz LLM e `HashingEmbedder` (juiz anthropic) saía `simulated=false`. `judge_provenance(deps, metric_type)` marca simulado. | `860cdec` |
| HIGH | Job `server` do CI sem o extra `vectors-engines`: testes T-10, F-12 e F-10 pulavam em silêncio. Job `engines` não listava os testes ao vivo do E1 e E2. | `153c59f` |
| LOW | Caminho de arquivo com surrogate solto (`a\ud800b`) dava 500 em vez de 422. | `2b7c491` |

Testes novos: `server/tests/test_z1a_judge_errors.py` (4, todos falham no código antigo) e
`test_normalize_path_rejects_a_lone_surrogate`. Recorte de evals/experimentos/juiz/online: 207 passed,
0 failed. Suíte inteira antes das correções (sem PG nem extras): 1653 passed, 0 failed.

## Backlog (não corrigido)

### Concorrência e dados
- MEDIUM · `GET /online-evals` (`api/online_evals.py:83-120`, `_stats_by_eval`) varre todas as notas online:
  493 ms com 500 mil linhas no PG16. Correção: agregar com índice por `(online_eval_id, created_at)` ou
  materializar contadores.
- LOW · Purga de jobs (`storage/job_retention.py:31-50`) faz seq scan a cada minuto e para em 1000 por
  rodada. Correção: índice parcial nos estados finais e laço até esvaziar.

### Segurança
- LOW · Jobs `online_eval.score` fora de `QUOTA_KINDS` (`jobs.py:40-42`); o enfileiramento em
  `online_evals.py:132` não passa pela cota.
- LOW · Spans `not_evaluated` são julgados de novo quando o trace é reingerido (a deduplicação ignora
  `OnlineEvalNotEvaluated`).
  Os dois tocam cotas, que são da R3: ficam para depois do merge da R3.

### Testes
- MEDIUM · xfails sem `raises=AssertionError` escondem quebras de outro tipo.
- MEDIUM · `test_r5_inspect_entry`: o teste do watchdog é vazio para 4 dos 6 valores (`:157-163`).
- MEDIUM · Testes ao vivo do juiz aceitam `None` sempre.
- MEDIUM · Testes de concorrência dependem de `sleep` e do relógio (`test_r1_queues_fairness.py:55-66,85,128-136`; `test_e2_*` com limite de 2,5 s).
- LOW · `KNOWN_XFAILS` não acusa entrada velha; skip de `ollama_helpers.py` na lista permitida;
  `test_a_client_cannot_claim_provenance` fraco; variantes `[postgres]` sem verificação local.

### Outros
- A cadeia de migrações a partir do zero em SQLite quebra na 0003 (antigo, fora do ciclo). No PG,
  0010→0012 sobe, desce e sobe de novo, e `alembic check` passa.
