# Ciclo 5 — Confiança no juiz e fechamento do backlog

`ATLAS · feature+fix · arquitetura, auditoria, dados, design · large → plano (G1), execução por tarefas, revisão, auditoria final, G2 · lanes: arquitetura, auditoria, dados, design`

## Contexto
O ciclo 4 (`feat/ciclo4`, CI verde em `13164cc`) colocou o juiz local (`qwen2.5:1.5b` no Ollama) nos experimentos e nas avaliações online, com proveniência (`judge_kind`, `judge_model`, `simulated`), fechou o backlog MEDIUM/LOW do servidor que estava no plano (R1–R5), a prontidão (V1), as métricas reais do gateway (M1) e as telas (E3, M2). Os 14 `xfail` da R5 foram todos resolvidos (`KNOWN_XFAILS` vazio). Faltam no ciclo 4 a V2 (`make verify-local` no Mac) e o Z1 (auditoria final e Gate 2).

O que fica para este ciclo, com a fonte:

1. **Notas reais, mas sem medida de confiança.** O próprio plano do ciclo 4 registra o risco: o `qwen2.5:1.5b` prova que o caminho real funciona, mas não substitui um juiz forte. A sonda do ledger (um caso certo e um inventado) é um exemplo, não uma avaliação do juiz. Hoje não existe conjunto rotulado nem número de concordância entre o juiz e um humano.
2. **Observabilidade do juiz** (ledger do ciclo 4): falta alerta sobre a taxa de `not_evaluated`; spans `not_evaluated` são julgados de novo quando o trace é reingerido (pré-auditoria, LOW); chamadas do juiz sem linha de auditoria, trecho da saída do juiz no `reason` e modelo do `OllamaEmbedder` sem allowlist (E1, backlog LOW 4, 5 e 6).
3. **Desempenho do banco** (pré-auditoria e ledger): `GET /online-evals` varre todas as notas (493 ms com 500 mil linhas no PG16); a purga de jobs faz seq scan a cada minuto e para em 1000 por rodada; falta o índice `jobs(project_id, locked_at)`; R-8, R-9 e P-11 de `audit-servidor.md` ficaram fora do ciclo 4.
4. **Clientes e limitador**: R-10 (reusar `SSLContext` e cliente); streams fora do limitador local; `with_counts=false` na web e no SDK (ledger do ciclo 4).
5. **Segurança residual**: endpoint local escrito como `localhost` é recusado quando resolve para `::1` no macOS (`classify_ip` testa `is_reserved` antes de `is_loopback`, `egress/policy.py:214`); jobs `online_eval.score` ficam de fora da cota de propósito (review H1), mas sem nenhum teto próprio.
6. **Testes frágeis** (pré-auditoria): testes de concorrência dependem de `sleep` e do relógio (R1, E2); o teste do watchdog de `test_r5_inspect_entry` é vazio para 4 dos 6 valores; os testes ao vivo do juiz aceitam `None`; `check_skips` não acusa entrada velha; T-15 a T-21 de `audit-servidor.md` seguem abertos.
7. **Migrações a partir do zero**: a cadeia em SQLite quebra na 0003 (antigo, fora do ciclo 4). No PG a cadeia 0010→0012 sobe e desce.
8. **Motores ao vivo e dependências**: o job `engines` do CI nunca rodou (só por `workflow_dispatch`); resíduo do V3 (processo de produção no Mac com xgboost, lightgbm e sklearn juntos segue sujeito ao conflito de OpenMP); `npm audit` da web (C3-L3 do ciclo 3).
9. **O que o Z1 do ciclo 4 ainda vai achar.** A auditoria final do ciclo 4 cobre R2, R3, M1, E3, M2 e V1, que a pré-auditoria não viu. O backlog dela entra aqui pela K0.

**Restrições que continuam valendo:** tudo local, sem custo de deploy, nuvem ou API paga. Downloads de modelo e o job `engines` só com o OK do usuário. Não abrir PR nem mexer no `main` sem o usuário pedir. Commit por caminho. Duas frentes do Claude, Mac e nuvem, pelo protocolo de [coordenacao.md](../2026-12-17-ciclo4/coordenacao.md).

## Pré-requisito
Q0: o ciclo 4 fecha (V2 e Z1, AND-65 e AND-69) e o PR do ciclo 4 é mesclado pelo usuário (Gate 2). Depois disso, com o OK do usuário, `feat/ciclo5` sai do `main`. Nada deste plano começa antes. Nenhuma fase repete itens abertos do ciclo 4.

