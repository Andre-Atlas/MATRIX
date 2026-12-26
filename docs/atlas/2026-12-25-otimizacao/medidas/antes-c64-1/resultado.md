# Medição `antes-c64-1`

Apple M5 Pro, 15 CPUs, 24 GB, Python 3.14.9, Node v22.24.0. Bancos: compose. Escala 1. 5 rodada(s). Commit `10239ca` com mudanças locais. Carga da máquina no começo: 3,0.

Ruído é a faixa entre a menor e a maior rodada, em relação à mediana.

| Fluxo | Métrica | Mediana | Menor | Maior | Ruído |
|---|---|---:|---:|---:|---:|
| memória | `api.partida.s` (s) | 1,0 | 1,0 | 1,1 | 5,0 % |
| gravação | `gravacao.otlp.spans_por_s` (spans/s) | 8 031 | 6 100 | 8 116 | 25,1 % |
| gravação | `gravacao.metricas.pontos_por_s` (pontos/s) | 2 143 | 2 136 | 3 516 | 64,4 % |
| gravação | `gravacao.dataset.ms_por_item` (ms) | 5,5 | 5,2 | 5,7 | 7,9 % |
| carga | `carga.chat-miss.c1.rps` (req/s) | 190,5 | 189,0 | 207,8 | 9,9 % |
| carga | `carga.chat-miss.c1.p50` (ms) | 4,9 | 4,6 | 4,9 | 7,2 % |
| carga | `carga.chat-miss.c1.p99` (ms) | 11,7 | 9,7 | 12,2 | 21,3 % |
| carga | `carga.chat-miss.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-miss.c16.rps` (req/s) | 460,5 | 458,0 | 463,8 | 1,3 % |
| carga | `carga.chat-miss.c16.p50` (ms) | 31,0 | 30,8 | 31,3 | 1,8 % |
| carga | `carga.chat-miss.c16.p99` (ms) | 90,4 | 87,2 | 93,7 | 7,1 % |
| carga | `carga.chat-miss.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-miss.c64.rps` (req/s) | 449,4 | 446,3 | 450,7 | 1,0 % |
| carga | `carga.chat-miss.c64.p50` (ms) | 138,9 | 138,6 | 139,8 | 0,9 % |
| carga | `carga.chat-miss.c64.p99` (ms) | 234,3 | 230,6 | 238,1 | 3,2 % |
| carga | `carga.chat-miss.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c1.rps` (req/s) | 217,8 | 195,7 | 223,2 | 12,6 % |
| carga | `carga.chat-hit.c1.p50` (ms) | 4,3 | 4,3 | 4,7 | 9,7 % |
| carga | `carga.chat-hit.c1.p99` (ms) | 9,4 | 9,1 | 9,8 | 7,8 % |
| carga | `carga.chat-hit.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c16.rps` (req/s) | 475,9 | 472,2 | 480,9 | 1,8 % |
| carga | `carga.chat-hit.c16.p50` (ms) | 30,1 | 29,7 | 30,3 | 1,8 % |
| carga | `carga.chat-hit.c16.p99` (ms) | 88,2 | 85,2 | 91,2 | 6,7 % |
| carga | `carga.chat-hit.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c64.rps` (req/s) | 465,2 | 461,7 | 465,9 | 0,9 % |
| carga | `carga.chat-hit.c64.p50` (ms) | 134,4 | 133,9 | 136,3 | 1,8 % |
| carga | `carga.chat-hit.c64.p99` (ms) | 221,1 | 216,9 | 223,3 | 2,9 % |
| carga | `carga.chat-hit.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c1.rps` (req/s) | 194,0 | 189,2 | 201,7 | 6,4 % |
| carga | `carga.stream.c1.p50` (ms) | 4,8 | 4,7 | 4,9 | 5,7 % |
| carga | `carga.stream.c1.p99` (ms) | 12,5 | 10,6 | 13,5 | 22,8 % |
| carga | `carga.stream.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c16.rps` (req/s) | 437,2 | 437,0 | 439,9 | 0,7 % |
| carga | `carga.stream.c16.p50` (ms) | 32,9 | 32,6 | 33,1 | 1,3 % |
| carga | `carga.stream.c16.p99` (ms) | 89,1 | 89,0 | 95,5 | 7,3 % |
| carga | `carga.stream.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c64.rps` (req/s) | 419,3 | 178,0 | 421,4 | 58,0 % |
| carga | `carga.stream.c64.p50` (ms) | 148,5 | 147,4 | 185,0 | 25,3 % |
| carga | `carga.stream.c64.p99` (ms) | 253,9 | 249,2 | 1 677 | 562,4 % |
| carga | `carga.stream.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c1.rps` (req/s) | 15,2 | 15,0 | 15,2 | 1,3 % |
| carga | `carga.otlp.c1.p50` (ms) | 65,0 | 64,8 | 66,0 | 1,9 % |
| carga | `carga.otlp.c1.p99` (ms) | 74,5 | 73,4 | 77,2 | 5,2 % |
| carga | `carga.otlp.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c16.rps` (req/s) | 74,0 | 72,7 | 75,2 | 3,4 % |
| carga | `carga.otlp.c16.p50` (ms) | 217,2 | 212,4 | 221,9 | 4,4 % |
| carga | `carga.otlp.c16.p99` (ms) | 266,7 | 262,9 | 267,1 | 1,6 % |
| carga | `carga.otlp.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c64.rps` (req/s) | 170,0 | 166,8 | 172,0 | 3,1 % |
| carga | `carga.otlp.c64.p50` (ms) | 431,6 | 428,7 | 434,1 | 1,2 % |
| carga | `carga.otlp.c64.p99` (ms) | 511,4 | 507,0 | 534,5 | 5,4 % |
| carga | `carga.otlp.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| memória | `memoria.api_mb` (MB) | 267,8 | 265,9 | 268,2 | 0,9 % |
