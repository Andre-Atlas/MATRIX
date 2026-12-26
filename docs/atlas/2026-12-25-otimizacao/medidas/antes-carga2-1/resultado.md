# Medição `antes-carga2-1`

Apple M5 Pro, 15 CPUs, 24 GB, Python 3.14.9, Node v22.24.0. Bancos: compose. Escala 1. 5 rodada(s). Commit `10239ca`. Carga da máquina no começo: 1,1.

Ruído é a faixa entre a menor e a maior rodada, em relação à mediana.

| Fluxo | Métrica | Mediana | Menor | Maior | Ruído |
|---|---|---:|---:|---:|---:|
| memória | `api.partida.s` (s) | 1,2 | 1,1 | 1,3 | 18,4 % |
| gravação | `gravacao.otlp.spans_por_s` (spans/s) | 7 660 | 6 358 | 8 098 | 22,7 % |
| gravação | `gravacao.metricas.pontos_por_s` (pontos/s) | 3 546 | 3 526 | 3 572 | 1,3 % |
| gravação | `gravacao.dataset.ms_por_item` (ms) | 5,2 | 3,7 | 5,6 | 36,8 % |
| carga | `carga.chat-miss.c1.rps` (req/s) | 207,7 | 201,0 | 211,0 | 4,8 % |
| carga | `carga.chat-miss.c1.p50` (ms) | 4,5 | 4,4 | 4,7 | 5,5 % |
| carga | `carga.chat-miss.c1.p99` (ms) | 10,3 | 9,9 | 10,6 | 6,8 % |
| carga | `carga.chat-miss.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-miss.c16.rps` (req/s) | 463,7 | 462,1 | 466,3 | 0,9 % |
| carga | `carga.chat-miss.c16.p50` (ms) | 30,9 | 30,5 | 31,2 | 2,1 % |
| carga | `carga.chat-miss.c16.p99` (ms) | 87,0 | 86,1 | 91,3 | 5,9 % |
| carga | `carga.chat-miss.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-miss.c64.rps` (req/s) | 452,3 | 450,3 | 455,9 | 1,2 % |
| carga | `carga.chat-miss.c64.p50` (ms) | 138,2 | 137,9 | 139,1 | 0,9 % |
| carga | `carga.chat-miss.c64.p99` (ms) | 227,9 | 224,1 | 231,8 | 3,4 % |
| carga | `carga.chat-miss.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c1.rps` (req/s) | 216,2 | 202,7 | 222,5 | 9,2 % |
| carga | `carga.chat-hit.c1.p50` (ms) | 4,3 | 4,2 | 4,6 | 9,2 % |
| carga | `carga.chat-hit.c1.p99` (ms) | 9,6 | 9,0 | 9,7 | 6,8 % |
| carga | `carga.chat-hit.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c16.rps` (req/s) | 472,7 | 471,0 | 474,5 | 0,7 % |
| carga | `carga.chat-hit.c16.p50` (ms) | 30,1 | 29,9 | 30,5 | 2,1 % |
| carga | `carga.chat-hit.c16.p99` (ms) | 89,5 | 85,4 | 90,3 | 5,5 % |
| carga | `carga.chat-hit.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c64.rps` (req/s) | 462,2 | 456,0 | 466,7 | 2,3 % |
| carga | `carga.chat-hit.c64.p50` (ms) | 134,6 | 133,8 | 136,6 | 2,1 % |
| carga | `carga.chat-hit.c64.p99` (ms) | 221,2 | 216,7 | 230,9 | 6,4 % |
| carga | `carga.chat-hit.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c1.rps` (req/s) | 205,3 | 194,3 | 207,3 | 6,3 % |
| carga | `carga.stream.c1.p50` (ms) | 4,6 | 4,5 | 4,8 | 7,0 % |
| carga | `carga.stream.c1.p99` (ms) | 11,2 | 10,6 | 12,5 | 17,2 % |
| carga | `carga.stream.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c16.rps` (req/s) | 434,5 | 430,3 | 441,7 | 2,6 % |
| carga | `carga.stream.c16.p50` (ms) | 32,9 | 32,5 | 33,8 | 4,0 % |
| carga | `carga.stream.c16.p99` (ms) | 92,2 | 85,6 | 101,8 | 17,6 % |
| carga | `carga.stream.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c64.rps` (req/s) | 422,8 | 420,0 | 426,2 | 1,5 % |
| carga | `carga.stream.c64.p50` (ms) | 148,4 | 147,0 | 149,2 | 1,5 % |
| carga | `carga.stream.c64.p99` (ms) | 244,2 | 239,3 | 249,2 | 4,0 % |
| carga | `carga.stream.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c1.rps` (req/s) | 15,0 | 14,8 | 15,2 | 2,7 % |
| carga | `carga.otlp.c1.p50` (ms) | 65,5 | 64,8 | 66,2 | 2,1 % |
| carga | `carga.otlp.c1.p99` (ms) | 76,0 | 73,5 | 77,3 | 5,0 % |
| carga | `carga.otlp.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c16.rps` (req/s) | 73,3 | 72,7 | 75,0 | 3,1 % |
| carga | `carga.otlp.c16.p50` (ms) | 220,9 | 216,2 | 228,3 | 5,5 % |
| carga | `carga.otlp.c16.p99` (ms) | 267,0 | 260,4 | 300,3 | 15,0 % |
| carga | `carga.otlp.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c64.rps` (req/s) | 170,0 | 166,7 | 173,4 | 3,9 % |
| carga | `carga.otlp.c64.p50` (ms) | 434,6 | 433,4 | 436,6 | 0,7 % |
| carga | `carga.otlp.c64.p99` (ms) | 501,7 | 498,6 | 503,0 | 0,9 % |
| carga | `carga.otlp.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| memória | `memoria.api_mb` (MB) | 268,0 | 264,2 | 270,0 | 2,2 % |
