# Medição `depois-carga2-1`

Apple M5 Pro, 15 CPUs, 24 GB, Python 3.14.9, Node v22.24.0. Bancos: compose. Escala 1. 5 rodada(s). Commit `b41c02c`. Carga da máquina no começo: 4,3.

Ruído é a faixa entre a menor e a maior rodada, em relação à mediana.

| Fluxo | Métrica | Mediana | Menor | Maior | Ruído |
|---|---|---:|---:|---:|---:|
| memória | `api.partida.s` (s) | 1,2 | 1,2 | 1,3 | 12,9 % |
| gravação | `gravacao.otlp.spans_por_s` (spans/s) | 17 823 | 17 285 | 18 730 | 8,1 % |
| gravação | `gravacao.metricas.pontos_por_s` (pontos/s) | 14 659 | 13 930 | 15 583 | 11,3 % |
| gravação | `gravacao.dataset.ms_por_item` (ms) | 4,7 | 3,5 | 4,8 | 27,9 % |
| carga | `carga.chat-miss.c1.rps` (req/s) | 339,7 | 336,8 | 346,9 | 3,0 % |
| carga | `carga.chat-miss.c1.p50` (ms) | 2,7 | 2,7 | 2,8 | 2,2 % |
| carga | `carga.chat-miss.c1.p99` (ms) | 11,1 | 10,7 | 11,3 | 4,8 % |
| carga | `carga.chat-miss.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-miss.c16.rps` (req/s) | 866,8 | 846,7 | 873,4 | 3,1 % |
| carga | `carga.chat-miss.c16.p50` (ms) | 16,9 | 16,8 | 17,3 | 3,3 % |
| carga | `carga.chat-miss.c16.p99` (ms) | 39,4 | 38,2 | 40,6 | 6,1 % |
| carga | `carga.chat-miss.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-miss.c64.rps` (req/s) | 750,3 | 731,4 | 752,3 | 2,8 % |
| carga | `carga.chat-miss.c64.p50` (ms) | 82,4 | 81,5 | 83,7 | 2,7 % |
| carga | `carga.chat-miss.c64.p99` (ms) | 144,1 | 128,6 | 151,5 | 15,9 % |
| carga | `carga.chat-miss.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c1.rps` (req/s) | 332,3 | 326,0 | 345,2 | 5,8 % |
| carga | `carga.chat-hit.c1.p50` (ms) | 2,8 | 2,7 | 2,8 | 4,0 % |
| carga | `carga.chat-hit.c1.p99` (ms) | 9,3 | 9,0 | 9,7 | 7,3 % |
| carga | `carga.chat-hit.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c16.rps` (req/s) | 912,3 | 891,9 | 916,2 | 2,7 % |
| carga | `carga.chat-hit.c16.p50` (ms) | 16,1 | 16,1 | 16,6 | 3,0 % |
| carga | `carga.chat-hit.c16.p99` (ms) | 35,2 | 34,9 | 36,4 | 4,3 % |
| carga | `carga.chat-hit.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c64.rps` (req/s) | 779,5 | 763,4 | 788,0 | 3,2 % |
| carga | `carga.chat-hit.c64.p50` (ms) | 79,8 | 79,5 | 81,2 | 2,0 % |
| carga | `carga.chat-hit.c64.p99` (ms) | 126,5 | 119,4 | 137,4 | 14,3 % |
| carga | `carga.chat-hit.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c1.rps` (req/s) | 331,5 | 324,5 | 334,8 | 3,1 % |
| carga | `carga.stream.c1.p50` (ms) | 2,8 | 2,8 | 2,9 | 3,6 % |
| carga | `carga.stream.c1.p99` (ms) | 11,2 | 11,1 | 11,9 | 6,7 % |
| carga | `carga.stream.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c16.rps` (req/s) | 803,5 | 787,6 | 809,3 | 2,7 % |
| carga | `carga.stream.c16.p50` (ms) | 18,2 | 18,1 | 18,6 | 2,9 % |
| carga | `carga.stream.c16.p99` (ms) | 41,5 | 41,1 | 44,2 | 7,7 % |
| carga | `carga.stream.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c64.rps` (req/s) | 700,5 | 685,7 | 703,2 | 2,5 % |
| carga | `carga.stream.c64.p50` (ms) | 88,3 | 87,5 | 90,1 | 2,9 % |
| carga | `carga.stream.c64.p99` (ms) | 140,9 | 136,8 | 153,0 | 11,5 % |
| carga | `carga.stream.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c1.rps` (req/s) | 60,2 | 60,0 | 60,7 | 1,2 % |
| carga | `carga.otlp.c1.p50` (ms) | 16,1 | 15,9 | 16,2 | 2,1 % |
| carga | `carga.otlp.c1.p99` (ms) | 20,6 | 20,0 | 21,2 | 6,0 % |
| carga | `carga.otlp.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c16.rps` (req/s) | 236,8 | 230,2 | 237,7 | 3,2 % |
| carga | `carga.otlp.c16.p50` (ms) | 66,4 | 66,1 | 68,9 | 4,3 % |
| carga | `carga.otlp.c16.p99` (ms) | 118,8 | 85,5 | 132,0 | 39,1 % |
| carga | `carga.otlp.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c64.rps` (req/s) | 442,9 | 438,5 | 454,0 | 3,5 % |
| carga | `carga.otlp.c64.p50` (ms) | 139,1 | 136,8 | 139,8 | 2,1 % |
| carga | `carga.otlp.c64.p99` (ms) | 228,4 | 219,7 | 235,7 | 7,0 % |
| carga | `carga.otlp.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| memória | `memoria.api_mb` (MB) | 268,2 | 267,4 | 268,8 | 0,5 % |