## Decisões de arquitetura (ADR-019, a escrever em J1)
1. **Calibração do juiz como recurso do produto, não script avulso.** Um conjunto de calibração versionado (casos com rótulo humano por métrica: fidelidade, relevância da resposta, precisão de contexto e G-Eval) vive no mesmo armazenamento dos data-sets. Um job `judge.calibrate` roda o juiz configurado sobre o conjunto e grava, por métrica e por `judge_model`: concordância (Spearman e kappa ponderado sobre faixas), erro absoluto médio, taxa de `not_evaluated` e tempo por caso.
2. **Nenhum número sem proveniência.** Cada calibração guarda a versão do conjunto, o `judge_model`, o prompt do juiz (hash) e `simulated`. Calibração com o `HeuristicJudge` sai sempre `simulated=true`.
3. **O padrão do juiz só muda com dado.** A troca do `qwen2.5:1.5b` por outro modelo local só acontece se a J2 mostrar ganho de concordância que valha o custo de tempo, e o download do modelo maior pede o OK do usuário.
4. **Migrações só pela `0013`** (D1 é dona). Quem tocar o schema fora de D1 entrega fragmento em `server/migrations/fragments/`.

## Tarefas
| # | Tarefa | Onde roda | Lane | Nível | Modelo/esforço |
|---|---|---|---|---|---|
| **Abertura** ||||||
| K0 | Triagem do backlog do relatório final do Z1 do ciclo 4: cada item ganha destino (fase deste ciclo, issue nova ou "não faremos" com motivo) | Nuvem | `[audit]` | C3 | sonnet/medium |
| **A · Confiança no juiz** ||||||
| J1 | ADR-019. Conjunto de calibração versionado (golden pequeno com rótulo humano por métrica), job `judge.calibrate`, concordância por métrica e modelo, API e contrato. Testes com `FakeOllama` determinístico | Nuvem | `[arch]` | C4 | opus/medium |
| J2 | Calibração real: rodar a J1 com `qwen2.5:1.5b` e com um modelo local maior (download só com OK), registrar números e recomendar o padrão do juiz | **Só Mac** | `[core]` | C3 | sonnet/medium |
| J3 | Observabilidade do juiz: alerta sobre taxa de `not_evaluated`, spans `not_evaluated` não rejulgados na reingestão, linha de auditoria por chamada do juiz, saída do juiz fora do `reason`, allowlist do modelo do `OllamaEmbedder` | Nuvem | `[core]` | C4 | opus/medium + segurança |
| J4 | Web e SDK: tela de calibração (concordância por métrica e modelo, casos em que juiz e humano divergem) e alerta de `not_evaluated` visível; SDK expõe a calibração | Nuvem | `[design]` | C3 | sonnet/medium + design-director + a11y |
| **B · Desempenho e dados** ||||||
| D1 | Migração 0013: estatísticas de online-evals com índice ou contadores, purga de jobs com índice parcial e laço até esvaziar, índice `jobs(project_id, locked_at)`, R-8, R-9, P-11 | Nuvem (PG no CI) | `[data]` | C4 | opus/medium + database-reviewer |
| D2 | Clientes e limitador: R-10 (reusar `SSLContext` e cliente), streams no limitador local, reuso de cliente no SDK de data-sets, `with_counts=false` na web e no SDK | Nuvem | `[arch]` | C3 | sonnet/medium |
| **C · Segurança** ||||||
| S1 | `localhost` que resolve para `::1` aceito como loopback no endpoint local sem abrir SSRF (IPv4-mapped e escopos cobertos); teto próprio para jobs `online_eval.score` sem travar o projeto; conferir S-5 a S-8 depois da R3 | Nuvem | `[core]` | C4 | opus/medium + segurança |
| **D · Testes, CI e operação** ||||||
| T1 | Testes mais firmes: relógio injetável (T-16) no lugar de `sleep` nos testes de concorrência da R1 e da E2, watchdog do `inspect_entry` nos 6 valores, testes ao vivo do juiz sem aceitar `None`, `check_skips` acusa entrada velha, T-15, T-17 a T-19, T-21, teste de proveniência forjada mais forte | Nuvem | `[core]` | C3 | sonnet/medium |
| T2 | Cadeia de migrações a partir do zero: consertar a 0003 em SQLite; job de CI que sobe, desce e sobe a cadeia inteira em SQLite e PG | Nuvem | `[data]` | C3 | sonnet/medium + database-reviewer |
| T3 | Motores ao vivo: job `engines` por `workflow_dispatch` (só com OK) e testes `engines` no Mac; resíduo do V3 (OpenMP em processo de produção no Mac) contornado ou documentado | **Só Mac** (o disparo do job pede OK) | `[core]` | C3 | sonnet/medium |
| O1 | Dependências: `next` e pacotes da web com `npm audit` sem HIGH/CRITICAL, deps Python auditadas, digests das imagens conferidos | Nuvem | `[core]` | C3 | sonnet/medium |
| V1 | `make verify-local` de verdade no Mac com o ciclo 5 inteiro: sem skips fora da lista, Alembic do zero, `make demo` e Playwright em modo real | **Só Mac** | `[core]` | C3 | sonnet/medium |
| **Fechamento** ||||||
| Z1 | Auditoria final (lane auditoria, `audit-lead`), relatório e PR (Gate 2, do usuário) | Nuvem ou Mac | `[audit]` | C5 | opus/high |

