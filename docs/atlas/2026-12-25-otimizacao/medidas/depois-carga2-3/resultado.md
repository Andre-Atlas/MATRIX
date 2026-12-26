# Medição `depois-carga2-3`

Apple M5 Pro, 15 CPUs, 24 GB, Python 3.14.9, Node v22.24.0. Bancos: compose. Escala 1. 5 rodada(s). Commit `b41c02c`. Carga da máquina no começo: 4,0.

Ruído é a faixa entre a menor e a maior rodada, em relação à mediana.

| Fluxo | Métrica | Mediana | Menor | Maior | Ruído |
|---|---|---:|---:|---:|---:|
| memória | `api.partida.s` (s) | 1,2 | 1,1 | 1,2 | 10,4 % |
| gravação | `gravacao.otlp.spans_por_s` (spans/s) | 18 229 | 17 671 | 18 929 | 6,9 % |
| gravação | `gravacao.metricas.pontos_por_s` (pontos/s) | 14 029 | 13 529 | 14 796 | 9,0 % |
| gravação | `gravacao.dataset.ms_por_item` (ms) | 4,8 | 4,7 | 5,0 | 7,8 % |
| carga | `carga.chat-miss.c1.rps` (req/s) | 337,2 | 334,3 | 345,0 | 3,2 % |
| carga | `carga.chat-miss.c1.p50` (ms) | 2,8 | 2,7 | 2,8 | 2,2 % |
| carga | `carga.chat-miss.c1.p99` (ms) | 10,9 | 10,4 | 11,1 | 6,3 % |
| carga | `carga.chat-miss.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-miss.c16.rps` (req/s) | 866,9 | 854,7 | 872,5 | 2,1 % |
| carga | `carga.chat-miss.c16.p50` (ms) | 16,8 | 16,8 | 17,1 | 2,3 % |
| carga | `carga.chat-miss.c16.p99` (ms) | 39,3 | 39,0 | 40,4 | 3,7 % |
| carga | `carga.chat-miss.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-miss.c64.rps` (req/s) | 755,9 | 746,3 | 763,9 | 2,3 % |
| carga | `carga.chat-miss.c64.p50` (ms) | 81,3 | 81,0 | 82,7 | 2,2 % |
| carga | `carga.chat-miss.c64.p99` (ms) | 141,0 | 129,6 | 146,0 | 11,7 % |
| carga | `carga.chat-miss.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c1.rps` (req/s) | 329,2 | 320,8 | 341,2 | 6,2 % |
| carga | `carga.chat-hit.c1.p50` (ms) | 2,8 | 2,7 | 2,9 | 4,3 % |
| carga | `carga.chat-hit.c1.p99` (ms) | 9,4 | 9,0 | 9,7 | 7,8 % |
| carga | `carga.chat-hit.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c16.rps` (req/s) | 910,1 | 906,5 | 920,4 | 1,5 % |
| carga | `carga.chat-hit.c16.p50` (ms) | 16,1 | 16,1 | 16,2 | 0,8 % |
| carga | `carga.chat-hit.c16.p99` (ms) | 36,3 | 35,2 | 38,6 | 9,2 % |
| carga | `carga.chat-hit.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c64.rps` (req/s) | 782,2 | 780,3 | 792,0 | 1,5 % |
| carga | `carga.chat-hit.c64.p50` (ms) | 79,5 | 79,2 | 80,3 | 1,4 % |
| carga | `carga.chat-hit.c64.p99` (ms) | 121,6 | 120,5 | 134,0 | 11,1 % |
| carga | `carga.chat-hit.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c1.rps` (req/s) | 332,3 | 328,7 | 336,7 | 2,4 % |
| carga | `carga.stream.c1.p50` (ms) | 2,8 | 2,8 | 2,8 | 1,4 % |
| carga | `carga.stream.c1.p99` (ms) | 11,3 | 10,9 | 11,7 | 6,4 % |
| carga | `carga.stream.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c16.rps` (req/s) | 806,4 | 802,0 | 808,5 | 0,8 % |
| carga | `carga.stream.c16.p50` (ms) | 18,2 | 18,1 | 18,3 | 1,0 % |
| carga | `carga.stream.c16.p99` (ms) | 41,9 | 41,0 | 43,8 | 6,4 % |
| carga | `carga.stream.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c64.rps` (req/s) | 699,1 | 691,9 | 702,3 | 1,5 % |
| carga | `carga.stream.c64.p50` (ms) | 87,7 | 87,3 | 88,9 | 1,8 % |
| carga | `carga.stream.c64.p99` (ms) | 150,7 | 146,0 | 157,7 | 7,8 % |
| carga | `carga.stream.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c1.rps` (req/s) | 60,7 | 60,0 | 61,0 | 1,6 % |
| carga | `carga.otlp.c1.p50` (ms) | 16,0 | 15,8 | 16,1 | 2,0 % |
| carga | `carga.otlp.c1.p99` (ms) | 19,8 | 19,7 | 20,9 | 6,1 % |
| carga | `carga.otlp.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c16.rps` (req/s) | 236,7 | 231,7 | 240,2 | 3,6 % |
| carga | `carga.otlp.c16.p50` (ms) | 66,4 | 65,5 | 68,6 | 4,8 % |
| carga | `carga.otlp.c16.p99` (ms) | 110,3 | 86,3 | 126,3 | 36,2 % |
| carga | `carga.otlp.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c64.rps` (req/s) | 447,9 | 433,4 | 453,3 | 4,4 % |
| carga | `carga.otlp.c64.p50` (ms) | 137,5 | 135,3 | 139,9 | 3,4 % |
| carga | `carga.otlp.c64.p99` (ms) | 233,9 | 216,6 | 250,8 | 14,6 % |
| carga | `carga.otlp.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| memória | `memoria.api_mb` (MB) | 268,7 | 267,0 | 269,0 | 0,7 % |
