# Métricas Prometheus da plataforma (`/metrics`)

A API e o worker expõem cada um o seu `/metrics` no formato de texto do Prometheus (0.0.4). Fase M1 do Ciclo 7.

## Como ligar

- **Desligado por padrão.** Sem `MATRIX_METRICS_TOKEN`, a API nem registra a rota: `/metrics` responde `404` em qualquer método, como qualquer caminho desconhecido, e o worker não abre porta nenhuma.
- **Com o token**, as duas pontas exigem `Authorization: Bearer <token>` e respondem `401` com token ausente ou errado. A comparação é em tempo constante.
- Token com menos de 16 caracteres conta como não definido: `/metrics` fica desligado e o processo avisa no log. Gere um aleatório, por exemplo `openssl rand -hex 32`.
- **API:** `GET http://api:8000/metrics`.
- **Worker:** `GET http://worker:9464/metrics` (`MATRIX_WORKER_METRICS_PORT`, `MATRIX_WORKER_METRICS_HOST`). O padrão do código é `127.0.0.1`: um worker fora do compose (`make worker-host`) atende só nesta máquina. O compose define `MATRIX_WORKER_METRICS_HOST=0.0.0.0` no `worker` para o Prometheus e a web o alcançarem pela rede do compose; a porta fica só nessa rede interna e não é publicada no host. Para expor um worker de fora do compose à rede de monitoramento, defina o endereço dela à mão. O worker atende no máximo 4 conexões ao mesmo tempo e fecha as demais.
- As respostas vêm com `Cache-Control: no-store`.

O Prometheus do perfil `observability` do compose já lê os dois, com regras de alerta: veja [`docs/local.md`](local.md), seção 2.9. Exemplo de scrape num Prometheus seu:

```yaml
scrape_configs:
  - job_name: matrix-api
    authorization: {credentials_file: /etc/prometheus/matrix_metrics_token}
    static_configs: [{targets: ["api:8000"]}]
  - job_name: matrix-worker
    authorization: {credentials_file: /etc/prometheus/matrix_metrics_token}
    static_configs: [{targets: ["worker:9464"]}]
```

## O que nunca entra

Nenhum rótulo leva projeto, chave, usuário, e-mail, nome de modelo, caminho cru, consulta ou texto de erro. O código recusa esses nomes de rótulo (`FORBIDDEN_LABELS` em `server/src/matrix_server/metrics.py`), todo valor de rótulo sai de um conjunto fixo (fora dele vira `other`) e cada métrica guarda no máximo 2000 combinações de rótulos (as seguintes entram como `other`).

## Métricas

`Onde` diz quem serve a métrica. O gateway e o juiz rodam onde forem chamados, então os dois processos as expõem (o gateway roda na API; o juiz, quase sempre no worker).