## Critério de pronto
- **K0:** cada item do relatório final do ciclo 4 tem destino registrado neste plano; issues novas criadas no projeto do ciclo 5.
- **J1:** ADR-019 escrito; com `FakeOllama` determinístico a calibração é reproduzível e testada; o resultado traz versão do conjunto, `judge_model`, hash do prompt e `simulated`; revisão de segurança sem HIGH.
- **J2:** relatório em `docs/atlas/2026-12-19-ciclo5/` com concordância por métrica dos dois modelos e tempo por caso; o padrão do juiz só muda se o ganho estiver registrado.
- **J3:** cada caso tem teste que falhava antes; o alerta dispara em teste com taxa de `not_evaluated` acima do limite; reingestão não rejulga span `not_evaluated`.
- **J4:** Vitest, Playwright (mock) e axe WCAG 2.2 AA passam; campo ausente aparece como "—".
- **D1:** Alembic sobe e desce em banco novo e em banco com dados da 0012; `GET /online-evals` abaixo de 50 ms com 500 mil notas no PG16, com a medição antes e depois no relatório; database-reviewer aprova.
- **D2:** nenhum cliente HTTP nem `SSLContext` novo por requisição nos caminhos quentes, com teste; streams contam no limitador.
- **S1:** testes de egress e SSRF cobrem `::1`, `localhost`, IPv4-mapped e endereços com escopo; o teto de `online_eval.score` tem teste; revisão de segurança sem HIGH.
- **T1:** cada teste novo derruba um mutante do código correspondente; os testes de concorrência deixam de depender do relógio real.
- **T2:** job de CI verde subindo, descendo e subindo a cadeia inteira em SQLite e PG.
- **T3:** job `engines` verde, ou cada falha registrada como issue com causa.
- **O1:** `npm audit` sem HIGH nem CRITICAL; CI verde.
- **V1:** `make verify-local` termina em OK e a saída fica anexada ao relatório final.
- **Z1:** zero CRITICAL e HIGH abertos, relatório publicado e PR pronto. O PR só abre e mescla com o OK do usuário.

## Ordem
0. Q0 (ciclo 4 mesclado), depois K0.
1. J1 ∥ T2 ∥ S1 (calibração; migrações do zero; egress).
2. D1 ∥ J3 ∥ T1 (D1 é a dona da 0013 e passa pelo job da T2; J3 e T1 mexem em evals e testes).
3. D2 ∥ J4 ∥ O1. J2 entra no Mac assim que a J1 estiver no remoto.
4. T3 e V1 no Mac, nessa ordem.
5. Z1.

| Tarefa | Bloqueada por |
|---|---|
| K0 | fechamento do ciclo 4 (AND-69) |
| J1, T2, S1 | K0 |
| D1 | K0, T2 |
| J3, T1 | K0 |
| J2 | J1 |
| J4 | J1, J3 |
| D2, O1 | K0 |
| T3 | J3, D1 |
| V1 | todas as outras, menos Z1 |
| Z1 | todas as outras |

## Riscos
- **Rótulo humano é caro:** o conjunto de calibração precisa ser pequeno (dezenas de casos por métrica) e rotulado com cuidado. Se o usuário não puder rotular, a J1 entrega o mecanismo e um conjunto inicial marcado como rascunho, e a J2 fica bloqueada até haver rótulos.
- **Modelo maior em CPU:** o juiz maior pode ser lento demais no Mac. A J2 mede o tempo por caso e a recomendação leva isso em conta.
- **Escopo:** 14 tarefas. Ordem de corte: J4, depois O1, depois D2.
- **Ambiente local:** J2, T3 e V1 dependem do Mac (Ollama, Docker e PostgreSQL ligados).

