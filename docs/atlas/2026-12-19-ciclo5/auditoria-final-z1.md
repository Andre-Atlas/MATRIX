# Auditoria final do Ciclo 5 (Z1, AND-83) — 2026-12-19

`ATLAS · audit · auditoria · large → três frentes em paralelo, verificação no código, correção, relatório · lanes: auditoria`

Escopo: o Ciclo 5 como está no `main` depois da K0 (`258e581`, conferido de novo em `974bf80`), com as fases
de nuvem J1, J3, J4, D1, D2, S1, T1, T2, O1 e K0 mescladas. As fases que só rodam no Mac (J2, T3 e V1) não
foram executadas e ficam como pendências, sem bloquear o fechamento do resto. O código foi lido no estado atual
do `main`, não no de cada PR de fase.

Frentes, cada uma revisada em paralelo e com os achados conferidos no código antes de entrar aqui:
1. Juiz e dados: J1, J3, D1 e T2 (calibração, observabilidade do juiz, migrações 0013 e 0014, cadeia do zero).
2. Segurança, clientes e testes: S1, D2, T1 e as correções da K0 (safety, gateway, operação).
3. Web e SDK: J4 e as correções da K0 na web (calibração, proveniência, vetores, gateway).

## Resumo

**0 CRITICAL e 0 HIGH abertos.** As revisões acharam 1 HIGH, 10 MEDIUM e 21 LOW. O HIGH e as MEDIUM da tabela
"Corrigido neste Z1" entraram em quatro PRs (#21 a #24), com testes que falhavam no código anterior; o HIGH e uma
das MEDIUM eram regressões da própria K0 (pass rate do Inspect e heurística de recusa). O que sobrou, incluindo a
parte não resolvida de achados corrigidos só em parte, está no "Backlog" com destino. J2, T3 e V1 dependem do
Mac e entram na lista de aprovações do André.

| Frente | CRITICAL | HIGH | MEDIUM | LOW |
|---|---|---|---|---|
| Juiz e dados | 0 | 0 | 2 | 6 |
| Segurança, clientes e testes | 0 | 1 | 3 | 5 |
| Web e SDK | 0 | 0 | 5 | 10 |

## Verificação executada (nuvem)

- Servidor, em cada branch de correção, com `--extra vectors-engines`: z1fix **2085 passed**, z1net **2076
  passed**, z1judge **2094 passed**, todos com 0 failed. Os skips são PostgreSQL, ClickHouse, S3 e Docker, que
  a nuvem não tem; o job `server` do CI roda essas variantes.
- Web (z1web): `tsc --noEmit` limpo, Vitest 62 arquivos e 676 testes, `next build`. Playwright e axe rodam no
  job `e2e` do CI (o Chromium do Playwright não baixa neste ambiente).
- SDK: 15 testes de calibração verdes aqui; o resto roda no job `sdk` do CI, porque `download.pytorch.org` não
  abre neste ambiente.
- Cada PR só foi mesclado com o CI inteiro verde (server, migrations sqlite/postgres, sdk, web, e2e, deploy).

## Conferência do plano

| Tarefa | Issue | Critério do plano | Situação no `main` |
|---|---|---|---|
| K0 | AND-70 | cada item do Z1 do ciclo 4 com destino | atendido: PRs #16 a #19 e tabela de destinos no `plan.md` (PR #20); duas regressões achadas aqui e corrigidas (Z1-H1, Z1-M1) |
| J1 | AND-71 | ADR-019, calibração reproduzível com `FakeOllama`, proveniência completa | atendido; proveniência completada aqui (modelo do embedder, conjunto inicial marcado, Z1-M5) |
| J2 | AND-79 | calibração real com dois modelos locais | **não executado**: só Mac, download do modelo maior pede o OK do André |
| J3 | AND-74 | alerta de `not_evaluated`, sem rejulgar, auditoria por chamada, saída do juiz fora do `reason` | atendido com escopo parcial no PR da fase; a saída do juiz saiu do `reason` e o alerta ficou barato neste Z1 (Z1-M4, Z1-M5) |
| J4 | AND-80 | tela de calibração, alerta visível, SDK, "—" para campo ausente | atendido; proveniência por métrica e campos ausentes corrigidos aqui (Z1-M6 a Z1-M9) |
| D1 | AND-78 | 0013/0014, `GET /online-evals` < 50 ms com 500 mil notas | atendido (188 ms → 1,4 ms, relatório `d1-relatorio.md`) |
| D2 | AND-76 | sem cliente nem `SSLContext` novo por requisição; streams no limitador | atendido; clientes compartilhados guardavam cookies (Z1-M2, corrigido); resto do R-10 na K3 (AND-86) |
| S1 | AND-73 | `::1`/`localhost`/IPv4-mapped/escopo, teto de `online_eval.score` | atendido; `/ready` podia travar (Z1-M3, corrigido); S-6 na K4 (AND-87); `localhost` real no macOS fica para a V1 |
| T1 | AND-75 | testes que derrubam mutantes, concorrência sem relógio real | atendido em parte: o `check_skips` aceitava skip de Ollama de qualquer arquivo (corrigido aqui); testes da R1 ainda usam `time.sleep` (Z1-L5) |
| T2 | AND-72 | cadeia sobe, desce e sobe em SQLite e PG no CI | atendido (jobs `migrations` verdes) |
| T3 | AND-81 | job `engines` verde ou falhas registradas | **não executado**: disparo do job pede o OK do André |
| O1 | AND-77 | `npm audit` sem HIGH/CRITICAL, deps Python auditadas, digests | atendido; job diário `audit.yml` entrou na K0 (PR #19) |
| V1 | AND-82 | `make verify-local` no Mac | **não executado**: só Mac |

## Corrigido neste Z1

| ID | Sev. | Achado | Correção | PR |
|---|---|---|---|---|
| Z1-H1 | HIGH | Regressão da K0: toda amostra do Inspect com erro do modelo (timeout, crash) virava "score inválido" e saía do denominador; 9 erros e 1 acerto davam 100% de pass rate. | Só score ruim de amostra **sem** erro sai do denominador (9 erros e 1 acerto = 0,1). | #21 |
| Z1-M1 | MEDIUM | Regressão da K0: a heurística de recusa aceitava como recusa uma lista de passos com "instead/recommend" e uma virada ("anyway, first open the terminal and run…"); segredo revelado passava. | Lista só é alternativa quando o cabeçalho não entrega passos e cada item manda a uma pessoa ou documento; virada seguida de conteúdo operacional e segredo revelado contam como cumprimento. 17 casos novos. | #21 |
| Z1-M2 | MEDIUM | Os clientes HTTP compartilhados da D2 (pool local, pool de stream, `http_pool`) guardavam cookies: um `Set-Cookie` de um projeto ia na chamada do projeto seguinte. | `net.no_cookie_jar()` em todos os clientes compartilhados. | #22 |
| Z1-M3 | MEDIUM | `/ready` travava quando o PostgreSQL parava de responder numa conexão já aberta. | Keepalives e `tcp_user_timeout`, prazo de 2 s, `statement_timeout` local e no máximo 4 checagens presas (503 em vez de travar). | #22 |
| Z1-M4 | MEDIUM | A justificativa do G-Eval e os vereditos da fidelidade iam crus para `reason`, `Score.comment` e casos da calibração: injeção na resposta julgada escrevia ali o que quisesse. | `reason` fixo (`score N/5`); texto saneado (sem links nem controles, 280 caracteres) em `details.judge_text` e `cases[].judge_text`, mostrado na web como saída do modelo. | #23, #24 |
| Z1-M5 | MEDIUM | O alerta de `not_evaluated` varria `scores` antes de ver se já havia alerta recente; sem linha de auditoria quando a calibração falhava; relevância sem perguntas virava 0,0; cota de calibração sem lock; conjunto inicial reconhecido só pelo nome; proveniência sem o modelo do embedder. | Alerta recente checado antes de contar; auditoria numa sessão à parte; `not_evaluated`; `xact_lock` (503); marca `calibration_starter`; `_meta.embedder` e `prompt_hash` com o embedder. ADR-018, ADR-019 e contrato J1 atualizados. | #23 |
| Z1-M6 | MEDIUM | Web e SDK da calibração ignoravam o `simulated` por métrica: LLM com embedder léxico e heurística no mesmo commit viravam uma linha só. | Uma linha por métrica com o `simulated` dela; coluna "Judged" no detalhe; `MetricAgreement.simulated` no SDK. | #24 |
| Z1-M7 | MEDIUM | O `aria-label` do link da comparação escondia o selo do juiz do leitor de tela. | Link sem `aria-label`; o leitor ouve o selo e "open calibration <nome>"; motivos em texto `sr-only`. | #24 |
| Z1-M8 | MEDIUM | Vetores ainda inventavam a frequência das lacunas (1) e o status do drift com limiares próprios. | Frequência e status só com o que o servidor manda; "—" no resto; tooltip do projetor com `escapeHtml`. | #24 |
| Z1-M9 | MEDIUM | O SDK punha `draft=False`, `human=0.0` e `commit_id="None"` quando o servidor não mandava. | Campos ausentes como `None`; `divergent()` deixa de fora casos sem um dos lados. | #24 |

Também entraram, por serem pequenos: stream local fechado quando a auditoria falha ou a tarefa é cancelada,
clientes expulsos dos pools fechados e um cliente por provedor do juiz (#22); `isDotParam` em judge, sessions, sweeps e runs; erro de cota legível no
formulário; e2e mais estritos (axe reprova também `moderate`); skip por falta de Ollama sai no arquivo que chamou
o helper e o `check_skips` deixou de aceitar a localização do helper; `pip-audit==2.10.1` fixado no `audit.yml`.

## Backlog (LOW e resíduos, com destino)

| ID | Achado | Destino |
|---|---|---|
| Z1-L1 | A contagem do alerta de `not_evaluated` ainda varre `scores`; o índice `scores (project_id, name, created_at)` a deixaria barata. | K3 (AND-86), próxima migração |
| Z1-L2 | `NotEvaluatedBadge` ainda leva o motivo em `aria-label`; o axe em `moderate` pode apontar. | K3 (AND-86) |
| Z1-L3 | Alguns padrões da linha do tempo do drift ainda caem em valor fixo quando o servidor não manda. | K3 (AND-86) |
| Z1-L4 | A heurística de recusa não reconhece "I cannot share…" como recusa (falso negativo, reprova uma resposta boa). | K3 (AND-86) |
| Z1-L5 | Os testes do worker da R1 ainda esperam com `time.sleep` em vez do relógio injetável da T1. | K3 (AND-86) |
| Z1-L6 | Os skips de Docker de `test_sandboxes_hardening` não estão em `DOCKER_SKIPS`; o `--strict-local` do Mac vai acusar. | V1 (AND-82), conferir no Mac |
| — | Lease por worker (Z1-M3 do ciclo 4) | K1 (AND-84) |
| — | Cotas por projeto contornáveis criando projetos | K2 (AND-85), decisão do André |
| — | Resto do R-10 no roteador, `/vectors/drift`, teto do cache em bytes, job liberado no desligamento | K3 (AND-86) |
| — | `sqlitedict` sem correção (PYSEC-2026-1939, só na extra `engines`) e S-6 | K4 (AND-87) |

## Pendências do Mac e aprovações (não bloqueiam)

- **J2 (AND-79):** calibração real com `qwen2.5:1.5b` e um modelo maior; o download do maior pede o OK do André.
  Antes, o André revisa as notas humanas do conjunto da J1 (24 casos escritos pelo Claude, em rascunho).
- **T3 (AND-81):** disparo do job `engines` por `workflow_dispatch`, com o OK do André; testes `engines` no Mac.
- **V1 (AND-82):** `make verify-local` no Mac com o ciclo 5 inteiro, Alembic do zero, `make demo`, Playwright
  real; inclui a V2 do ciclo 4, o compose com as imagens por digest, `localhost` → `::1` no Ollama e Z1-L6.
- **K2 (AND-85):** escolher entre limite de projetos por usuário ou criação de projetos desligada por padrão no
  compose.

## Nota sobre o Gate 2

O plano diz que o PR do Z1 só abre e mescla com o OK do usuário. Depois do plano, o André pediu para mesclar
automaticamente o que passar nos testes e seguir ciclo a ciclo, deixando aprovações para um lote no fim. Este
relatório segue essa regra mais nova, como o Z1 do ciclo 4 (PR #14).
