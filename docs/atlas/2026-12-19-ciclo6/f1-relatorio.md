# F1 · Lease gravado por quem segura o job e migração 0015 (AND-84)

Ciclo 6, fase F1. Nível C4, lane `[data]`. Revisão: database-reviewer.

## O que mudou

| Item | Antes | Agora |
|---|---|---|
| Lease (K1, Z1-M3 do ciclo 4) | Quem fazia o claim comparava `locked_at` com o próprio `MATRIX_WORKER_LEASE_SECONDS`. Um worker de lease curto tomava jobs saudáveis de outro e, na última tentativa, marcava `failed` um job que ainda rodava. | `jobs.lease_expires_at` é gravado no claim e em cada heartbeat pelo worker que segura o job, com o lease dele. O claim compara só esse campo com `now`. |
| Desligamento (Z1-L14 do ciclo 4) | Passada a carência, o job voltava à fila enquanto o handler seguia rodando no processo que saía (contêiner de sandbox podia ficar órfão), e `attempts - 1` fazia um job que sempre estoura a carência nunca esgotar tentativas. | Passada a carência, os jobs em andamento são marcados como perdidos (o handler para e limpa; o sandbox remove o contêiner), o worker espera até `release_wait` (5 s) e só então devolve à fila. A tentativa conta; na última, o job falha com os ganchos de falha final. |
| Índice de `scores` (Z1-L1 do ciclo 5) | A contagem do alerta `not_evaluated` varria as notas do projeto. | `ix_scores_project_name_created (project_id, name, created_at)` limita a janela. |

Migração `0015` (fragmento `f1_lease`): coluna nullable sem backfill e o índice. Sobe e desce em SQLite e PostgreSQL com dados da 0014 (`tests/test_0015_migration.py`).

## Compatibilidade durante o deploy

- Job em `running` sem `lease_expires_at` (pego pelo código da 0014) segue a regra antiga.
- O heartbeat continua gravando `locked_at`, então um worker ainda na 0014 não toma jobs renovados pela 0015.
- Um `lease_expires_at` que não é posterior a `locked_at` (sobra de um claim antigo, depois renovado só pela 0014) também cai na regra antiga.

## Revisão (database-reviewer)

Sem CRITICAL e sem HIGH. Os três MEDIUM foram corrigidos neste PR:

- **M1:** a 0015 criava a coluna antes do índice e segurava ACCESS EXCLUSIVE em `jobs` durante a construção do índice de `scores`. Agora o índice vem primeiro e a coluna por último.
- **M2:** workers de versões diferentes no deploy tomavam jobs um do outro. Corrigido pelas regras de compatibilidade acima.
- **M3:** um handler que ignora o pedido de parada, na última tentativa, era marcado `failed` (com ganchos) enquanto ainda podia gravar. Agora esse job fica em `running` e falha pela expiração do lease, com os mesmos ganchos.

LOW atendidos: `lease_seconds` obrigatório no `heartbeat`, ordem fixa de lock na liberação, docstring de `_count_window` atualizada.

LOW que ficam para o Z1:

- Cancelamentos deixam `lease_expires_at` preenchido. É inofensivo, porque todo predicado exige `running`.
- O lease usa o relógio de cada host. Isso já valia para `locked_at`.

## Testes

`tests/test_f1_lease_and_shutdown.py` (SQLite e PostgreSQL):

- dois workers de lease diferente com `run_once` real;
- regra antiga para jobs sem lease;
- worker da 0014 durante o deploy;
- desligamento que limpa antes de devolver;
- job que sempre estoura a carência esgota as tentativas;
- handler teimoso.

Ajustados: `test_jobs`, `test_hardening`, `test_v1_readiness` (a liberação agora gasta a tentativa).