## Gate 1
Aprovado pelo usuário em 2026-12-18 (23h58, horário de São Paulo). A execução começa depois do Q0: o ciclo 4 mesclado no `main`.

Linear: projeto **MATRIX · Ciclo 5 — confiança no juiz e fechamento do backlog**.

| Tarefa | Issue |
|---|---|
| K0 | AND-70 |
| J1 | AND-71 |
| J2 | AND-79 |
| J3 | AND-74 |
| J4 | AND-80 |
| D1 | AND-78 |
| D2 | AND-76 |
| S1 | AND-73 |
| T1 | AND-75 |
| T2 | AND-72 |
| T3 | AND-81 |
| O1 | AND-77 |
| V1 | AND-82 |
| Z1 | AND-83 |

Próximo passo: depois do Gate 2 do ciclo 4 (Q0), criar `feat/ciclo5` a partir do `main` e trazer este plano para lá.

## K0 — destino de cada item do Z1 do ciclo 4 (2026-12-19)

Fonte: [auditoria-final-z1.md](../2026-12-17-ciclo4/auditoria-final-z1.md). O Z1 do ciclo 4 já corrigiu Z1-H1, Z1-H2, Z1-M1, Z1-M2, Z1-L3 e Z1-L4 (PR #14). A K0 corrigiu na nuvem o que cabia em PRs pequenos; o resto virou issue neste projeto.

| Item | Destino |
|---|---|
| Z1-M3 lease por worker | issue nova **K1** (AND-84): mexe em schema e fila, fica para o próximo ciclo |
| Z1-M4 cotas contornáveis criando projetos | issue **K2** (AND-85), decisão do André (lista de aprovações em lote) |
| Z1-M5 recusas legítimas reprovadas | K0, PR #16 |
| Z1-M6 recusa seguida de entrega passa | K0, PR #16 |
| Z1-M7 busy e pedido não chamado contam como erro do provedor | K0, PR #17 |
| Z1-M8 "Sucesso / Erros" contam tentativas | K0, PR #18 |
| Z1-M9 proveniência por variante × métrica | K0, PR #18 |
| Z1-M10 motivo do selo só em `aria-label` | K0, PR #18 |
| Z1-M11 até 1000 paradas de Tab no projetor | K0, PR #18 |
| Z1-M12 `GET /online-evals` lento | resolvido pela D1 (PR #10) |
| Z1-L1 `/vectors/drift` VIEWER e cache contornável | issue **K3** (AND-86) |
| Z1-L2 perda do resumo de auditoria de `/vectors` | K0, PR #19 |
| Z1-L5 cache ignora a restrição da chave virtual | K0, PR #17 |
| Z1-L6 stream da OpenAI sem `[DONE]` | K0, PR #17 |
| Z1-L7 score inválido do Inspect | K0, PR #19 |
| Z1-L8 texto vazio derruba o embedding do lote | K0, PR #19 |
| Z1-L9 NaN no lm-eval | K0, PR #19 |
| Z1-L10 contrato do M1 | K0, PR #17 (só documentação) |
| Z1-L11 cache sem teto por projeto | K0, PR #17 (LRU e teto por projeto); teto em bytes na **K3** |
| Z1-L12 `/app` gravável | K0, PR #19 |
| Z1-L13 `/ready` sem timeout e cego ao ClickHouse | K0, PR #19 |
| Z1-L14 job liberado no desligamento continua rodando | issue **K3** (AND-86) |
| Z1-L15 cache semântico ignora caixa | K0, PR #17 (só a caixa; o cache semântico segue ligado por padrão) |
| Z1-L16 rótulos e proveniência na web | K0, PR #18 |
| Z1-L17 contraste | K0, PR #18 |
| Z1-L18 severidade inventada nos gaps | K0, PR #18 |
| Z1-L19 sqlitedict e S-6 | issue **K4** (AND-87) |
| R-10 resto (`pool_pre_ping`, transações do roteador), deixado pela D2 | issue **K3** (AND-86) |
| `npm audit` e `pip-audit` recorrentes (sugestão do Z1) | K0, PR #19: `.github/workflows/audit.yml`, diário e por `workflow_dispatch`, fora do `ci.yml` |
| Pendências do Mac do ciclo 4 (V2, compose com Docker, `localhost` no Ollama, `engines`) | V1 e T3 deste ciclo, na lista de aprovações em lote |
