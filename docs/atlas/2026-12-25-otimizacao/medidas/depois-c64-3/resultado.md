# Medição `depois-c64-3`

Apple M5 Pro, 15 CPUs, 24 GB, Python 3.14.9, Node v22.24.0. Bancos: compose. Escala 1. 5 rodada(s). Commit `dd42f8a`. Carga da máquina no começo: 5,8.

Ruído é a faixa entre a menor e a maior rodada, em relação à mediana.

| Fluxo | Métrica | Mediana | Menor | Maior | Ruído |
|---|---|---:|---:|---:|---:|
| memória | `api.partida.s` (s) | 1,2 | 1,1 | 1,2 | 14,9 % |
| gravação | `gravacao.otlp.spans_por_s` (spans/s) | 18 410 | 17 748 | 18 714 | 5,2 % |
| gravação | `gravacao.metricas.pontos_por_s` (pontos/s) | 13 957 | 13 538 | 14 084 | 3,9 % |
| gravação | `gravacao.dataset.ms_por_item` (ms) | 4,5 | 4,4 | 4,8 | 8,8 % |
| carga | `carga.chat-miss.c1.rps` (req/s) | 340,7 | 330,7 | 347,5 | 4,9 % |
| carga | `carga.chat-miss.c1.p50` (ms) | 2,8 | 2,7 | 2,8 | 4,3 % |
| carga | `carga.chat-miss.c1.p99` (ms) | 10,9 | 9,5 | 11,1 | 15,1 % |
| carga | `carga.chat-miss.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-miss.c16.rps` (req/s) | 565,6 | 544,8 | 577,3 | 5,7 % |
| carga | `carga.chat-miss.c16.p50` (ms) | 14,8 | 14,2 | 15,8 | 11,1 % |
| carga | `carga.chat-miss.c16.p99` (ms) | 149,7 | 141,8 | 150,7 | 5,9 % |
| carga | `carga.chat-miss.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-miss.c64.rps` (req/s) | 167,9 | 162,4 | 178,9 | 9,8 % |
| carga | `carga.chat-miss.c64.p50` (ms) | 259,2 | 228,9 | 268,4 | 15,2 % |
| carga | `carga.chat-miss.c64.p99` (ms) | 1 640 | 1 584 | 1 718 | 8,2 % |
| carga | `carga.chat-miss.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c1.rps` (req/s) | 329,7 | 310,5 | 339,3 | 8,7 % |
| carga | `carga.chat-hit.c1.p50` (ms) | 2,8 | 2,8 | 3,0 | 6,4 % |
| carga | `carga.chat-hit.c1.p99` (ms) | 9,7 | 9,3 | 10,4 | 11,9 % |
| carga | `carga.chat-hit.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c16.rps` (req/s) | 557,1 | 545,2 | 582,4 | 6,7 % |
| carga | `carga.chat-hit.c16.p50` (ms) | 13,9 | 13,2 | 15,4 | 15,8 % |
| carga | `carga.chat-hit.c16.p99` (ms) | 147,2 | 136,9 | 156,2 | 13,1 % |
| carga | `carga.chat-hit.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c64.rps` (req/s) | 162,9 | 161,6 | 182,7 | 13,0 % |
| carga | `carga.chat-hit.c64.p50` (ms) | 262,3 | 234,5 | 282,8 | 18,4 % |
| carga | `carga.chat-hit.c64.p99` (ms) | 1 727 | 1 649 | 1 814 | 9,6 % |
| carga | `carga.chat-hit.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c1.rps` (req/s) | 335,8 | 327,0 | 344,7 | 5,3 % |
| carga | `carga.stream.c1.p50` (ms) | 2,8 | 2,7 | 2,9 | 4,3 % |
| carga | `carga.stream.c1.p99` (ms) | 11,3 | 10,9 | 11,6 | 5,8 % |
| carga | `carga.stream.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c16.rps` (req/s) | 568,5 | 548,0 | 592,2 | 7,8 % |
| carga | `carga.stream.c16.p50` (ms) | 17,3 | 16,8 | 17,6 | 4,7 % |
| carga | `carga.stream.c16.p99` (ms) | 144,5 | 134,6 | 154,4 | 13,7 % |
| carga | `carga.stream.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c64.rps` (req/s) | 176,3 | 156,3 | 210,1 | 30,5 % |
| carga | `carga.stream.c64.p50` (ms) | 231,9 | 202,2 | 297,6 | 41,1 % |
| carga | `carga.stream.c64.p99` (ms) | 1 707 | 1 638 | 1 851 | 12,4 % |
| carga | `carga.stream.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c1.rps` (req/s) | 59,8 | 59,3 | 60,3 | 1,7 % |
| carga | `carga.otlp.c1.p50` (ms) | 16,1 | 16,1 | 16,3 | 1,4 % |
| carga | `carga.otlp.c1.p99` (ms) | 20,8 | 20,2 | 21,7 | 7,3 % |
| carga | `carga.otlp.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c16.rps` (req/s) | 233,9 | 232,4 | 234,5 | 0,9 % |
| carga | `carga.otlp.c16.p50` (ms) | 68,0 | 67,6 | 68,3 | 1,0 % |
| carga | `carga.otlp.c16.p99` (ms) | 88,6 | 84,1 | 117,3 | 37,5 % |
| carga | `carga.otlp.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c64.rps` (req/s) | 137,5 | 133,0 | 141,4 | 6,1 % |
| carga | `carga.otlp.c64.p50` (ms) | 298,3 | 288,3 | 342,6 | 18,2 % |
| carga | `carga.otlp.c64.p99` (ms) | 2 113 | 2 025 | 2 378 | 16,7 % |
| carga | `carga.otlp.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| memória | `memoria.api_mb` (MB) | 260,1 | 259,0 | 262,0 | 1,2 % |
