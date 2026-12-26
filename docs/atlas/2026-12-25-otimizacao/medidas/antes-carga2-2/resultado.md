# Medição `antes-carga2-2`

Apple M5 Pro, 15 CPUs, 24 GB, Python 3.14.9, Node v22.24.0. Bancos: compose. Escala 1. 5 rodada(s). Commit `10239ca`. Carga da máquina no começo: 2,9.

Ruído é a faixa entre a menor e a maior rodada, em relação à mediana.

| Fluxo | Métrica | Mediana | Menor | Maior | Ruído |
|---|---|---:|---:|---:|---:|
| memória | `api.partida.s` (s) | 1,1 | 1,1 | 1,1 | 4,5 % |
| gravação | `gravacao.otlp.spans_por_s` (spans/s) | 8 090 | 6 519 | 8 123 | 19,8 % |
| gravação | `gravacao.metricas.pontos_por_s` (pontos/s) | 3 547 | 2 140 | 3 568 | 40,3 % |
| gravação | `gravacao.dataset.ms_por_item` (ms) | 5,2 | 4,7 | 5,6 | 16,7 % |
| carga | `carga.chat-miss.c1.rps` (req/s) | 205,3 | 195,5 | 214,0 | 9,0 % |
| carga | `carga.chat-miss.c1.p50` (ms) | 4,6 | 4,4 | 4,8 | 7,9 % |
| carga | `carga.chat-miss.c1.p99` (ms) | 10,1 | 9,8 | 11,0 | 11,8 % |
| carga | `carga.chat-miss.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-miss.c16.rps` (req/s) | 465,0 | 456,2 | 465,5 | 2,0 % |
| carga | `carga.chat-miss.c16.p50` (ms) | 31,1 | 30,8 | 31,6 | 2,3 % |
| carga | `carga.chat-miss.c16.p99` (ms) | 85,5 | 83,9 | 88,5 | 5,4 % |
| carga | `carga.chat-miss.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-miss.c64.rps` (req/s) | 449,2 | 445,7 | 452,7 | 1,6 % |
| carga | `carga.chat-miss.c64.p50` (ms) | 138,7 | 138,1 | 139,7 | 1,1 % |
| carga | `carga.chat-miss.c64.p99` (ms) | 233,6 | 226,3 | 237,6 | 4,9 % |
| carga | `carga.chat-miss.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c1.rps` (req/s) | 216,0 | 204,7 | 218,8 | 6,5 % |
| carga | `carga.chat-hit.c1.p50` (ms) | 4,4 | 4,3 | 4,5 | 3,7 % |
| carga | `carga.chat-hit.c1.p99` (ms) | 9,6 | 9,4 | 9,9 | 5,4 % |
| carga | `carga.chat-hit.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c16.rps` (req/s) | 470,9 | 469,5 | 476,4 | 1,5 % |
| carga | `carga.chat-hit.c16.p50` (ms) | 30,1 | 29,9 | 30,4 | 1,4 % |
| carga | `carga.chat-hit.c16.p99` (ms) | 88,5 | 84,8 | 92,0 | 8,1 % |
| carga | `carga.chat-hit.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c64.rps` (req/s) | 459,8 | 459,0 | 461,3 | 0,5 % |
| carga | `carga.chat-hit.c64.p50` (ms) | 135,1 | 134,8 | 136,2 | 1,1 % |
| carga | `carga.chat-hit.c64.p99` (ms) | 226,4 | 219,9 | 229,8 | 4,4 % |
| carga | `carga.chat-hit.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c1.rps` (req/s) | 198,8 | 189,8 | 204,7 | 7,5 % |
| carga | `carga.stream.c1.p50` (ms) | 4,7 | 4,6 | 4,8 | 4,9 % |
| carga | `carga.stream.c1.p99` (ms) | 12,7 | 10,5 | 13,4 | 23,0 % |
| carga | `carga.stream.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c16.rps` (req/s) | 434,2 | 434,0 | 440,0 | 1,4 % |
| carga | `carga.stream.c16.p50` (ms) | 32,8 | 32,7 | 33,2 | 1,6 % |
| carga | `carga.stream.c16.p99` (ms) | 92,6 | 88,7 | 96,1 | 8,0 % |
| carga | `carga.stream.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c64.rps` (req/s) | 422,3 | 421,0 | 423,7 | 0,6 % |
| carga | `carga.stream.c64.p50` (ms) | 147,8 | 147,7 | 149,3 | 1,1 % |
| carga | `carga.stream.c64.p99` (ms) | 249,7 | 241,9 | 251,2 | 3,7 % |
| carga | `carga.stream.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c1.rps` (req/s) | 15,0 | 15,0 | 15,2 | 1,3 % |
| carga | `carga.otlp.c1.p50` (ms) | 65,6 | 65,0 | 66,1 | 1,6 % |
| carga | `carga.otlp.c1.p99` (ms) | 73,7 | 72,9 | 75,7 | 3,9 % |
| carga | `carga.otlp.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c16.rps` (req/s) | 74,4 | 73,4 | 75,2 | 2,4 % |
| carga | `carga.otlp.c16.p50` (ms) | 217,9 | 213,6 | 221,8 | 3,8 % |
| carga | `carga.otlp.c16.p99` (ms) | 269,3 | 262,8 | 271,8 | 3,3 % |
| carga | `carga.otlp.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c64.rps` (req/s) | 171,7 | 167,7 | 173,4 | 3,3 % |
| carga | `carga.otlp.c64.p50` (ms) | 433,7 | 428,3 | 437,1 | 2,0 % |
| carga | `carga.otlp.c64.p99` (ms) | 495,9 | 490,8 | 502,3 | 2,3 % |
| carga | `carga.otlp.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| memória | `memoria.api_mb` (MB) | 268,1 | 263,8 | 270,0 | 2,3 % |
