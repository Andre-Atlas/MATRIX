# Auditoria final do Ciclo 8 (Z1, AND-107) — 2026-12-24

`ATLAS · audit · auditoria · large → leitura das fases no main, correção, relatório · lanes: auditoria`

Escopo: o Ciclo 8 como está no `main` depois da R2 (`ab1f433`): J1 (#54), O1 (#52), P1 (#51), K1 (#74), R2 (#86),
X2 (#79), W2 (#81) e as medidas da V1 no Mac (#59). A E1 (AND-104) foi cancelada pelo André e fica fora. Fases dos
Ciclos 9, 10 e 11 já estão no mesmo `main`: aqui só entram onde mudam o efeito de uma fase do Ciclo 8.

## Resumo

**0 CRITICAL e 0 HIGH.** Achados: 2 MEDIUM e 6 LOW. As duas MEDIUM e uma LOW foram corrigidas neste PR, cada uma com
teste novo; as outras LOW têm destino na tabela "Backlog".

| Frente | CRITICAL | HIGH | MEDIUM | LOW |
|---|---|---|---|---|
| Servidor (J1, O1, fila da R2) | 0 | 0 | 1 | 3 |
| Operação (P1, backup e carga da R2) | 0 | 0 | 1 | 3 |
| SDK TypeScript e web (X2, W2) | 0 | 0 | 0 | 0 |

## Como foi verificado, e o que não foi

- Leitura do diff de cada fase e do código atual em volta dele.
- CI conferido no GitHub: os check-runs do último commit de cada PR de código (#51, #52, #54, #79, #81, #86) estão
  todos em `success` ou `skipped`, e o CI do `main` em `ab1f433` passou.
- **As suítes não foram rodadas à parte nesta auditoria.** Instalar as dependências do projeto no computador da nuvem
  espera o OK do André; por isso a prova é o CI, inclusive a deste PR.
- Rodado aqui, sem instalar nada: `scripts/check_compose.py` ("compose OK"), `make -n observability-up` nos dois modos e
  `test_c1_load_report.py` com um `httpx` mínimo de mentira (12 passam; com o script antigo, o teste novo falha).
- Os outros dois testes novos falham no código anterior por construção (o `uvicorn.run` não recebia
  `timeout_graceful_shutdown`, e o alvo `observability-up` não existia); isso foi lido, não executado.
- O Mac não foi usado. As conferências da V1 (AND-106) valem para o código de 2026-12-19.

## Conferência do plano

| Tarefa | Issue | Critério do plano | Situação no `main` |
|---|---|---|---|
| J1 | AND-101 | juízes diferentes não dão regressão; rejulgar cria experimento novo com a proveniência certa; SDKs expõem o motivo | atendido; o motivo se chama `judge_model`, não `judge_changed` (ADR-021). Conferido no Mac com baseline do 1.5b |
| O1 | AND-102 | p50 < 20 ms com 1 cliente; fila cheia dá 503; fila no `/metrics`; padrão igual | atendido (2,55 ms no CI, 1,7 ms no Mac); a parada normal nem sempre gravava a fila (O1-01), corrigido aqui |
| P1 | AND-103 | Prometheus lê API e worker; regras sem erro; token fora de logs e imagens | atendido (6 regras com testes do `promtool`; token procurado no job `deploy`); o comando do guia desfazia o Ollama nativo no Mac (P1-01), corrigido aqui |
| K1 | AND-105 | destino para cada item do Z1 do Ciclo 7 | atendido: 15 LOW em R2, X2 e W2, e a MEDIUM em "não faremos" |
| R2 | AND-130 | os 7 itens e o teste instável, com teste ou checagem no `deploy` | atendido; a janela nova da carga deixava de contar erros tardios (R2-01), corrigido aqui |
| X2 | AND-131 | X1-01 a X1-04 com teste | atendido (teste de contrato, `MatrixError`, links simbólicos, download sem sha256 recusado; o servidor sempre manda o cabeçalho) |
| W2 | AND-132 | W1-L1, L3, L4 e N1 | atendido; o job `deploy` abre `/operations` com o token real e o procura no HTML, no RSC, nos cabeçalhos e nos scripts |
| V1 | AND-106 | `verify-local`, Prometheus real, carga com Ollama, baseline rejulgado | feita no Mac em 2026-12-19 (`v1-mac-medidas.md`) |

## Corrigido neste Z1

| ID | Sev. | Achado | Correção |
|---|---|---|---|
| O1-01 | MEDIUM | Na parada, o `uvicorn` esperava sem limite as requisições em andamento e só depois gravava a fila OTLP. Com uma resposta longa em curso (modelo local em stream), o SIGKILL do Docker chegava antes, aos 10 s, e a fila se perdia, embora o guia prometesse gravá-la num SIGTERM. O trace do gateway (Ciclo 10, ligado por padrão) passa pelo mesmo caminho. | A API espera até 10 s pelas requisições, cancela as que sobram e grava as filas; `stop_grace_period: 30s` na `api`. Teste que confere a soma dos prazos. |
| P1-01 | MEDIUM | O guia mandava ligar o Prometheus com `docker compose -f deploy/compose.yaml --profile observability up -d`. No Mac, desde a M0 do Ciclo 9, isso recria `api` e `worker` sem o `compose.ollama-native.yaml`: os dois passam a procurar o Ollama em contêiner, que não está no ar, e o juiz e os modelos locais param até o próximo `make up`. | Alvo `make observability-up`, com os mesmos arquivos do `make up`; guia e comentários trocados. Teste nos dois modos. |
| R2-01 | LOW | Desde a C1-02, um erro que termina depois da janela de medida não era contado. Uma requisição presa até o tempo limite do cliente termina depois, então o smoke do CI passava com parte dos clientes travada. | Erro conta sempre que termina depois de a janela abrir; vazão e latência continuam como estavam. |

## Backlog (LOW, com destino)

| ID | Achado | Destino |
|---|---|---|
| O1-02 | Se o tempo de esvaziar acaba com uma gravação travada, os spans dela não entram em `matrix_otlp_queue_dropped_spans_total`. A perda existe, só a conta sai menor. | Só se o André ligar o modo `queued` (lista de aprovações): corrigir antes de ligar |
| O1-03 | A fila é limitada por número de spans (100 000), não por bytes; com entradas e saídas grandes ela pode ocupar vários GB antes de responder 503. Documentado em `docs/otlp-ingest.md`. | Idem: pôr um limite por bytes antes de ligar |
| P1-02 | Nenhuma regra de alerta avisa de spans perdidos pela fila. | Idem: regra junto com a decisão |
| P1-03 | Os outros contêineres do compose alcançam `prometheus:9090` e `backup-status:9100`, sem login. Só contagens, sem dado de projeto. | **Não faremos:** uso de uma pessoa, tudo local, documentado em `docs/local.md` §2.9 |
| J1-01 | O botão de rejulgar na web ficou "para depois da W1" no ADR-021 e nenhuma fase o pegou. A API e os SDKs já rejulgam. | W2 do Ciclo 10 (AND-127) |

## Fora do ciclo, achado no caminho

O workflow diário `audit` está vermelho no `main` desde 2026-12-22, no `pip-audit` do SDK Python: `transformers` 5.22.2
(CVE-2026-145808, corrigido na 5.25.0) e `lightgbm` 4.7.0 (CVE-2026-92786, sem versão corrigida listada). São extras
do SDK, fora do servidor e das imagens; a gravidade dos dois não foi avaliada aqui. Destino: Z1 do Ciclo 9 (AND-117).

## Pendências e aprovações (não bloqueiam)

- Continuam na lista em lote do plano: publicar o SDK TypeScript, ligar o OTLP `queued` no compose (agora com
  O1-02, O1-03 e P1-02 antes) e o `MATRIX_METRICS_TOKEN` do `web` por ambiente.
- Nova: rodar as suítes no computador da nuvem exige instalar as dependências do projeto.
- No Mac, usar `make observability-up` no lugar do comando antigo.
