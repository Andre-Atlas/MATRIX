# Ciclo 8 — Escala local, observabilidade em uso e notas comparáveis

`ATLAS · feature+perf · arquitetura, operação, auditoria · standard → plano, execução por tarefas, revisão, auditoria final · lanes: arquitetura, auditoria`

## Contexto
Do Ciclo 7 estão no `main` H1 (backup e restauração, PR #41), M1 (`/metrics`, PR #42), X1 (SDK TypeScript, PR #40) e C1 (carga, PR #43); faltam R1 (espera o Z1 do Ciclo 6), W1 (tela de operação), V1 no Mac e Z1. Do Ciclo 6 rodam a U3 e o Z1. O juiz padrão é o `qwen2.5:7b` desde o PR #39 (ADR-020). A pedido do André (2026-12-19 13h44), o Ciclo 8 é planejado agora e começa enquanto os outros terminam.

O que o Ciclo 7 mediu e deixou anotado:

1. **O chat tem teto de ~110 req/s por processo da API**, limitado pela CPU do próprio processo, e o compose roda um processo só (`c1-carga.md`, item 1). Escalar pede mais processos, mas hoje o limitador do modelo local, o cache do gateway e o registro do `/metrics` vivem dentro de cada processo.
2. **A ingestão OTLP no ClickHouse tem piso de ~200 ms por requisição**, porque `async_insert=1` com `wait_for_async_insert=1` faz cada requisição esperar o flush (`storage/spans.py:572`, `c1-carga.md`, item 3).
3. **O `/metrics` existe, mas ninguém o lê.** O worker expõe a porta 9464 só na rede do compose; não há Prometheus nem regra de alerta.
4. **Notas de juízes diferentes ainda são comparadas** (ADR-020, consequências): um experimento julgado pelo 7b contra um baseline julgado pelo 1.5b calcula regressões; hoje só a mistura de real com simulado vira `regressions_incomparable` (`api/experiments.py:301`). Os baselines antigos precisam ser julgados de novo.
5. **O Z1 do Ciclo 7** ainda vai deixar backlog, que entra pela K1.

**Fora do ciclo, como decisão do André:** publicar o SDK TypeScript num registro público (ação pública). Fica na lista de aprovações em lote, não como fase.

**Regras que continuam valendo:** tudo local, sem custo. Cada fase num branch próprio com PR, e quem executa acompanha o CI no GitHub e mescla no minuto em que fica verde (regra do André de 2026-12-19 e correção dele das 15h27). Aprovações em lote no fim. Trabalho que só o Mac faz vai para a sessão do Mac por card assim que estiver pronto, sem esperar o fim do ciclo.

**Migrações:** o `main` está na 0015; a troca do juiz não usou migração. A próxima livre é a 0016, da primeira fase que precisar, depois de rebasear no `main`.

## Decisões de arquitetura
1. **Juízes diferentes não se comparam.** Uma regressão só é calculada quando experimento e baseline têm o mesmo `judge_kind` e o mesmo `judge_model` por métrica; senão a métrica entra em `regressions_incomparable` com o motivo `judge_changed`. Rejulgar um experimento cria um experimento novo (o antigo fica como estava), com a proveniência do juiz atual.
2. **OTLP: garantia continua sendo o padrão.** O modo atual (responder depois do flush) fica como padrão; um modo opcional responde ao receber, com fila em memória limitada, flush por tamanho ou tempo e 503 quando a fila enche, e o `/metrics` mostra a fila. Quem liga aceita perder o que estiver na fila se o processo cair.
3. **Mais de um processo da API sem trocar a pilha.** O limitador do modelo local passa a ser coordenado pelo banco (advisory lock ou contador com prazo), o cache do gateway continua por processo (documentado), e o `/metrics` agrega os processos (diretório compartilhado por processo, no padrão multiprocess do Prometheus, ou uma porta por processo). Nada de Redis novo.
4. **Prometheus opcional no compose.** Num profile `observability`, lendo API e worker com o token de um arquivo; regras de alerta para fila parada, 5xx, `not_evaluated` alto e backup velho.

## Tarefas
| # | Tarefa | Onde roda | Conflita com U3, Z1-C6, R1 ou W1? | Lane | Nível | Modelo/esforço |
|---|---|---|---|---|---|---|
| J1 | Notas comparáveis: regressão só com o mesmo juiz (`judge_changed`), rejulgar um experimento com o juiz atual (job e API), SDKs Python e TS | Nuvem | Não (evals e experimentos, sem web) | `[core]` | C4 | opus/medium |
| O1 | Ingestão OTLP sem o piso de 200 ms no modo opcional: fila limitada, flush por tamanho e tempo, 503 com fila cheia, métricas da fila; medição antes e depois com o script da C1 | Nuvem | Não (ingestão e armazenamento de spans) | `[arch]` | C4 | opus/medium |
| P1 | Prometheus no compose (profile `observability`), leitura de API e worker com token por arquivo, regras de alerta, guia em `docs/local.md` e prova no job `deploy` | Nuvem; compose real no Mac na V1 | Pouco: mexe no `compose.yaml`, que a R1 pode tocar; trazer o `main` antes de mesclar | `[arch]` | C3 | sonnet/medium + segurança |
| E1 | API com N processos: limitador do modelo local coordenado pelo banco, `/metrics` agregado entre processos, `MATRIX_API_WORKERS` no compose; carga da C1 com 1, 2 e 4 processos | Nuvem | Sim (gateway, como a R1): depois da R1 | `[arch]` | C4 | opus/medium |
| K1 | Triagem do backlog do Z1 do Ciclo 7, com destino para cada item | Nuvem | — | `[audit]` | C3 | sonnet/medium |
| V1 | No Mac: `make verify-local`, Prometheus no compose real, carga com Ollama e N processos da API, rejulgar um baseline real com o 7b | **Só Mac** | — | `[core]` | C3 | sonnet/medium |
| Z1 | Auditoria final, relatório e PR | Nuvem | — | `[audit]` | C5 | opus/high |

## Critério de pronto
- **J1:** experimento e baseline com juízes diferentes dão `judge_changed` em vez de regressão, com teste que falhava antes; rejulgar cria experimento novo com a proveniência certa; SDKs expõem o motivo; CI verde.
- **O1:** no modo opcional, p50 da ingestão abaixo de 20 ms com 1 cliente no ClickHouse do CI; fila cheia dá 503; a fila aparece no `/metrics`; o modo padrão continua igual; CI verde.
- **P1:** `docker compose --profile observability up` sobe o Prometheus lendo API e worker; as regras carregam sem erro (`promtool check rules`); o token não aparece em log nem em imagem; revisão de segurança sem HIGH; prova no job `deploy`.
- **E1:** com 2 e 4 processos, o limitador do modelo local respeita o teto somado (teste de concorrência), o `/metrics` mostra a soma, e a carga da C1 sobe com os processos (números no relatório); CI verde.
- **K1:** tabela de destinos do backlog do Z1 do Ciclo 7 no plano.
- **V1:** `make verify-local` em OK; Prometheus no compose real; números de carga com Ollama e N processos; um baseline real rejulgado pelo 7b.
- **Z1:** zero CRITICAL e HIGH abertos, relatório em `docs/atlas/2026-12-19-ciclo8/`, backlog com destino.

## Ordem
1. **Já:** J1 ∥ O1 ∥ P1.
2. E1 depois da R1 do Ciclo 7 (AND-97).
3. K1 depois do Z1 do Ciclo 7 (AND-100).
4. V1 no Mac por card assim que J1, P1 e E1 estiverem no `main` (pode começar pela parte de J1 e P1).
5. Z1 depois de todas.

| Tarefa | Bloqueada por |
|---|---|
| J1, O1, P1 | — |
| E1 | R1 do Ciclo 7 (AND-97) |
| K1 | Z1 do Ciclo 7 (AND-100) |
| V1 | J1, O1, P1, E1 |
| Z1 | todas as outras |

## Riscos
- **E1 mexe em limitador e métricas compartilhados:** é a fase de maior risco; roda depois da R1 e com teste de concorrência.
- **O1 troca garantia por latência:** por isso fica opcional e desligada por padrão.
- **P1 pode expor o token:** token por arquivo, nunca em variável de ambiente impressa nem na imagem.
- **Ordem de corte:** P1, depois O1.

## Lista de aprovações em lote (não bloqueia)
- Publicar o SDK TypeScript num registro público (decisão do André).

## Linear
Projeto **MATRIX · Ciclo 8 — escala local, observabilidade em uso e notas comparáveis**.

| Tarefa | Issue |
|---|---|
| J1 | AND-101 |
| O1 | AND-102 |
| P1 | AND-103 |
| E1 | AND-104 |
| K1 | AND-105 |
| V1 | AND-106 |
| Z1 | AND-107 |
