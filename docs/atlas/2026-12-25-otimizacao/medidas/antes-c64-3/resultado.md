# Medição `antes-c64-3`

Apple M5 Pro, 15 CPUs, 24 GB, Python 3.14.9, Node v22.24.0. Bancos: compose. Escala 1. 5 rodada(s). Commit `10239ca` com mudanças locais. Carga da máquina no começo: 2,5.

Ruído é a faixa entre a menor e a maior rodada, em relação à mediana.

| Fluxo | Métrica | Mediana | Menor | Maior | Ruído |
|---|---|---:|---:|---:|---:|
| memória | `api.partida.s` (s) | 1,0 | 1,0 | 1,2 | 22,3 % |
| gravação | `gravacao.otlp.spans_por_s` (spans/s) | 7 138 | 6 035 | 8 148 | 29,6 % |
| gravação | `gravacao.metricas.pontos_por_s` (pontos/s) | 3 541 | 2 138 | 3 548 | 39,8 % |
| gravação | `gravacao.dataset.ms_por_item` (ms) | 4,8 | 4,1 | 5,6 | 32,4 % |
| carga | `carga.chat-miss.c1.rps` (req/s) | 195,3 | 186,5 | 221,2 | 17,8 % |
| carga | `carga.chat-miss.c1.p50` (ms) | 4,8 | 4,3 | 5,0 | 13,8 % |
| carga | `carga.chat-miss.c1.p99` (ms) | 10,5 | 9,7 | 12,4 | 25,6 % |
| carga | `carga.chat-miss.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-miss.c16.rps` (req/s) | 461,2 | 458,5 | 464,4 | 1,3 % |
| carga | `carga.chat-miss.c16.p50` (ms) | 31,0 | 30,1 | 31,3 | 3,6 % |
| carga | `carga.chat-miss.c16.p99` (ms) | 90,4 | 87,2 | 95,6 | 9,2 % |
| carga | `carga.chat-miss.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-miss.c64.rps` (req/s) | 442,6 | 185,8 | 450,5 | 59,8 % |
| carga | `carga.chat-miss.c64.p50` (ms) | 140,8 | 138,3 | 180,3 | 29,8 % |
| carga | `carga.chat-miss.c64.p99` (ms) | 245,9 | 234,2 | 1 793 | 633,7 % |
| carga | `carga.chat-miss.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c1.rps` (req/s) | 208,1 | 191,7 | 218,3 | 12,8 % |
| carga | `carga.chat-hit.c1.p50` (ms) | 4,5 | 4,3 | 4,8 | 11,7 % |
| carga | `carga.chat-hit.c1.p99` (ms) | 9,6 | 9,3 | 12,3 | 30,9 % |
| carga | `carga.chat-hit.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c16.rps` (req/s) | 481,0 | 474,2 | 486,2 | 2,5 % |
| carga | `carga.chat-hit.c16.p50` (ms) | 29,8 | 29,4 | 29,9 | 1,6 % |
| carga | `carga.chat-hit.c16.p99` (ms) | 84,0 | 81,3 | 88,0 | 8,0 % |
| carga | `carga.chat-hit.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c64.rps` (req/s) | 461,7 | 460,0 | 465,5 | 1,2 % |
| carga | `carga.chat-hit.c64.p50` (ms) | 135,7 | 134,8 | 136,2 | 1,0 % |
| carga | `carga.chat-hit.c64.p99` (ms) | 221,6 | 218,8 | 231,1 | 5,5 % |
| carga | `carga.chat-hit.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c1.rps` (req/s) | 195,5 | 186,8 | 201,5 | 7,5 % |
| carga | `carga.stream.c1.p50` (ms) | 4,8 | 4,6 | 4,9 | 6,5 % |
| carga | `carga.stream.c1.p99` (ms) | 11,3 | 10,7 | 12,9 | 19,8 % |
| carga | `carga.stream.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c16.rps` (req/s) | 435,7 | 430,5 | 438,0 | 1,7 % |
| carga | `carga.stream.c16.p50` (ms) | 32,8 | 32,5 | 33,2 | 2,3 % |
| carga | `carga.stream.c16.p99` (ms) | 91,5 | 87,1 | 96,0 | 9,7 % |
| carga | `carga.stream.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c64.rps` (req/s) | 422,2 | 172,5 | 423,8 | 59,5 % |
| carga | `carga.stream.c64.p50` (ms) | 147,8 | 147,4 | 201,5 | 36,6 % |
| carga | `carga.stream.c64.p99` (ms) | 254,3 | 245,2 | 1 786 | 605,9 % |
| carga | `carga.stream.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c1.rps` (req/s) | 15,0 | 15,0 | 15,2 | 1,3 % |
| carga | `carga.otlp.c1.p50` (ms) | 65,1 | 64,6 | 66,1 | 2,3 % |
| carga | `carga.otlp.c1.p99` (ms) | 74,5 | 73,7 | 79,5 | 7,8 % |
| carga | `carga.otlp.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c16.rps` (req/s) | 74,8 | 72,3 | 75,0 | 3,6 % |
| carga | `carga.otlp.c16.p50` (ms) | 214,9 | 212,2 | 225,4 | 6,2 % |
| carga | `carga.otlp.c16.p99` (ms) | 264,3 | 261,5 | 271,2 | 3,7 % |
| carga | `carga.otlp.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c64.rps` (req/s) | 168,8 | 167,9 | 173,4 | 3,3 % |
| carga | `carga.otlp.c64.p50` (ms) | 428,3 | 423,9 | 432,8 | 2,1 % |
| carga | `carga.otlp.c64.p99` (ms) | 508,1 | 499,4 | 515,3 | 3,1 % |
| carga | `carga.otlp.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| memória | `memoria.api_mb` (MB) | 268,2 | 267,5 | 270,7 | 1,2 % |
