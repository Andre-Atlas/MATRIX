# Ciclo 8 — Escala local, observabilidade em uso e notas comparáveis

`ATLAS · feature+perf · arquitetura, operação, auditoria · standard → plano, execução por tarefas, revisão, auditoria final · lanes: arquitetura, auditoria`

## Contexto
Do Ciclo 7 estão no `main` H1 (backup e restauração, PR #41), M1 (`/metrics`, PR #42), X1 (SDK TypeScript, PR #40) e C1 (carga, PR #43); faltam R1 (espera o Z1 do Ciclo 6), W1 (tela de operação), V1 no Mac e Z1. Do Ciclo 6 rodam a U3 e o Z1. O juiz padrão é o `qwen2.5:7b` desde o PR #39 (ADR-020). A pedido do André (2026-12-19 13h44), o Ciclo 8 é planejado agora e começa enquanto os outros terminam.

O que o Ciclo 7 mediu e deixou anotado:

1. **O chat tem teto de ~110 req/s por processo da API**, limitado pela CPU do próprio processo, e o compose roda um processo só (`c1-carga.md`, item 1). Escalar pede mais processos, mas hoje o limitador do modelo local, o cache do gateway e o registro do `/metrics` vivem dentro de cada processo.
2. **A ingestão OTLP no ClickHouse tem piso de ~200 ms por requisição**, porque `async_insert=1` com `wait_for_async_insert=1` faz cada requisição esperar o flush (`storage/spans.py:572`, `c1-carga.md`, item 3).
3. **O `/metrics` existe, mas ninguém o lê.** O worker expõe a porta 9464 só na rede do compose; não há Prometheus nem regra de alerta.
4. **Notas de juízes diferentes ainda são comparadas** (ADR-020, consequências): um experimento julgado pelo 7b contra um baseline julgado pelo 1.5b calcula regressões; hoje só a mistura de real com simulado vira `regressions_incomparable` (`api/experiments.py:301`). Os baselines antigos precisam ser julgados de novo.
5. **O Z1 do Ciclo 7** deixou 1 MEDIUM e 15 LOW de backlog; a K1 deu destino a cada um (seção "Triagem do backlog do Z1 do Ciclo 7").

**Fora do ciclo, como decisão do André:** publicar o SDK TypeScript num registro público (ação pública). Fica na lista de aprovações em lote, não como fase.

**Regras que continuam valendo:** tudo local, sem custo. Cada fase num branch próprio com PR, e quem executa acompanha o CI no GitHub e mescla no minuto em que fica verde (regra do André de 2026-12-19 e correção dele das 15h27). Aprovações em lote no fim. Trabalho que só o Mac faz vai para a sessão do Mac por card assim que estiver pronto, sem esperar o fim do ciclo.

**Migrações:** o `main` está na 0015; a troca do juiz não usou migração. A próxima livre é a 0016, da primeira fase que precisar, depois de rebasear no `main`.

## Decisões de arquitetura
1. **Juízes diferentes não se comparam.** Uma regressão só é calculada quando experimento e baseline têm o mesmo `judge_kind` e o mesmo `judge_model` por métrica; senão a métrica entra em `regressions_incomparable` com o motivo `judge_changed`. Rejulgar um experimento cria um experimento novo (o antigo fica como estava), com a proveniência do juiz atual.
2. **OTLP: garantia continua sendo o padrão.** O modo atual (responder depois do flush) fica como padrão; um modo opcional responde ao receber, com fila em memória limitada, flush por tamanho ou tempo e 503 quando a fila enche, e o `/metrics` mostra a fila. Quem liga aceita perder o que estiver na fila se o processo cair.
3. ~~**Mais de um processo da API sem trocar a pilha.**~~ Retirada junto com a E1, cancelada pelo André em 2026-12-19 ("Aprovo, sem a E1", ao aprovar [o escopo](../2026-12-19-escopo/escopo-e-ciclos-restantes.md)); a API segue com um processo. Texto original: O limitador do modelo local passa a ser coordenado pelo banco (advisory lock ou contador com prazo), o cache do gateway continua por processo (documentado), e o `/metrics` agrega os processos (diretório compartilhado por processo, no padrão multiprocess do Prometheus, ou uma porta por processo). Nada de Redis novo.
4. **Prometheus opcional no compose.** Num profile `observability`, lendo API e worker com o token de um arquivo; regras de alerta para fila parada, 5xx, `not_evaluated` alto e backup velho.

## Tarefas
| # | Tarefa | Onde roda | Conflita com U3, Z1-C6, R1 ou W1? | Lane | Nível | Modelo/esforço |
|---|---|---|---|---|---|---|
| J1 | Notas comparáveis: regressão só com o mesmo juiz (`judge_changed`), rejulgar um experimento com o juiz atual (job e API), SDKs Python e TS | Nuvem | Não (evals e experimentos, sem web) | `[core]` | C4 | opus/medium |
| O1 | Ingestão OTLP sem o piso de 200 ms no modo opcional: fila limitada, flush por tamanho e tempo, 503 com fila cheia, métricas da fila; medição antes e depois com o script da C1 | Nuvem | Não (ingestão e armazenamento de spans) | `[arch]` | C4 | opus/medium |
| P1 | Prometheus no compose (profile `observability`), leitura de API e worker com token por arquivo, regras de alerta, guia em `docs/local.md` e prova no job `deploy` | Nuvem; compose real no Mac na V1 | Pouco: mexe no `compose.yaml`, que a R1 pode tocar; trazer o `main` antes de mesclar | `[arch]` | C3 | sonnet/medium + segurança |
| ~~E1~~ | **Cancelada pelo André em 2026-12-19.** Era: API com N processos (limitador coordenado, `/metrics` agregado, carga com 1, 2 e 4 processos) | — | — | — | — | — |
| K1 | Triagem do backlog do Z1 do Ciclo 7, com destino para cada item | Nuvem | — | `[audit]` | C3 | sonnet/medium |
| R2 | Resíduos do Z1 do Ciclo 7 no servidor, no backup e na carga (R1-L2, R1-L3, M1-L1, H1-06, H1-07, C1-01, C1-02); saiu da K1 | Nuvem | — | `[core]` | C3 | sonnet/medium |
| X2 | Resíduos do Z1 do Ciclo 7 no SDK TypeScript (X1-01 a X1-04); saiu da K1 | Nuvem | Rebasear na C1 do Ciclo 10 se mexer na API de experimentos | `[core]` | C3 | sonnet/medium |
| W2 | Resíduos do Z1 do Ciclo 7 na tela de operação (W1-L1, W1-L3, W1-L4, W1-N1); saiu da K1 | Nuvem | Trazer o `main` antes de mesclar (L1 do Ciclo 9 e W1 do Ciclo 10 também mexem em `apps/web/`) | `[design]` | C3 | sonnet/medium + a11y |
| V1 | No Mac: `make verify-local`, Prometheus no compose real, carga com Ollama num processo da API, rejulgar um baseline real com o 7b | **Só Mac** | — | `[core]` | C3 | sonnet/medium |
| Z1 | Auditoria final, relatório e PR | Nuvem | — | `[audit]` | C5 | opus/high |

## Critério de pronto
- **J1:** experimento e baseline com juízes diferentes dão `judge_changed` em vez de regressão, com teste que falhava antes; rejulgar cria experimento novo com a proveniência certa; SDKs expõem o motivo; CI verde.
- **O1:** no modo opcional, p50 da ingestão abaixo de 20 ms com 1 cliente no ClickHouse do CI; fila cheia dá 503; a fila aparece no `/metrics`; o modo padrão continua igual; CI verde.
- **P1:** `docker compose --profile observability up` sobe o Prometheus lendo API e worker; as regras carregam sem erro (`promtool check rules`); o token não aparece em log nem em imagem; revisão de segurança sem HIGH; prova no job `deploy`.
- **K1:** tabela de destinos do backlog do Z1 do Ciclo 7 no plano.
- **R2, X2, W2:** cada item com teste que falhava antes (ou checagem no job `deploy`, onde a issue diz); CI verde.
- **V1:** `make verify-local` em OK; Prometheus no compose real; números de carga com Ollama (nativo, com Metal); um baseline real rejulgado pelo 7b.
- **Z1:** zero CRITICAL e HIGH abertos, relatório em `docs/atlas/2026-12-19-ciclo8/`, backlog com destino.

## Ordem
1. **Já:** J1 ∥ O1 ∥ P1.
3. K1 depois do Z1 do Ciclo 7 (AND-100).
4. V1 no Mac por card assim que J1 e P1 estiverem no `main`.
5. R2 ∥ X2 ∥ W2, que saíram da K1, assim que houver vaga no limite de threads.
6. Z1 depois de todas.

| Tarefa | Bloqueada por |
|---|---|
| J1, O1, P1 | — |
| K1 | Z1 do Ciclo 7 (AND-100) |
| R2, X2, W2 | K1 (só para existir; não dependem de outra fase) |
| V1 | J1, O1, P1 |
| Z1 | todas as outras |

## Triagem do backlog do Z1 do Ciclo 7 (K1, AND-105)

Fonte: tabela "Backlog" e seção "Pendências e aprovações" de [`auditoria-final-z1.md`](../2026-12-19-ciclo7/auditoria-final-z1.md) (AND-100, PRs #68 a #71). O relatório mandava os LOW para o "Ciclo 10", mas o plano do Ciclo 10 (PR #67) não tem fase para nenhum deles; por isso a K1 os traz para três fases novas deste ciclo, agrupadas por área para andarem em paralelo. Todos os itens foram conferidos no `main` (`6a35c59`) e continuam abertos. A E1 cancelada não muda nada aqui: nenhum item dependia de vários processos da API.

| ID | Sev. | Achado (resumo) | Destino |
|---|---|---|---|
| W1-M2 | MEDIUM | A tela de operação mostra números do servidor inteiro a qualquer owner de projeto | **Não faremos.** Documentado em `docs/local.md` §2.10 no Z1; no uso de uma pessoa só não muda nada, e uma lista de administradores da plataforma só faria sentido com outros usuários, fora do escopo aprovado |
| W1-L1 | LOW | Caminho dinâmico no `operations-fetch.ts` leva o projeto inteiro para `.next/standalone` | W2 (AND-132) |
| W1-L3 | LOW | `res.text()` lê o `/metrics` inteiro antes do limite de tamanho | W2 (AND-132) |
| W1-L4 | LOW | Faltam testes de timeout e 3xx; ninguém procura o token no HTML de `/operations` | W2 (AND-132) |
| W1-N1 | LOW | Texto "A online_eval.score job" e `td` em vez de `th scope="row"` | W2 (AND-132) |
| R1-L2 | LOW | Reaper, GC e métrica da fila usam o relógio da máquina | R2 (AND-130) |
| R1-L3 | LOW | `db_now` faz uma consulta a mais por operação da fila no PostgreSQL | R2 (AND-130) |
| M1-L1 | LOW | `/metrics` do worker escuta em `0.0.0.0` por padrão fora do compose | R2 (AND-130) |
| H1-06 | LOW | Restauração de schema mais antigo não compara as contagens do PostgreSQL | R2 (AND-130) |
| H1-07 | LOW | Restauração não confere que o Docker é o local | R2 (AND-130) |
| C1-01 | LOW | p95 e p99 do Ollama com 13 a 15 amostras, sem mostrar n | R2 (AND-130) |
| C1-02 | LOW | Vazão subestimada quando a latência passa do aquecimento | R2 (AND-130) |
| X1-01 | LOW | Rotas de datasets, data-sets e experiments sem schema; `openapi:check` não pega mudança | X2 (AND-131) |
| X1-02 | LOW | Resposta 2xx não JSON vira `SyntaxError` cru | X2 (AND-131) |
| X1-03 | LOW | `filesFromDirectory` pula links simbólicos sem avisar | X2 (AND-131) |
| X1-04 | LOW | Download sem `x-content-sha256` não confere nada | X2 (AND-131) |
| V1-C7 | — | Falta conferir a tela de operação da W1 no compose real | Fica na V1 do Ciclo 7 (AND-99), só Mac, por card |
| `MATRIX_METRICS_TOKEN` no `web` | — | Token pelo ambiente, não por `secret`; aparece no `docker inspect` | Lista de aprovações em lote abaixo (decisão do André) |

## Riscos
- **O1 troca garantia por latência:** por isso fica opcional e desligada por padrão.
- **P1 pode expor o token:** token por arquivo, nunca em variável de ambiente impressa nem na imagem.
- **Ordem de corte:** P1, depois O1.

## Lista de aprovações em lote (não bloqueia)
- Publicar o SDK TypeScript num registro público (decisão do André).
- Revisar a decisão da W1 do Ciclo 7: o `web` recebe `MATRIX_METRICS_TOKEN` pelo ambiente, não por `secret` (aparece no `docker inspect`; o token só abre o `/metrics`, sem dados que identifiquem alguém).

## Linear
Projeto **MATRIX · Ciclo 8 — escala local, observabilidade em uso e notas comparáveis**.

| Tarefa | Issue |
|---|---|
| J1 | AND-101 |
| O1 | AND-102 |
| P1 | AND-103 |
| E1 | AND-104 (cancelada) |
| K1 | AND-105 |
| R2 | AND-130 |
| X2 | AND-131 |
| W2 | AND-132 |
| V1 | AND-106 |
| Z1 | AND-107 |
