# C1 · Linha de base do Mac (V1 do Ciclo 7)

Issue AND-96, rodada do Mac que a nuvem deixou para depois. Método e cenários: [`c1-carga.md`](c1-carga.md).

## Máquina

Mac com Apple M5 Pro (15 CPUs, 24 GB), Python 3.14.9, PostgreSQL 16 e ClickHouse 24.8 do compose real
(`deploy/compose.yaml`, banco `matrix_demo` e `matrix_load`, descartáveis), Ollama nativo em `127.0.0.1:11434`.
Um processo uvicorn, cliente na mesma máquina, API e carga dividem a CPU. Commit do main: `e9f4670`, com a
correção do script abaixo.

## Achado: `--provider` não chegava ao chat

O corpo dos cenários `chat-miss` e `chat-hit` tinha `"gpt-4o-mini"` e `"mock"` fixos; só o `stream` lia
`--provider/--model`. A primeira rodada com `--provider ollama` mostrou 175 req/s e p50 de 6 ms no chat, ou
seja, mediu o mock. Os números abaixo são da versão corrigida (o chat usa `CHAT_PROVIDER` e `CHAT_MODEL`).

## Mock (custo do próprio MATRIX), `--concurrency 1,16,64 --duration 15`

| Cenário | Concorrência | Req/s | p50 (ms) | p95 (ms) | p99 (ms) | Máx (ms) | Erros | Observação |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| chat-miss | 1 | 175.0 | 5.83 | 7.71 | 8.8 | 10.9 | 0 | hit 0% |
| chat-miss | 16 | 500.4 | 27.36 | 68.75 | 94.41 | 180.61 | 0 | hit 0% |
| chat-miss | 64 | 279.9 | 137.91 | 757.52 | 1391.29 | 2700.4 | 0 | hit 0% |
| chat-hit | 1 | 155.1 | 6.49 | 7.92 | 9.31 | 10.99 | 0 | hit 100% |
| chat-hit | 16 | 517.6 | 26.44 | 66.82 | 92.77 | 204.59 | 0 | hit 100% |
| chat-hit | 64 | 194.4 | 164.72 | 1056.0 | 1640.14 | 2808.7 | 0 | hit 100% |
| stream | 1 | 156.7 | 6.59 | 8.48 | 9.47 | 12.34 | 0 | TTFB p50 4.37 / p99 6.32 ms |
| stream | 16 | 480.3 | 28.57 | 70.36 | 99.88 | 239.09 | 0 | TTFB p50 15.34 / p99 78.9 ms |
| stream | 64 | 211.8 | 162.19 | 969.89 | 1607.55 | 2534.43 | 0 | TTFB p50 118.48 / p99 1597.96 ms |
| otlp | 1 | 13.6 | 71.75 | 80.23 | 81.87 | 82.8 | 0 | 136.2 spans/s |
| otlp | 16 | 70.7 | 232.42 | 269.08 | 278.37 | 295.16 | 0 | 707.5 spans/s |
| otlp | 64 | 165.6 | 435.27 | 494.79 | 513.09 | 721.49 | 0 | 1656.5 spans/s |


JSON: `c1-carga-mac-mock.json`. Comparado à nuvem (4 CPUs): em concorrência 16 o Mac faz cerca de 4 a 5x a vazão do chat e do stream (500 contra 114 e 94 req/s) e 1,4x a do OTLP (71 contra 49); em 64 a vazão cai (280 req/s no chat-miss contra o pico de 500 em 16) e o p99 passa de 1,3 s, sinal de saturação do processo único. O OTLP escala até 64 (1656 spans/s).

## Ollama de verdade, `qwen2.5:7b` (`--provider ollama --model qwen2.5:7b`), 30 s por cenário, 5 s de aquecimento

| Cenário | Concorrência | Req/s | p50 (ms) | p95 (ms) | p99 (ms) | Máx (ms) | Erros | Observação |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| chat-miss | 1 | 0.5 | 2075.94 | 2377.17 | 2377.17 | 2377.17 | 0 | hit 0% |
| chat-miss | 4 | 0.4 | 8138.09 | 9177.45 | 9177.45 | 9177.45 | 0 | hit 0% |
| chat-hit | 1 | 151.0 | 6.71 | 8.4 | 9.43 | 12.5 | 0 | hit 100% |
| chat-hit | 4 | 500.5 | 7.76 | 9.6 | 13.0 | 49.88 | 0 | hit 100% |
| stream | 1 | 0.4 | 2243.92 | 3247.63 | 3247.63 | 3247.63 | 0 | TTFB p50 113.44 / p99 115.06 ms |
| stream | 4 | 0.3 | 9259.59 | 10581.13 | 10581.13 | 10581.13 | 0 | TTFB p50 6893.65 / p99 8068.31 ms |


JSON: `c1-carga-mac-ollama-7b.json`. O OTLP não depende do modelo e fica no bloco do mock.

Leitura:

- O Ollama atende uma requisição por vez: com 4 clientes o p50 vira ~4 vezes o de 1 cliente (2,1 s para 8,1 s)
  e a vazão não sobe (0,4 a 0,5 req/s). Concorrência acima de 1 só aumenta a fila.
- O custo do MATRIX some perto do modelo: o gateway soma ~6 ms por requisição, contra ~2 s de geração.
- O hit no cache exato (`chat-hit`) responde em ~7 ms mesmo com o provedor lento: 151 a 500 req/s, 100% de hit.
- No stream o primeiro chunk chega em ~113 ms com 1 cliente; com 4 clientes o TTFB sobe para 6,9 s (fila no Ollama).
- Sem erros em nenhum cenário.
