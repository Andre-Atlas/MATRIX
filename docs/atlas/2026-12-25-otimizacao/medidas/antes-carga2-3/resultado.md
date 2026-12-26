# Medição `antes-carga2-3`

Apple M5 Pro, 15 CPUs, 24 GB, Python 3.14.9, Node v22.24.0. Bancos: compose. Escala 1. 5 rodada(s). Commit `10239ca`. Carga da máquina no começo: 4,5.

Ruído é a faixa entre a menor e a maior rodada, em relação à mediana.

| Fluxo | Métrica | Mediana | Menor | Maior | Ruído |
|---|---|---:|---:|---:|---:|
| memória | `api.partida.s` (s) | 1,2 | 1,0 | 1,3 | 19,9 % |
| gravação | `gravacao.otlp.spans_por_s` (spans/s) | 6 406 | 6 240 | 8 089 | 28,9 % |
| gravação | `gravacao.metricas.pontos_por_s` (pontos/s) | 2 148 | 2 135 | 3 571 | 66,8 % |
| gravação | `gravacao.dataset.ms_por_item` (ms) | 4,5 | 4,0 | 5,5 | 33,4 % |
| carga | `carga.chat-miss.c1.rps` (req/s) | 203,2 | 198,8 | 211,7 | 6,3 % |
| carga | `carga.chat-miss.c1.p50` (ms) | 4,7 | 4,4 | 4,8 | 6,9 % |
| carga | `carga.chat-miss.c1.p99` (ms) | 10,4 | 9,7 | 10,6 | 7,8 % |
| carga | `carga.chat-miss.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-miss.c16.rps` (req/s) | 462,2 | 450,7 | 463,7 | 2,8 % |
| carga | `carga.chat-miss.c16.p50` (ms) | 31,2 | 30,9 | 31,9 | 3,0 % |
| carga | `carga.chat-miss.c16.p99` (ms) | 87,9 | 84,0 | 89,8 | 6,5 % |
| carga | `carga.chat-miss.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-miss.c64.rps` (req/s) | 449,8 | 438,2 | 452,4 | 3,2 % |
| carga | `carga.chat-miss.c64.p50` (ms) | 138,9 | 138,5 | 142,5 | 2,9 % |
| carga | `carga.chat-miss.c64.p99` (ms) | 232,4 | 227,2 | 239,6 | 5,3 % |
| carga | `carga.chat-miss.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c1.rps` (req/s) | 214,2 | 192,0 | 221,3 | 13,7 % |
| carga | `carga.chat-hit.c1.p50` (ms) | 4,3 | 4,3 | 4,9 | 13,4 % |
| carga | `carga.chat-hit.c1.p99` (ms) | 9,8 | 9,3 | 11,4 | 21,0 % |
| carga | `carga.chat-hit.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c16.rps` (req/s) | 473,3 | 470,0 | 477,5 | 1,6 % |
| carga | `carga.chat-hit.c16.p50` (ms) | 30,0 | 29,6 | 30,4 | 2,7 % |
| carga | `carga.chat-hit.c16.p99` (ms) | 87,0 | 84,2 | 92,3 | 9,3 % |
| carga | `carga.chat-hit.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c64.rps` (req/s) | 460,0 | 457,6 | 464,7 | 1,5 % |
| carga | `carga.chat-hit.c64.p50` (ms) | 135,8 | 134,8 | 136,1 | 1,0 % |
| carga | `carga.chat-hit.c64.p99` (ms) | 229,0 | 218,9 | 229,8 | 4,8 % |
| carga | `carga.chat-hit.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c1.rps` (req/s) | 194,3 | 186,8 | 205,5 | 9,6 % |
| carga | `carga.stream.c1.p50` (ms) | 4,8 | 4,6 | 5,0 | 8,0 % |
| carga | `carga.stream.c1.p99` (ms) | 12,2 | 10,9 | 13,0 | 17,8 % |
| carga | `carga.stream.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c16.rps` (req/s) | 435,5 | 433,4 | 436,8 | 0,8 % |
| carga | `carga.stream.c16.p50` (ms) | 32,8 | 32,5 | 33,5 | 3,0 % |
| carga | `carga.stream.c16.p99` (ms) | 92,2 | 87,3 | 95,0 | 8,3 % |
| carga | `carga.stream.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c64.rps` (req/s) | 424,0 | 420,5 | 427,0 | 1,5 % |
| carga | `carga.stream.c64.p50` (ms) | 147,6 | 146,6 | 148,1 | 1,0 % |
| carga | `carga.stream.c64.p99` (ms) | 245,2 | 241,5 | 247,3 | 2,3 % |
| carga | `carga.stream.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c1.rps` (req/s) | 15,0 | 15,0 | 15,2 | 1,3 % |
| carga | `carga.otlp.c1.p50` (ms) | 65,3 | 65,2 | 66,0 | 1,3 % |
| carga | `carga.otlp.c1.p99` (ms) | 75,3 | 73,5 | 77,8 | 5,7 % |
| carga | `carga.otlp.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c16.rps` (req/s) | 75,0 | 73,4 | 75,3 | 2,5 % |
| carga | `carga.otlp.c16.p50` (ms) | 217,5 | 213,6 | 224,1 | 4,8 % |
| carga | `carga.otlp.c16.p99` (ms) | 268,8 | 261,3 | 292,8 | 11,7 % |
| carga | `carga.otlp.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c64.rps` (req/s) | 168,4 | 166,7 | 173,4 | 4,0 % |
| carga | `carga.otlp.c64.p50` (ms) | 435,2 | 432,3 | 436,2 | 0,9 % |
| carga | `carga.otlp.c64.p99` (ms) | 497,9 | 496,9 | 501,3 | 0,9 % |
| carga | `carga.otlp.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| memória | `memoria.api_mb` (MB) | 266,9 | 266,3 | 268,1 | 0,7 % |
