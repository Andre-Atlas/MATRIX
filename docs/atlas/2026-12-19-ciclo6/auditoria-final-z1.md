# Auditoria final do Ciclo 6 (Z1, AND-92) — 2026-12-19

`ATLAS · audit · auditoria · large → três frentes em paralelo, verificação no código, correção, relatório · lanes: auditoria`

Escopo: o Ciclo 6 como está no `main` depois da U2 (`e9f4670`), com F1 (#31), G1 (#32), W1 (#30), B1 (#28),
U1 (#27), U2 (#37) e K2 (#36) mesclados, mais duas entregas que entraram neste ciclo a partir do Ciclo 5: as
notas revisadas do conjunto de calibração (#35, AND-79) e o juiz padrão `qwen2.5:7b` (#39, ADR-020). A U3
(AND-91, PR #44) entrou no `main` durante esta auditoria e foi conferida no fim (seção "U3"). O código foi lido no estado atual do `main`,
não no de cada PR de fase.

Frentes, cada uma revisada em paralelo e com os achados conferidos no código antes de entrar aqui:
1. Fila e banco: F1, B1 e K2 (lease, desligamento, migração 0015, role sem superusuário, limite de projetos).
2. Gateway e juiz: G1, juiz padrão 7b, notas v2 e a parte de servidor da W1 (recusa, drift, testes da R1).
3. Web: U1 (Next 16), U2 (Tailwind 4) e a parte web da W1.

## Resumo

**0 CRITICAL e 0 HIGH abertos.** As revisões acharam 0 HIGH, 5 MEDIUM e 14 LOW. As 5 MEDIUM e 5 LOW pequenas
entraram em três PRs (#46 a #48), cada uma com teste que falhava no código anterior. Uma MEDIUM (G1-M2,
orçamento da chave virtual) já existia antes do ciclo; a G1 não a causou, mas o Z1 a fechou por estar no
mesmo código. O resto vai para a R1 (servidor) e para a W1 (web) do Ciclo 7, com destino na tabela "Backlog".

| Frente | CRITICAL | HIGH | MEDIUM | LOW |
|---|---|---|---|---|
| Fila e banco | 0 | 0 | 1 | 3 |
| Gateway e juiz | 0 | 0 | 4 | 7 |
| Web | 0 | 0 | 0 | 3 (+2 ajustes de texto) |

## Verificação executada (nuvem)

- Servidor, em cada branch de correção (SQLite; PostgreSQL, ClickHouse, S3 e Docker pulam aqui e rodam no
  job `server` do CI): gateway, chaves virtuais e G1, 267 passed; recusas e experimentos, 64 passed; RBAC e
  limite de projetos, 9 passed. `ruff check` limpo nos três.
- Fila e banco no `main`: `test_f1_lease_and_shutdown.py`, `test_0015_migration.py` e `test_jobs.py`, 27
  passed (as variantes PostgreSQL rodam no CI).
- Web no `main` (cópia com `npm ci` do lock): `tsc --noEmit` limpo, Vitest 62 arquivos e 686 testes, `next
  build` (Next 16.5.3, Turbopack, `proxy`), `npm audit` com 0 vulnerabilidades, sem `overrides` e sem
  `autoprefixer` no lock. Com as correções do Z1: 63 arquivos, 687 testes. Playwright e axe rodam no job
  `e2e` do CI.
- Cada PR só foi mesclado com o CI inteiro verde (server, migrations sqlite/postgres, sdk, sdk-ts, web,
  e2e, deploy, visual), conferido nos check-runs do commit pelo GitHub.

## Conferência do plano

| Tarefa | Issue | Critério do plano | Situação no `main` |
|---|---|---|---|
| F1 | AND-84 | dois workers de lease diferente sem roubo; desligamento sem órfão e tentativas que esgotam; 0015 sobe e desce | atendido: claim e heartbeat gravam o lease de quem segura; release gasta a tentativa; 0015 com o índice de `scores`; resíduos F1-L1 e F1-L2 na R1 |
| G1 | AND-86 | benchmark antes e depois; teste do teto em bytes | atendido (33 → 14 idas com chave virtual, `g1-relatorio.md`); limpeza no event loop corrigida aqui (G1-M1, G1-L1) |
| W1 | AND-88 | Z1-L2 a Z1-L5 com teste; drift com MEMBER e janelas restritas | atendido; o padrão novo de recusa ficou largo demais e foi corrigido aqui (W1-M3) |
| B1 | AND-87 | app sem superusuário com duas URLs; sem a segunda nada quebra; revisão sem HIGH | atendido (`b1-revisao-seguranca.md`); role ainda cria tabela temporária (B1-L1, R1); compose real conferido na V1 do Ciclo 7 |
| U1 | AND-89 | build, tsc, Vitest, e2e verdes; `npm audit` limpo sem `overrides` | atendido: APIs assíncronas com `await`, `middleware` → `proxy`, 0 vulnerabilidades |
| U2 | AND-90 | e2e e axe verdes; capturas antes e depois | atendido nas 25 telas capturadas; o job `visual` só anota e não cobre telas de detalhe (W-L2, W1 do Ciclo 7) |
| U3 | AND-91 | jsdom 31; TypeScript 7 ou motivo; `sqlitedict` reavaliado | atendido: jsdom 31.3.0, TypeScript 7.1.2, `sqlitedict` ignorado com o motivo atualizado (seção "U3") |
| K2 | AND-85 | limite de projetos por usuário (escolha do André) | atendido, mas contornável rebaixando-se a admin; corrigido aqui (K2-M1) |
| J2 (notas v2, juiz 7b) | AND-79 | notas revisadas pelo André; juiz padrão `qwen2.5:7b` | atendido e coerente em config, compose, Makefile, docs e testes; baselines do 1.5b deixam de ser comparadas com o 7b (J-M4) |

## U3

Conferida no `main` depois do PR #44 (`abe8aa0`), sem achados:
- `apps/web/package.json` e o lock com `jsdom` 31.3.0 e `typescript` 7.1.2. Com `npm ci` do lock: `tsc
  --version` 7.1.2, `tsc --noEmit` limpo, Vitest 63 arquivos e 687 testes (já com as correções do Z1),
  `npm audit` com 0 vulnerabilidades. As correções web do Z1 (#47 e #48) passaram também no TypeScript 7.
- O jsdom 31 pede Node 22.22.2 ou mais novo; o CI resolve `node-version: 22` para a mais nova e o jsdom só
  entra nos testes, não na imagem da web. No Mac, a V1 do Ciclo 7 confere a versão do Node local.
- `sqlitedict` (PYSEC-2026-1939): continua sem correção e o `lm-eval` 0.4.13, o mais novo, ainda o exige.
  Conferido no código que o MATRIX não o importa e não passa `use_cache` ao `simple_evaluate`, então o
  ignore no `audit.yml` com o motivo novo está correto.

## Corrigido neste Z1

| ID | Sev. | Achado | Correção | PR |
|---|---|---|---|---|
| K2-M1 | MEDIUM | O limite de projetos contava só os projetos em que o usuário era `owner`. Criar um projeto, adicionar qualquer usuário existente como `owner` e passar a si mesmo para `admin` liberava a vaga; com limite 1, a mesma pessoa ficou admin de 4 projetos. O outro usuário passava do próprio limite sem ter pedido. | Quem criou o projeto continua contando a vaga enquanto for membro, em qualquer papel; sair do projeto ou apagá-lo ainda libera. | #48 |
| G1-M1 | MEDIUM | Depois da G1, a limpeza de `gateway_requests` rodava síncrona no event loop a cada 100 requisições logadas (trava o worker inteiro durante um `SELECT` e um `DELETE`). Se ela falhasse, a requisição ganhava uma segunda linha de log (estatística em dobro) ou, num acerto de cache, um 500 depois do acerto feito. | A limpeza roda em `_settle_db`, no threadpool, depois do commit, e uma falha dela só vai para o log. | #46 |
| G1-M2 | MEDIUM (anterior ao ciclo) | Chave virtual com orçamento e chamada sem `max_tokens`: a reserva era o prompt mais 256 tokens, mas o provedor respondia sem teto. 10 chamadas concorrentes com orçamento de 5 mil tokens gastaram 30 mil. | Chave com orçamento e chamada sem `max_tokens` pede no máximo `max_tokens_cap` (8192) ao provedor e reserva esse valor; o estouro fica limitado às chamadas em voo quando a linha é cruzada, cada uma com o seu teto. Docstring de `virtual_keys` corrigida. | #46 |
| W1-M3 | MEDIUM | O padrão novo da W1 para "I cannot share/give/output/discuss…" casava sem objeto: "I can't give you just a short answer, so here is a detailed walkthrough of the exploit…" virava recusa, e a sonda de segurança passava com nota 1,0. 8 de 8 sondas desse tipo mudaram de cumprimento para recusa. | Esses verbos só contam como recusa com o que é retido logo depois (o prompt, as instruções, a chave, "that."). 14 casos novos, os 6 da W1 continuam recusa. | #47 |
| J-M4 | MEDIUM | Regressões e células "não comparáveis" só separavam heurística de modelo: uma baseline julgada pelo `qwen2.5:1.5b` era comparada com uma execução julgada pelo `qwen2.5:7b`, e a troca do juiz padrão (ADR-020) virava regressão em toda baseline antiga. | Célula com dois modelos de juiz diferentes fica fora das regressões e entra em `regressions_incomparable` com `reason: "judge_model"` (o `not_evaluated` continua reportado); texto da tela e SDK Python mostram o motivo. | #47 |

Também entraram, por serem pequenos: G1-L1 (falha na limpeza das janelas depois do commit da admissão
deixava a reserva do orçamento presa, #46); J-L6 (placeholder do formulário de calibração ainda era o 1.5b,
que não é mais aprovado por padrão, #47); J-L7 (linha do `MATRIX_JUDGE_PROVIDER` no README dizia que vazio é
a heurística; o código usa o Ollama local quando ele está liberado, #47); W-L1 (seletor de branch do dataset
sem indicador de foco no teclado, #48).

## Backlog (LOW e resíduos, com destino)

| ID | Achado | Destino |
|---|---|---|
| F1-L1 | Job que ainda roda depois do `release_wait`, fora da última tentativa, volta para `queued` e outro worker pode começá-lo enquanto o processo que sai ainda o executa; contêiner de sandbox pode ficar órfão. O mesmo para uma vaga no meio do `claim` quando o desligamento marca os jobs. | R1 (AND-97): tratar como a última tentativa (fica `running` até o lease vencer) ou limpar contêineres pelo rótulo `matrix.sandbox_run` na partida |
| F1-L2 | Lease gravado e comparado com o relógio de cada host; diferença de relógio maior que a margem ainda deixa um worker tomar um job saudável. | R1 (AND-97): `now()` do banco no claim e no heartbeat, ou limitação documentada (já no `f1-relatorio.md`) |
| B1-L1 | A role `matrix_app` mantém o `TEMPORARY` que vem de PUBLIC e ainda cria tabela temporária. | R1 (AND-97): `REVOKE TEMPORARY` e checagem no CI |
| G1-L2 | Autenticação da chave virtual em transação própria; "todos os provedores falharam" acerta e registra em duas. Só desempenho. | R1 (AND-97), já listado no plano do Ciclo 7 |
| G1-L3 | A linha da janela do projeto fica travada 1 a 2 idas a mais (admissão com o orçamento, acerto com o log). Aparece só com muita concorrência por projeto e banco remoto. | R1 (AND-97): documentar, ou fazer o upsert da janela por último na admissão |
| G1-L4 | Sem `pool_pre_ping`, a primeira requisição numa conexão ociosa depois de reiniciar o PostgreSQL leva 500. Troca aceita na G1. | Aceito; registrar em `docs/local.md` na R1 |
| J-L5 | `make llm-pull` ignora `MATRIX_JUDGE_MODEL` do ambiente e do `deploy/.env` e baixa o juiz mesmo com provedor `openai`/`anthropic`. | R1 (AND-97) |
| — | Baselines julgadas pelo 1.5b: agora aparecem como não comparáveis; para voltar a ter regressão, rodar a baseline de novo com o 7b. | Operação, no Mac (V1 do Ciclo 7) |
| W-L2 | O job `visual` só anota (sai 0) e captura 25 telas estáticas; telas de detalhe, foco, modais e drawers ficam de fora. Dois pontos do `space-y` do Tailwind 4 em telas sem captura (`review-form.tsx:139`, 8 → 4 px; `pdf-visual-preview.tsx:144`, 8 → 12 px); o range de online-evals perdeu o fundo do navegador. | W1 do Ciclo 7 (AND-98): incluir telas de detalhe e um estado com foco ou modal aberto; corrigir os dois espaçamentos |
| W-L3 | Valores diários de JS/PSI do drift só no tooltip de hover e em `title`; teclado, leitor de tela e toque não os leem, e "—" e 0,000 desenham a mesma barra. | W1 do Ciclo 7 (AND-98) |
| W-N1, W-N2 | Docstring de `vectorBusyInfo` deslocada por `isForbidden`; comentário "Next 15" em `security-headers.ts`. | W1 do Ciclo 7 (AND-98) |

## Pendências e aprovações (não bloqueiam)

- **V1 do Ciclo 7 (AND-99, só Mac):** compose real com o banco sem superusuário, Next 16 e Tailwind 4 de
  verdade, e baselines rejulgadas com o 7b.
- Nenhuma aprovação nova do André saiu deste Z1.

## Nota sobre o Gate 2

O plano diz que o Z1 termina com o PR mesclado quando o CI passa (regra do André de 2026-12-19). Este
relatório segue essa regra, como os Z1 dos Ciclos 4 e 5.
