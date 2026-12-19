# C1 · Teste de carga do gateway e da ingestão OTLP: linha de base

Issue AND-96 (Ciclo 7). Primeira medida de vazão e de p50/p95/p99 com concorrência. Os benchmarks que já
existiam (`bench_gateway_roundtrips.py`, `bench_online_evals.py`) medem uma requisição ou uma consulta.

## Como medir

`scripts/load_gateway_otlp.py` sobe a API num processo filho (uvicorn, um processo, como o `matrix-api`,
em `127.0.0.1`) com o provedor mock do gateway sem latência simulada (`simulated_latency_ms=0`), então os
números são o custo do próprio MATRIX: autenticação, limites, cache, log da requisição, decodificação e
gravação dos spans. A carga sai do processo pai (`httpx.AsyncClient`): `N` clientes em ciclo fechado, cada
um manda a próxima requisição assim que a anterior responde, por 15 s por cenário, depois de 2 s de
aquecimento que não entram na conta.

| Cenário | O que manda |
|---|---|
| `chat-miss` | `POST /api/v1/gateway/chat/completions`, prompt novo a cada vez (cache miss) |
| `chat-hit` | o mesmo prompt sempre (hit no cache exato depois da primeira) |
| `stream` | `stream: true`, prompt novo a cada vez; latência até o fim do stream e até o primeiro chunk (TTFB) |
| `otlp` | `POST /v1/traces`, protobuf, lote de 10 spans com trace novo a cada vez |

Para repetir (banco e armazenamento de spans das variáveis de sempre; sem `MATRIX_DATABASE_URL`, SQLite
temporário). Só contra um banco descartável: a rodada cria um projeto e deixa as linhas lá.

```
MATRIX_DATABASE_URL=postgresql+psycopg://... MATRIX_SPAN_STORE=clickhouse \
MATRIX_CLICKHOUSE_URL=http://localhost:8123 MATRIX_CLICKHOUSE_DATABASE=matrix_load \
  uv run --project server python scripts/load_gateway_otlp.py --concurrency 1,16,64 --duration 15 --json saida.json
```

`--smoke` é a rodada curta do CI (concorrência 4, 3 s por cenário, ~17 s no total). Ela falha em qualquer
erro, em taxa de hit abaixo de 90 % no `chat-hit`, em hit no `chat-miss` ou em cenário sem requisição. No CI
roda no job `server`, depois das migrações, contra o PostgreSQL e o ClickHouse do job, com
`timeout-minutes: 2`. `--provider` e `--model` trocam o provedor dos cenários de chat, para a rodada com
modelo local da V1 no Mac.

## Máquina

Nuvem, 4 CPUs, 15 GB, Python 3.13.18, commit `1256665` (main antes deste PR). PostgreSQL 16 (pgvector) e
ClickHouse 24.8 em containers no mesmo host, as mesmas imagens do CI. Os números servem para comparar
ciclos entre si, não como valores absolutos de uma instalação; os de referência saem do Mac na V1.

## Linha de base: PostgreSQL + ClickHouse (a configuração do compose)

| Cenário | Concorrência | Req/s | p50 (ms) | p95 (ms) | p99 (ms) | Máx (ms) | Erros | Observação |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| chat-miss | 1 | 91.3 | 10.73 | 13.81 | 15.56 | 22.0 | 0 | hit 0% |
| chat-miss | 16 | 113.8 | 118.63 | 309.33 | 414.0 | 654.65 | 0 | hit 0% |
| chat-miss | 64 | 101.3 | 592.87 | 861.62 | 1050.9 | 1575.12 | 0 | hit 0% |
| chat-hit | 1 | 86.6 | 11.33 | 14.15 | 16.47 | 28.32 | 0 | hit 100% |
| chat-hit | 16 | 113.6 | 119.01 | 304.75 | 426.82 | 641.28 | 0 | hit 100% |
| chat-hit | 64 | 106.5 | 566.78 | 834.18 | 962.15 | 1298.94 | 0 | hit 100% |
| stream | 1 | 84.3 | 11.47 | 14.39 | 17.28 | 157.99 | 0 | TTFB p50 7.56 / p99 11.34 ms |
| stream | 16 | 94.0 | 140.83 | 371.17 | 528.49 | 829.28 | 0 | TTFB p50 74.74 / p99 440.13 ms |
| stream | 64 | 96.3 | 623.78 | 908.86 | 1069.87 | 1614.61 | 0 | TTFB p50 419.47 / p99 814.95 ms |
| otlp | 1 | 8.0 | 27.4 | 230.53 | 234.11 | 237.34 | 0 | 80.3 spans/s |
| otlp | 16 | 49.0 | 330.93 | 410.13 | 506.86 | 537.91 | 0 | 489.7 spans/s |
| otlp | 64 | 78.4 | 777.91 | 976.11 | 1065.99 | 1236.99 | 0 | 783.6 spans/s |