| Métrica | Tipo | Rótulos | Onde | O que mede |
|---|---|---|---|---|
| `matrix_process_start_time_seconds` | gauge | — | API e worker | Início do processo (epoch, segundos). |
| `matrix_metrics_collector_errors_total` | counter | `collector` | API e worker | Scrapes em que uma leitura feita na hora falhou (`job_queue`, `worker_slots`); as séries dela ficaram de fora. |
| `matrix_http_requests_total` | counter | `method`, `route`, `status` | API | Requisições HTTP por método, modelo de rota (`/api/v1/runs/{run_id}`; `unmatched` quando nenhuma rota casou e em toda resposta 404 ou 405) e código de status. Se o limite de séries for atingido, `method` e `status` continuam como vieram, para nenhum 5xx sumir. |
| `matrix_http_request_duration_seconds` | histogram | `method`, `route` | API | Da chegada ao último byte da resposta (um stream conta até terminar). |
| `matrix_http_requests_in_flight` | gauge | — | API | Requisições sendo atendidas agora. |
| `matrix_jobs` | gauge | `kind`, `state` | API | Jobs abertos na fila por tipo e estado: `queued` (pode rodar já), `scheduled` (esperando o `run_after`: espera de nova tentativa ou job periódico do sistema) e `running`. Lido do banco a cada scrape; no PostgreSQL, "já" é o relógio do banco (`statement_timestamp()`), o mesmo com que o `run_after` é gravado e os jobs são pegos, e não o relógio da máquina da API. |
| `matrix_jobs_oldest_queued_age_seconds` | gauge | `kind` | API | Quanto o job `queued` mais antigo de cada tipo esperou desde que pôde rodar. |
| `matrix_otlp_queue_spans` | gauge | — | API | Spans que o `POST /v1/traces` aceitou no modo `queued` e ainda não gravou no armazenamento de spans (a gravação em andamento conta). Perdidos se o processo cair. Sem série no modo `sync`. Ver `docs/otlp-ingest.md`. |
| `matrix_otlp_queue_capacity_spans` | gauge | — | API | Tamanho máximo da fila (`MATRIX_OTLP_QUEUE_MAX_SPANS`); um lote que não cabe recebe 503. |
| `matrix_otlp_queue_rejected_spans_total` | counter | — | API | Spans recusados com 503 porque a fila estava cheia (o exportador tenta de novo). |
| `matrix_otlp_queue_flushes_total` | counter | `outcome` | API | Gravações da fila no armazenamento de spans por resultado: `ok` ou `error` (tentada de novo com espera crescente). |
| `matrix_otlp_queue_flush_duration_seconds` | histogram | — | API | Duração de uma gravação da fila. |
| `matrix_otlp_queue_dropped_spans_total` | counter | `reason` | API | Spans que a fila aceitou (200) e nunca gravou: `store_error` (todas as tentativas falharam, ~1 min) ou `shutdown` (ainda na fila quando acabou o tempo de esvaziar na parada). |
| `matrix_gateway_trace_spans_total` | counter | `outcome` | API | Spans das chamadas de chat do gateway (X1, ciclo 10; `docs/gateway-trace.md`) por resultado: `written` (gravado no armazenamento de spans) ou `dropped` (fila cheia, armazenamento falhando depois de uma nova tentativa, ou ainda na fila na parada). Um span perdido nunca derruba a chamada. |
| `matrix_sandbox_trace_spans_total` | counter | `outcome` | worker | Spans das amostras de sandbox gravadas como trace (I1, ciclo 10; `docs/sandbox-trace.md`) por resultado: `written` ou `dropped` (falha ao montar ou gravar depois de uma nova tentativa). Um span perdido nunca derruba a execução. |
| `matrix_gateway_requests_total` | counter | `endpoint`, `provider`, `outcome` | API e worker | Requisições do gateway por endpoint (`chat`, `embeddings`), provedor que respondeu (`openai`, `anthropic`, `ollama`, `mock`, `cache`; outro vira `other`) e resultado (`direct`, `fallback`, `cache_hit`, `error`, `cancelled`). A taxa de cache é `cache_hit` sobre o total. |
| `matrix_gateway_attempt_errors_total` | counter | `endpoint`, `provider` | API e worker | Tentativas que falharam dentro de uma cascata de fallback (a requisição ainda pode ter sido atendida). |
| `matrix_gateway_request_duration_seconds` | histogram | `endpoint`, `outcome` | API e worker | Latência da requisição como o gateway a registra. |
| `matrix_judge_calls_total` | counter | `provider`, `outcome` | API e worker | Chamadas de modelo do juiz LLM por tipo de provedor (`ollama`, `openai_compatible`, `anthropic`, `fake`) e resultado: `ok`, `provider_error` (a chamada falhou) ou `parse_error` (respondeu, mas a saída não pôde ser lida; pode ser perguntada de novo). |
| `matrix_judge_call_duration_seconds` | histogram | `provider` | API e worker | Duração de uma chamada de modelo do juiz. |
| `matrix_judge_not_evaluated_total` | counter | `metric`, `reason` | API e worker | Resultados `not_evaluated` (nenhuma nota inventada) por tipo de métrica (`faithfulness`, `g_eval`, …) e motivo: `parse_error`, `timeout` (orçamento de tempo do juiz) ou `no_output` (o juiz não achou o que avaliar numa resposta não vazia). |
| `matrix_worker_jobs_total` | counter | `kind`, `outcome` | worker | Tentativas de job que este worker terminou, por tipo e resultado: `done`, `retry` (falhou e vai rodar de novo), `failed` (de vez) ou `lost` (a vaga passou para outro worker). |
| `matrix_worker_job_duration_seconds` | histogram | `kind` | worker | Duração de uma tentativa de job neste worker. |
| `matrix_worker_slots` | gauge | `lane` | worker | Vagas configuradas por faixa (`general`, `system`). |
| `matrix_worker_slots_busy` | gauge | `lane` | worker | Vagas rodando um job agora. |

`kind` é o tipo do job (`benchmark.run`, `online_eval.score`, …), escrito pelo próprio código do servidor; ainda assim o rótulo só aceita nomes nesse formato e no máximo 64 tipos, e o resto vira `other`.

Os histogramas de requisição e do juiz usam os limites `0.005 … 60` segundos; o de jobs, `0.1 … 3600` segundos.

## Consultas úteis

- Erros 5xx da API: `sum(rate(matrix_http_requests_total{status=~"5.."}[5m]))`
- p95 por rota: `histogram_quantile(0.95, sum by (le, route) (rate(matrix_http_request_duration_seconds_bucket[5m])))`
- Fila parada: `max(matrix_jobs_oldest_queued_age_seconds) > 300`
- Taxa de cache do gateway: `sum(rate(matrix_gateway_requests_total{outcome="cache_hit"}[15m])) / sum(rate(matrix_gateway_requests_total[15m]))`
- Taxa de `not_evaluated` do juiz: `sum(rate(matrix_judge_not_evaluated_total[1h]))`
- Vagas ocupadas: `sum(matrix_worker_slots_busy) / sum(matrix_worker_slots)`
- Trace do sandbox: perda `increase(matrix_sandbox_trace_spans_total{outcome="dropped"}[1h]) > 0`
- Trace do gateway: perda `increase(matrix_gateway_trace_spans_total{outcome="dropped"}[1h]) > 0`
- Fila de ingestão OTLP (modo `queued`): ocupação `matrix_otlp_queue_spans / matrix_otlp_queue_capacity_spans`; perda `increase(matrix_otlp_queue_dropped_spans_total[1h]) > 0`
