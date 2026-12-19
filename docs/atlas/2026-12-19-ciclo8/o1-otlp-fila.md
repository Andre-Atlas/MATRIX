# O1 · Ingestão OTLP sem o piso de 200 ms: medição antes e depois

Issue AND-102 (Ciclo 8). Como funciona e como ligar: `docs/otlp-ingest.md`.

## O que mudou

- `MATRIX_OTLP_INGEST_MODE=sync` continua o padrão e não mudou: `POST /v1/traces` responde depois que o
  ClickHouse grava (`async_insert=1`, `wait_for_async_insert=1`).
- `MATRIX_OTLP_INGEST_MODE=queued` responde assim que o lote foi decodificado, validado e entrou numa fila em
  memória limitada (`MATRIX_OTLP_QUEUE_MAX_SPANS`, padrão 100 000 spans). Uma thread grava a fila por tamanho
  (`MATRIX_OTLP_QUEUE_FLUSH_SPANS`, 10 000) ou tempo (`MATRIX_OTLP_QUEUE_FLUSH_INTERVAL_MS`, 1 s), com insert
  comum, e depois roda os ganchos de ingestão (regras, avaliação online). Fila cheia dá 503 com
  `Retry-After: 1`. Na parada normal a fila é gravada por até `MATRIX_OTLP_QUEUE_DRAIN_SECONDS` (5 s). O que
  estiver na fila se perde se o processo cair: é a troca aceita por quem liga o modo.
- O `/metrics` da API mostra a fila: ocupação, capacidade, recusas, gravações, duração e spans descartados
  (`docs/metrics.md`).
- O CI ganhou o passo "Load smoke (queued OTLP ingestion, O1)": 1 cliente, 5 s, contra o ClickHouse do job;
  falha com qualquer erro ou p50 de 20 ms ou mais.

## Como medir

O script da C1, só o cenário `otlp` (lote de 10 spans, trace novo a cada vez), 15 s por nível depois de 2 s
de aquecimento, nos dois modos:

```
MATRIX_DATABASE_URL=postgresql+psycopg://... MATRIX_SPAN_STORE=clickhouse \
MATRIX_CLICKHOUSE_URL=http://localhost:8123 MATRIX_CLICKHOUSE_DATABASE=matrix_load \
  uv run --project server python scripts/load_gateway_otlp.py --scenarios otlp --concurrency 1,16,64 \
  --duration 15 --json o1-otlp-sync.json
# o mesmo com MATRIX_OTLP_INGEST_MODE=queued e --json o1-otlp-queued.json
```

Máquina: nuvem, 4 CPUs, Python 3.13.18, PostgreSQL 16 (pgvector) e ClickHouse 24.8.14 em containers no mesmo
host, as imagens do CI. Base `4223479` (main) mais este PR. Os números comparam os dois modos na mesma máquina,
não valem como absolutos.

## Resultado

| Modo | Concorrência | Req/s | Spans/s | p50 (ms) | p95 (ms) | p99 (ms) | Máx (ms) | Erros |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| sync | 1 | 14.1 | 140.6 | 70.58 | 72.35 | 75.67 | 78.09 | 0 |
| sync | 16 | 55.8 | 558.3 | 296.67 | 346.4 | 360.13 | 378.49 | 0 |
| sync | 64 | 112.7 | 1126.8 | 540.16 | 737.82 | 798.65 | 955.08 | 0 |
| queued | 1 | 222.5 | 2225.0 | **3.69** | 5.59 | 10.75 | 136.32 | 0 |
| queued | 16 | 277.0 | 2770.1 | 52.26 | 86.48 | 183.3 | 333.36 | 0 |
| queued | 64 | 216.5 | 2164.5 | 201.19 | 794.02 | 1218.7 | 2404.23 | 0 |

JSON: `o1-otlp-sync.json` e `o1-otlp-queued.json`.

1. **Com 1 cliente o p50 cai de 70,6 ms para 3,7 ms** (meta: abaixo de 20 ms) e a vazão sobe 16 vezes (14 para
   222 req/s). O passo do CI repete a medida a cada PR; aqui ele deu p50 de 3,6 ms.
2. **Nesta máquina o modo sync ficou em ~70 ms com 1 cliente**, não nos ~27 ms de p50 da C1 (o p95 da C1 era
   230 ms). É o mesmo efeito: a requisição espera o flush do `async_insert`, cujo tempo varia com o
   servidor. O que importa é que no modo queued ele some.
3. **Com 16 e 64 clientes o limite volta a ser a CPU do processo da API**, como no chat da C1 (teto de
   ~110 req/s por processo no chat; aqui ~220 a 280 req/s com lotes de 10 spans). A latência cresce em fila
   no próprio processo, não na espera do ClickHouse. Escalar isso continua sendo mais processos da API.
4. **Nada se perdeu:** depois da rodada queued o ClickHouse tinha 124 260 spans do projeto da medição, mais do
   que os 108 630 das requisições medidas (o resto é do aquecimento); a fila nunca encheu (0 respostas 503).

## O que fica para depois

- **V1 (Mac):** repetir as duas rodadas no Mac para a coluna de referência local.
- O modo continua desligado por padrão (plano do Ciclo 8, decisão 2). Ligar no compose é decisão do André.
