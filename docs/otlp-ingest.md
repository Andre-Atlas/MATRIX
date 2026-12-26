# Ingestão OTLP: modo `sync` e modo `queued`

`POST /v1/traces` recebe spans OTLP/HTTP (protobuf ou JSON, gzip opcional). Fase O1 do Ciclo 8 (AND-102).

## Os dois modos

| | `sync` (padrão) | `queued` (opcional) |
|---|---|---|
| Quando responde 200 | Depois que o armazenamento de spans tem os spans. No ClickHouse, depois do flush do `async_insert` (`wait_for_async_insert=1`), que espera de 5 a 50 ms conforme o movimento. Até 26/12/2026 eram de 50 a 200 ms, o padrão do ClickHouse. | Assim que o lote foi decodificado, validado e entrou na fila em memória. |
| Garantia | Um 200 quer dizer gravado. | Um 200 quer dizer aceito. **O que estiver na fila se perde se o processo da API cair** (SIGKILL, falta de memória, travamento). |
| Fila cheia | Não há fila. | 503 com `Retry-After: 1`; o lote inteiro fica de fora e o exportador OTLP tenta de novo. |
| Ganchos de ingestão (regras, avaliação online) | Na própria requisição. | Na thread que grava a fila, logo depois de cada gravação, na ordem de chegada. |
| Como grava no ClickHouse | `async_insert=1`, `wait_for_async_insert=1`, espera de 5 a 50 ms (`ASYNC_INSERT_SETTINGS`) | Insert comum, síncrono, em lotes montados pela fila (o servidor não precisa juntar nada). |

Nos dois modos as respostas 400 (corpo ilegível), 413 (corpo ou atributos grandes demais), 415 (tipo ou codificação) e o `partial_success` com os spans recusados são iguais: a decodificação e a validação continuam na requisição.

## Como ligar

```
MATRIX_OTLP_INGEST_MODE=queued
MATRIX_OTLP_QUEUE_MAX_SPANS=100000        # tamanho máximo da fila, em spans
MATRIX_OTLP_QUEUE_FLUSH_SPANS=10000       # grava quando junta isso...
MATRIX_OTLP_QUEUE_FLUSH_INTERVAL_MS=1000  # ...ou quando o lote mais antigo tem essa idade
MATRIX_OTLP_QUEUE_DRAIN_SECONDS=5         # na parada normal (SIGTERM), tempo para gravar o que sobrou
```

No compose as cinco variáveis chegam à API pelo `deploy/.env` (padrão `sync`).

- **Memória:** a fila guarda no máximo `MATRIX_OTLP_QUEUE_MAX_SPANS` spans já normalizados, mais o lote que está sendo decodificado. Conte alguns KB por span com atributos comuns; com entradas e saídas grandes, até `MATRIX_MAX_ATTRIBUTE_CHARS` por atributo.
- **Lote maior que a fila inteira:** é gravado na própria requisição, como no modo `sync`, para não ficar recebendo 503 para sempre.
- **Parada:** no SIGTERM a API espera até 10 s pelas requisições em andamento, cancela as que sobrarem (uma resposta longa de modelo local, por exemplo), para de aceitar lotes (503) e grava o que está na fila por até `MATRIX_OTLP_QUEUE_DRAIN_SECONDS`; o trace do gateway tem depois o mesmo tempo. No compose a `api` tem 30 s para parar (`stop_grace_period`): mantenha a variável em no máximo 9, ou o SIGKILL do Docker chega antes. O que sobrar é contado em `matrix_otlp_queue_dropped_spans_total{reason="shutdown"}`.
- **ClickHouse fora do ar:** cada gravação que falha é tentada de novo com espera crescente (0,5 s, 1 s, 2 s, 4 s e depois a cada 5 s, ~1 min no total). Enquanto isso a fila continua enchendo e, cheia, responde 503. Esgotadas as tentativas, aquele lote é descartado e contado em `matrix_otlp_queue_dropped_spans_total{reason="store_error"}`, e a fila segue com os próximos.
- **Vários processos da API:** cada processo tem a sua fila.

## Métricas

Com `MATRIX_METRICS_TOKEN`, o `/metrics` da API mostra a fila: `matrix_otlp_queue_spans`, `matrix_otlp_queue_capacity_spans`, `matrix_otlp_queue_rejected_spans_total`, `matrix_otlp_queue_flushes_total{outcome}`, `matrix_otlp_queue_flush_duration_seconds` e `matrix_otlp_queue_dropped_spans_total{reason}`. Descrição em `docs/metrics.md`.

## Quando usar

Os exportadores OTLP já mandam em lote e em paralelo, então o piso de ~200 ms do modo `sync` pesa pouco para eles. O modo `queued` serve quando quem manda espera a resposta em série (um cliente, requisições pequenas) e aceita perder alguns segundos de spans se a API cair. Medição antes e depois: `docs/atlas/2026-12-19-ciclo8/o1-otlp-fila.md`.
