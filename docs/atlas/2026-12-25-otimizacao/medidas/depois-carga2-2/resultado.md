# Medição `depois-carga2-2`

Apple M5 Pro, 15 CPUs, 24 GB, Python 3.14.9, Node v22.24.0. Bancos: compose. Escala 1. 5 rodada(s). Commit `b41c02c`. Carga da máquina no começo: 4,3.

Ruído é a faixa entre a menor e a maior rodada, em relação à mediana.

| Fluxo | Métrica | Mediana | Menor | Maior | Ruído |
|---|---|---:|---:|---:|---:|
| memória | `api.partida.s` (s) | 1,0 | 1,0 | 1,1 | 4,0 % |
| gravação | `gravacao.otlp.spans_por_s` (spans/s) | 19 218 | 17 918 | 19 441 | 7,9 % |
| gravação | `gravacao.metricas.pontos_por_s` (pontos/s) | 14 745 | 13 520 | 14 988 | 10,0 % |
| gravação | `gravacao.dataset.ms_por_item` (ms) | 4,7 | 4,0 | 4,8 | 16,4 % |
| carga | `carga.chat-miss.c1.rps` (req/s) | 342,3 | 340,5 | 346,3 | 1,7 % |
| carga | `carga.chat-miss.c1.p50` (ms) | 2,8 | 2,7 | 2,8 | 0,7 % |
| carga | `carga.chat-miss.c1.p99` (ms) | 10,8 | 10,7 | 11,3 | 5,6 % |
| carga | `carga.chat-miss.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-miss.c16.rps` (req/s) | 866,3 | 863,5 | 872,3 | 1,0 % |
| carga | `carga.chat-miss.c16.p50` (ms) | 16,9 | 16,7 | 16,9 | 1,1 % |
| carga | `carga.chat-miss.c16.p99` (ms) | 39,1 | 38,4 | 39,9 | 3,9 % |
| carga | `carga.chat-miss.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-miss.c64.rps` (req/s) | 752,6 | 750,0 | 758,5 | 1,1 % |
| carga | `carga.chat-miss.c64.p50` (ms) | 82,0 | 80,9 | 82,3 | 1,7 % |
| carga | `carga.chat-miss.c64.p99` (ms) | 142,6 | 137,1 | 143,2 | 4,2 % |
| carga | `carga.chat-miss.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c1.rps` (req/s) | 331,2 | 327,0 | 337,5 | 3,2 % |
| carga | `carga.chat-hit.c1.p50` (ms) | 2,8 | 2,8 | 2,8 | 1,4 % |
| carga | `carga.chat-hit.c1.p99` (ms) | 9,5 | 9,4 | 9,9 | 5,6 % |
| carga | `carga.chat-hit.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c16.rps` (req/s) | 908,9 | 906,9 | 925,6 | 2,1 % |
| carga | `carga.chat-hit.c16.p50` (ms) | 16,2 | 15,9 | 16,3 | 2,1 % |
| carga | `carga.chat-hit.c16.p99` (ms) | 35,5 | 35,2 | 36,8 | 4,4 % |
| carga | `carga.chat-hit.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c64.rps` (req/s) | 779,7 | 775,3 | 781,7 | 0,8 % |
| carga | `carga.chat-hit.c64.p50` (ms) | 80,1 | 79,5 | 80,5 | 1,3 % |
| carga | `carga.chat-hit.c64.p99` (ms) | 124,8 | 121,0 | 136,5 | 12,4 % |
| carga | `carga.chat-hit.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c1.rps` (req/s) | 331,3 | 329,8 | 335,5 | 1,7 % |
| carga | `carga.stream.c1.p50` (ms) | 2,8 | 2,8 | 2,8 | 2,1 % |
| carga | `carga.stream.c1.p99` (ms) | 11,4 | 11,2 | 12,0 | 6,8 % |
| carga | `carga.stream.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c16.rps` (req/s) | 810,3 | 809,1 | 810,7 | 0,2 % |
| carga | `carga.stream.c16.p50` (ms) | 18,1 | 18,0 | 18,1 | 0,6 % |
| carga | `carga.stream.c16.p99` (ms) | 41,8 | 40,5 | 42,0 | 3,5 % |
| carga | `carga.stream.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c64.rps` (req/s) | 702,6 | 697,2 | 708,9 | 1,7 % |
| carga | `carga.stream.c64.p50` (ms) | 87,4 | 86,1 | 88,3 | 2,5 % |
| carga | `carga.stream.c64.p99` (ms) | 149,0 | 137,9 | 155,5 | 11,8 % |
| carga | `carga.stream.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c1.rps` (req/s) | 60,3 | 59,5 | 60,5 | 1,7 % |
| carga | `carga.otlp.c1.p50` (ms) | 16,1 | 16,0 | 16,3 | 1,8 % |
| carga | `carga.otlp.c1.p99` (ms) | 20,2 | 19,6 | 20,4 | 4,2 % |
| carga | `carga.otlp.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c16.rps` (req/s) | 233,7 | 232,5 | 239,7 | 3,1 % |
| carga | `carga.otlp.c16.p50` (ms) | 67,7 | 66,3 | 68,3 | 2,9 % |
| carga | `carga.otlp.c16.p99` (ms) | 94,3 | 90,4 | 135,4 | 47,7 % |
| carga | `carga.otlp.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c64.rps` (req/s) | 451,0 | 447,9 | 458,5 | 2,4 % |
| carga | `carga.otlp.c64.p50` (ms) | 136,0 | 134,9 | 138,5 | 2,6 % |
| carga | `carga.otlp.c64.p99` (ms) | 218,1 | 213,6 | 224,8 | 5,1 % |
| carga | `carga.otlp.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| memória | `memoria.api_mb` (MB) | 268,3 | 267,1 | 269,2 | 0,8 % |
