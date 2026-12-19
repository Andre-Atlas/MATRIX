# V1 do Ciclo 8 no Mac: ingestão OTLP nos dois modos e carga com Ollama em 1 processo

Issues AND-102 (O1) e AND-104 (E1, só o que dá com 1 processo). Método: `scripts/load_gateway_otlp.py`
(ver `docs/atlas/2026-12-19-ciclo7/c1-carga.md`). Máquina: Mac Apple M5 Pro (15 CPUs, 24 GB), Python 3.14.9,
PostgreSQL 16 e ClickHouse 24.8 do compose real, Ollama nativo. API de um processo (uvicorn) e a carga na mesma
máquina. Base: main `e4b9646`. Uma rodada por configuração: os números comparam os modos entre si.

## O1: ingestão OTLP, `MATRIX_OTLP_INGEST_MODE` padrão (sync) contra `queued`

Só o cenário `otlp` (lote de 10 spans, trace novo a cada vez), 15 s por nível depois de 2 s de aquecimento.

**sync (padrão)**

| Cenário | Concorrência | Req/s | p50 (ms) | p95 (ms) | p99 (ms) | Máx (ms) | Erros | Observação |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| otlp | 1 | 8.4 | 20.17 | 228.37 | 230.27 | 230.9 | 0 | 84.1 spans/s |
| otlp | 16 | 73.3 | 220.69 | 262.99 | 269.93 | 281.0 | 0 | 733.3 spans/s |
| otlp | 64 | 165.0 | 436.96 | 496.39 | 515.47 | 718.82 | 0 | 1650.1 spans/s |

**queued**

| Cenário | Concorrência | Req/s | p50 (ms) | p95 (ms) | p99 (ms) | Máx (ms) | Erros | Observação |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| otlp | 1 | 487.7 | 1.71 | 2.31 | 3.62 | 100.27 | 0 | 4877.2 spans/s |
| otlp | 16 | 525.1 | 12.93 | 109.15 | 171.24 | 643.61 | 0 | 5250.6 spans/s |
| otlp | 64 | 198.8 | 188.39 | 1044.83 | 1659.04 | 3280.85 | 1 | 1988.5 spans/s |

JSON: `o1-otlp-mac-sync.json` e `o1-otlp-mac-queued.json`.

- **Com 1 cliente o p50 cai de 20,2 ms para 1,7 ms** e a vazão passa de 8 para 488 req/s (4877 spans/s). A meta
  da issue (p50 abaixo de 20 ms) vale também no Mac. No modo sync o p95 é 228 ms: metade das requisições
  responde rápido e a outra metade espera o flush do `async_insert` (o piso de ~200 ms que a C1 achou).
- **Com 16 clientes** o queued chega a 525 req/s (5251 spans/s, p50 12,9 ms) contra 73 req/s (733 spans/s, p50 221 ms) do sync.
- **Com 64 clientes** o processo da API satura e o ganho some: queued 199 req/s e p99 de 1,7 s, sync 165 req/s
  e p99 de 515 ms. O queued teve **1 erro** (`ReadError` do cliente, conexão cortada sob saturação; não foi
  503, a fila não encheu). O sync não teve erro. Em carga acima da capacidade do processo, o queued tem cauda pior.
- Não conferi no Mac se todos os spans aceitos foram gravados (a saída do script não traz o projeto da rodada);
  a conferência de perda está no relatório da nuvem (`o1-otlp-fila.md`).

## E1 (parcial): carga com Ollama (`qwen2.5:7b`) com 1 processo da API

A E1 (AND-104, vários processos) ainda não está no main, então só o que dá com 1 processo, concorrência 1, 2 e 4,
30 s por cenário depois de 5 s de aquecimento (`--provider ollama --model qwen2.5:7b`).

| Cenário | Concorrência | Req/s | p50 (ms) | p95 (ms) | p99 (ms) | Máx (ms) | Erros | Observação |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| chat-miss | 1 | 0.5 | 2016.45 | 3101.55 | 3101.55 | 3101.55 | 0 | hit 0% |
| chat-miss | 2 | 0.4 | 4078.73 | 4981.48 | 4981.48 | 4981.48 | 0 | hit 0% |
| chat-miss | 4 | 0.4 | 8354.54 | 9514.0 | 9514.0 | 9514.0 | 0 | hit 0% |
| chat-hit | 1 | 155.2 | 6.59 | 8.22 | 9.51 | 14.98 | 0 | hit 100% |
| chat-hit | 2 | 383.8 | 5.13 | 5.94 | 7.29 | 16.75 | 0 | hit 100% |
| chat-hit | 4 | 495.5 | 7.88 | 9.72 | 11.62 | 46.83 | 0 | hit 100% |
| stream | 1 | 0.4 | 2320.2 | 3747.83 | 3747.83 | 3747.83 | 0 | TTFB p50 123.32 / p99 127.35 ms |
| stream | 2 | 0.4 | 4225.34 | 5755.14 | 5755.14 | 5755.14 | 0 | TTFB p50 2266.47 / p99 3539.55 ms |
| stream | 4 | 0.3 | 10847.46 | 11457.96 | 11457.96 | 11457.96 | 0 | TTFB p50 8289.84 / p99 9115.62 ms |

JSON: `e1-carga-mac-ollama-1proc.json`.

- O Ollama atende uma requisição por vez: a vazão fica em 0,3 a 0,5 req/s e o p50 cresce linear com a
  concorrência (2,0 s, 4,1 s, 8,4 s no `chat-miss`). Mais clientes só aumentam a fila.
- No stream o primeiro chunk chega em ~123 ms com 1 cliente; com 4 sobe para 8,3 s (fila no Ollama).
- O cache exato continua respondendo em 5 a 8 ms, de 155 a 496 req/s, com 100% de hit.
- Zero erros. Com 2 e 4 processos da API não há números: dependem da E1 (limitador coordenado e `/metrics`
  agregado). A medição com Ollama não vai ganhar vazão com mais processos de qualquer forma, porque o gargalo
  é o próprio Ollama (a vazão do cache é que sobe).
