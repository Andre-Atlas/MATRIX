# Medição `depois-c64-1`

Apple M5 Pro, 15 CPUs, 24 GB, Python 3.14.9, Node v22.24.0. Bancos: compose. Escala 1. 5 rodada(s). Commit `dd42f8a`. Carga da máquina no começo: 4,7.

Ruído é a faixa entre a menor e a maior rodada, em relação à mediana.

| Fluxo | Métrica | Mediana | Menor | Maior | Ruído |
|---|---|---:|---:|---:|---:|
| memória | `api.partida.s` (s) | 1,1 | 0,998 | 1,2 | 22,0 % |
| gravação | `gravacao.otlp.spans_por_s` (spans/s) | 18 546 | 18 164 | 19 551 | 7,5 % |
| gravação | `gravacao.metricas.pontos_por_s` (pontos/s) | 13 975 | 13 554 | 14 086 | 3,8 % |
| gravação | `gravacao.dataset.ms_por_item` (ms) | 4,3 | 3,8 | 4,8 | 21,7 % |
| carga | `carga.chat-miss.c1.rps` (req/s) | 338,9 | 336,7 | 344,0 | 2,2 % |
| carga | `carga.chat-miss.c1.p50` (ms) | 2,8 | 2,7 | 2,8 | 1,8 % |
| carga | `carga.chat-miss.c1.p99` (ms) | 10,9 | 10,8 | 11,4 | 6,1 % |
| carga | `carga.chat-miss.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-miss.c16.rps` (req/s) | 568,1 | 536,1 | 578,7 | 7,5 % |
| carga | `carga.chat-miss.c16.p50` (ms) | 14,8 | 13,6 | 15,7 | 14,0 % |
| carga | `carga.chat-miss.c16.p99` (ms) | 145,9 | 136,5 | 148,7 | 8,4 % |
| carga | `carga.chat-miss.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-miss.c64.rps` (req/s) | 176,2 | 162,2 | 191,4 | 16,6 % |
| carga | `carga.chat-miss.c64.p50` (ms) | 230,4 | 226,2 | 279,6 | 23,2 % |
| carga | `carga.chat-miss.c64.p99` (ms) | 1 851 | 1 518 | 1 946 | 23,1 % |
| carga | `carga.chat-miss.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c1.rps` (req/s) | 325,2 | 319,5 | 327,8 | 2,6 % |
| carga | `carga.chat-hit.c1.p50` (ms) | 2,8 | 2,8 | 2,9 | 1,8 % |
| carga | `carga.chat-hit.c1.p99` (ms) | 9,7 | 9,4 | 10,2 | 7,7 % |
| carga | `carga.chat-hit.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c16.rps` (req/s) | 563,4 | 538,4 | 578,1 | 7,0 % |
| carga | `carga.chat-hit.c16.p50` (ms) | 14,1 | 13,1 | 15,0 | 13,0 % |
| carga | `carga.chat-hit.c16.p99` (ms) | 147,0 | 137,2 | 153,7 | 11,2 % |
| carga | `carga.chat-hit.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c64.rps` (req/s) | 179,7 | 161,5 | 271,1 | 61,0 % |
| carga | `carga.chat-hit.c64.p50` (ms) | 242,3 | 139,0 | 270,9 | 54,5 % |
| carga | `carga.chat-hit.c64.p99` (ms) | 1 750 | 1 632 | 1 784 | 8,7 % |
| carga | `carga.chat-hit.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c1.rps` (req/s) | 336,0 | 334,7 | 339,3 | 1,4 % |
| carga | `carga.stream.c1.p50` (ms) | 2,8 | 2,8 | 2,8 | 1,8 % |
| carga | `carga.stream.c1.p99` (ms) | 10,8 | 10,2 | 11,5 | 11,5 % |
| carga | `carga.stream.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c16.rps` (req/s) | 552,5 | 546,9 | 562,2 | 2,8 % |
| carga | `carga.stream.c16.p50` (ms) | 17,4 | 17,1 | 17,4 | 1,8 % |
| carga | `carga.stream.c16.p99` (ms) | 144,6 | 143,0 | 160,3 | 12,0 % |
| carga | `carga.stream.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c64.rps` (req/s) | 172,3 | 155,3 | 178,1 | 13,2 % |
| carga | `carga.stream.c64.p50` (ms) | 246,1 | 212,2 | 280,8 | 27,9 % |
| carga | `carga.stream.c64.p99` (ms) | 1 713 | 1 622 | 1 991 | 21,6 % |
| carga | `carga.stream.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c1.rps` (req/s) | 59,8 | 59,5 | 60,5 | 1,7 % |
| carga | `carga.otlp.c1.p50` (ms) | 16,2 | 16,1 | 16,3 | 1,7 % |
| carga | `carga.otlp.c1.p99` (ms) | 19,8 | 19,6 | 20,4 | 3,9 % |
| carga | `carga.otlp.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c16.rps` (req/s) | 233,6 | 231,4 | 234,2 | 1,2 % |
| carga | `carga.otlp.c16.p50` (ms) | 68,0 | 67,5 | 68,6 | 1,7 % |
| carga | `carga.otlp.c16.p99` (ms) | 100,3 | 85,8 | 122,7 | 36,7 % |
| carga | `carga.otlp.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c64.rps` (req/s) | 133,3 | 128,8 | 134,8 | 4,5 % |
| carga | `carga.otlp.c64.p50` (ms) | 339,9 | 302,2 | 352,0 | 14,6 % |
| carga | `carga.otlp.c64.p99` (ms) | 2 064 | 1 827 | 2 395 | 27,5 % |
| carga | `carga.otlp.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| memória | `memoria.api_mb` (MB) | 259,4 | 258,7 | 261,8 | 1,2 % |