JSON: `c1-carga-postgres-clickhouse.json`.

## Referência: SQLite + spans em memória (a configuração de dev e testes)

| Cenário | Concorrência | Req/s | p50 (ms) | p95 (ms) | p99 (ms) | Máx (ms) | Erros | Observação |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| chat-miss | 1 | 101.1 | 9.62 | 12.2 | 14.68 | 21.32 | 0 | hit 0% |
| chat-miss | 16 | 126.6 | 36.38 | 652.76 | 1286.02 | 2885.38 | 0 | hit 0% |
| chat-miss | 64 | 113.6 | 465.89 | 1074.58 | 1867.93 | 4136.44 | 0 | hit 0% |
| chat-hit | 1 | 100.5 | 9.58 | 12.9 | 15.85 | 30.53 | 0 | hit 100% |
| chat-hit | 16 | 121.3 | 40.19 | 651.01 | 1160.33 | 2765.48 | 0 | hit 100% |
| chat-hit | 64 | 112.0 | 473.83 | 1055.82 | 1784.72 | 5103.81 | 0 | hit 100% |
| stream | 1 | 89.2 | 10.59 | 14.62 | 19.06 | 143.49 | 0 | TTFB p50 6.91 / p99 13.22 ms |
| stream | 16 | 108.8 | 43.6 | 656.02 | 1582.52 | 2665.87 | 0 | TTFB p50 20.25 / p99 1246.49 ms |
| stream | 64 | 100.7 | 527.02 | 1164.02 | 2068.77 | 3584.29 | 0 | TTFB p50 353.8 / p99 1499.35 ms |
| otlp | 1 | 162.7 | 5.32 | 7.61 | 11.07 | 294.52 | 0 | 1626.6 spans/s |
| otlp | 16 | 212.6 | 68.7 | 110.91 | 402.75 | 597.39 | 0 | 2125.7 spans/s |
| otlp | 64 | 123.1 | 330.6 | 1358.81 | 1947.39 | 3753.97 | 0 | 1230.8 spans/s |

JSON: `c1-carga-sqlite-memory.json`.

## O que os números mostram

1. **O chat tem teto de ~110 req/s por processo da API, e o limite é a CPU do próprio processo.** Com
   concorrência 16 no `chat-miss`, o processo da API ficou em 100 % de um núcleo (medido com `ps` durante a
   rodada), o gerador de carga em ~18 %, o PostgreSQL em ~2 % e o ClickHouse em ~8 %. Acima disso a vazão
   não sobe e a latência cresce em fila (p50 de 11 ms com 1 cliente, 119 ms com 16, 590 ms com 64). Escalar
   o chat é mais processos da API (o compose roda um), não banco mais rápido.
2. **O cache hit custa o mesmo que o miss aqui.** É o esperado com o provedor mock sem latência: o cache
   poupa o tempo do provedor, não o custo do MATRIX (autenticação, limites e a linha de log continuam). Com
   um provedor real, a diferença é o tempo do provedor; a V1 mede isso com o Ollama.
3. **A ingestão OTLP no ClickHouse tem piso de ~200 ms por requisição.** O armazenamento usa
   `async_insert=1` com `wait_for_async_insert=1`: cada requisição espera o ClickHouse juntar e gravar o lote
   antes de responder 200, o que garante a gravação mas põe a latência no ritmo do flush do servidor. Com 1
   cliente são só 8 req/s (80 spans/s); a vazão cresce com a concorrência (49 req/s com 16, 78 com 64) porque
   os pedidos entram no mesmo flush. No SQLite com spans em memória a mesma rota faz 160 a 210 req/s.
   Exportadores OTLP mandam em lote e em paralelo, então o piso afeta pouco na prática; fica registrado
   para a R1 decidir se vale responder antes do flush (troca de garantia por latência), sem mudança agora.
4. **O stream entrega o primeiro chunk em 7,6 ms com 1 cliente**; sob carga o TTFB sobe junto com a fila do
   processo (item 1).
5. **Nenhum erro em nenhuma rodada**: 0 respostas fora de 200 e todos os streams terminaram em `[DONE]`.

## O que fica para depois

- **V1 (Mac):** rodar com o Ollama (`--provider` e `--model`) e preencher a coluna de referência local.
- **R1 / backlog:** o piso de ~200 ms da ingestão no ClickHouse (item 3) e o teto por processo do chat
  (item 1, que pede mais de um processo da API no compose) entram na triagem.
