# Medição `depois-c64-2`

Apple M5 Pro, 15 CPUs, 24 GB, Python 3.14.9, Node v22.24.0. Bancos: compose. Escala 1. 5 rodada(s). Commit `dd42f8a`. Carga da máquina no começo: 4,8.

Ruído é a faixa entre a menor e a maior rodada, em relação à mediana.

| Fluxo | Métrica | Mediana | Menor | Maior | Ruído |
|---|---|---:|---:|---:|---:|
| memória | `api.partida.s` (s) | 1,2 | 1,1 | 1,2 | 8,2 % |
| gravação | `gravacao.otlp.spans_por_s` (spans/s) | 18 123 | 17 520 | 19 098 | 8,7 % |
| gravação | `gravacao.metricas.pontos_por_s` (pontos/s) | 14 050 | 13 539 | 15 082 | 11,0 % |
| gravação | `gravacao.dataset.ms_por_item` (ms) | 4,4 | 2,8 | 4,7 | 44,3 % |
| carga | `carga.chat-miss.c1.rps` (req/s) | 347,8 | 336,5 | 351,0 | 4,2 % |
| carga | `carga.chat-miss.c1.p50` (ms) | 2,7 | 2,7 | 2,8 | 3,3 % |
| carga | `carga.chat-miss.c1.p99` (ms) | 10,8 | 10,5 | 11,0 | 4,7 % |
| carga | `carga.chat-miss.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-miss.c16.rps` (req/s) | 555,4 | 535,3 | 559,6 | 4,4 % |
| carga | `carga.chat-miss.c16.p50` (ms) | 14,2 | 13,6 | 14,5 | 5,8 % |
| carga | `carga.chat-miss.c16.p99` (ms) | 146,4 | 141,7 | 155,8 | 9,7 % |
| carga | `carga.chat-miss.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-miss.c64.rps` (req/s) | 171,6 | 160,5 | 212,6 | 30,4 % |
| carga | `carga.chat-miss.c64.p50` (ms) | 236,3 | 173,2 | 286,1 | 47,8 % |
| carga | `carga.chat-miss.c64.p99` (ms) | 1 711 | 1 542 | 1 785 | 14,2 % |
| carga | `carga.chat-miss.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c1.rps` (req/s) | 325,9 | 313,7 | 331,3 | 5,4 % |
| carga | `carga.chat-hit.c1.p50` (ms) | 2,8 | 2,8 | 2,9 | 3,9 % |
| carga | `carga.chat-hit.c1.p99` (ms) | 9,9 | 9,7 | 10,5 | 7,9 % |
| carga | `carga.chat-hit.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c16.rps` (req/s) | 579,6 | 571,6 | 587,4 | 2,7 % |
| carga | `carga.chat-hit.c16.p50` (ms) | 14,9 | 14,3 | 15,4 | 7,4 % |
| carga | `carga.chat-hit.c16.p99` (ms) | 142,0 | 134,6 | 151,4 | 11,8 % |
| carga | `carga.chat-hit.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c64.rps` (req/s) | 176,5 | 155,2 | 267,2 | 63,5 % |
| carga | `carga.chat-hit.c64.p50` (ms) | 253,6 | 146,4 | 292,4 | 57,5 % |
| carga | `carga.chat-hit.c64.p99` (ms) | 1 638 | 1 528 | 1 743 | 13,1 % |
| carga | `carga.chat-hit.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c1.rps` (req/s) | 339,2 | 333,0 | 341,7 | 2,6 % |
| carga | `carga.stream.c1.p50` (ms) | 2,8 | 2,8 | 2,8 | 2,9 % |
| carga | `carga.stream.c1.p99` (ms) | 11,6 | 11,4 | 11,8 | 3,6 % |
| carga | `carga.stream.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c16.rps` (req/s) | 549,2 | 531,5 | 579,0 | 8,6 % |
| carga | `carga.stream.c16.p50` (ms) | 16,6 | 16,4 | 17,3 | 5,0 % |
| carga | `carga.stream.c16.p99` (ms) | 145,3 | 142,5 | 149,8 | 5,0 % |
| carga | `carga.stream.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c64.rps` (req/s) | 165,2 | 163,7 | 248,2 | 51,2 % |
| carga | `carga.stream.c64.p50` (ms) | 266,1 | 156,2 | 267,3 | 41,7 % |
| carga | `carga.stream.c64.p99` (ms) | 1 641 | 1 582 | 1 868 | 17,5 % |
| carga | `carga.stream.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c1.rps` (req/s) | 59,9 | 59,5 | 60,3 | 1,3 % |
| carga | `carga.otlp.c1.p50` (ms) | 16,1 | 16,1 | 16,3 | 1,4 % |
| carga | `carga.otlp.c1.p99` (ms) | 20,0 | 19,1 | 20,2 | 5,3 % |
| carga | `carga.otlp.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c16.rps` (req/s) | 232,7 | 232,4 | 234,9 | 1,1 % |
| carga | `carga.otlp.c16.p50` (ms) | 68,1 | 67,4 | 68,8 | 2,1 % |
| carga | `carga.otlp.c16.p99` (ms) | 124,8 | 113,9 | 129,4 | 12,4 % |
| carga | `carga.otlp.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c64.rps` (req/s) | 134,6 | 131,4 | 137,5 | 4,5 % |
| carga | `carga.otlp.c64.p50` (ms) | 327,5 | 318,9 | 343,4 | 7,5 % |
| carga | `carga.otlp.c64.p99` (ms) | 1 997 | 1 822 | 2 129 | 15,4 % |
| carga | `carga.otlp.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| memória | `memoria.api_mb` (MB) | 259,6 | 258,7 | 260,7 | 0,8 % |
