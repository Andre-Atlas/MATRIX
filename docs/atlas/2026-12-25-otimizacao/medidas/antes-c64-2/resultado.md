# Medição `antes-c64-2`

Apple M5 Pro, 15 CPUs, 24 GB, Python 3.14.9, Node v22.24.0. Bancos: compose. Escala 1. 5 rodada(s). Commit `10239ca` com mudanças locais. Carga da máquina no começo: 1,9.

Ruído é a faixa entre a menor e a maior rodada, em relação à mediana.

| Fluxo | Métrica | Mediana | Menor | Maior | Ruído |
|---|---|---:|---:|---:|---:|
| memória | `api.partida.s` (s) | 1,2 | 1,0 | 1,2 | 16,5 % |
| gravação | `gravacao.otlp.spans_por_s` (spans/s) | 7 969 | 5 983 | 8 093 | 26,5 % |
| gravação | `gravacao.metricas.pontos_por_s` (pontos/s) | 3 535 | 3 523 | 3 539 | 0,5 % |
| gravação | `gravacao.dataset.ms_por_item` (ms) | 5,2 | 3,5 | 5,6 | 40,3 % |
| carga | `carga.chat-miss.c1.rps` (req/s) | 200,7 | 192,0 | 222,3 | 15,1 % |
| carga | `carga.chat-miss.c1.p50` (ms) | 4,7 | 4,3 | 4,8 | 11,8 % |
| carga | `carga.chat-miss.c1.p99` (ms) | 10,1 | 10,0 | 12,8 | 27,9 % |
| carga | `carga.chat-miss.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-miss.c16.rps` (req/s) | 463,5 | 462,3 | 466,9 | 1,0 % |
| carga | `carga.chat-miss.c16.p50` (ms) | 30,5 | 30,3 | 30,9 | 1,8 % |
| carga | `carga.chat-miss.c16.p99` (ms) | 90,7 | 89,6 | 94,6 | 5,5 % |
| carga | `carga.chat-miss.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-miss.c64.rps` (req/s) | 397,7 | 209,7 | 451,7 | 60,8 % |
| carga | `carga.chat-miss.c64.p50` (ms) | 139,7 | 138,6 | 165,8 | 19,5 % |
| carga | `carga.chat-miss.c64.p99` (ms) | 499,3 | 230,1 | 1 675 | 289,3 % |
| carga | `carga.chat-miss.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c1.rps` (req/s) | 218,3 | 204,3 | 225,2 | 9,6 % |
| carga | `carga.chat-hit.c1.p50` (ms) | 4,3 | 4,2 | 4,5 | 6,5 % |
| carga | `carga.chat-hit.c1.p99` (ms) | 9,6 | 9,2 | 11,0 | 18,5 % |
| carga | `carga.chat-hit.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c16.rps` (req/s) | 478,0 | 470,9 | 484,0 | 2,7 % |
| carga | `carga.chat-hit.c16.p50` (ms) | 30,0 | 29,5 | 30,6 | 3,6 % |
| carga | `carga.chat-hit.c16.p99` (ms) | 84,5 | 83,0 | 88,7 | 6,8 % |
| carga | `carga.chat-hit.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c64.rps` (req/s) | 463,9 | 463,7 | 468,4 | 1,0 % |
| carga | `carga.chat-hit.c64.p50` (ms) | 134,8 | 133,3 | 135,5 | 1,7 % |
| carga | `carga.chat-hit.c64.p99` (ms) | 221,5 | 217,3 | 228,4 | 5,0 % |
| carga | `carga.chat-hit.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c1.rps` (req/s) | 200,3 | 196,5 | 209,8 | 6,6 % |
| carga | `carga.stream.c1.p50` (ms) | 4,7 | 4,6 | 4,7 | 3,2 % |
| carga | `carga.stream.c1.p99` (ms) | 11,3 | 10,4 | 13,3 | 26,0 % |
| carga | `carga.stream.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c16.rps` (req/s) | 436,2 | 434,2 | 436,8 | 0,6 % |
| carga | `carga.stream.c16.p50` (ms) | 32,8 | 32,4 | 32,9 | 1,7 % |
| carga | `carga.stream.c16.p99` (ms) | 95,1 | 89,5 | 95,8 | 6,6 % |
| carga | `carga.stream.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c64.rps` (req/s) | 422,0 | 173,7 | 423,8 | 59,3 % |
| carga | `carga.stream.c64.p50` (ms) | 147,6 | 147,3 | 206,1 | 39,9 % |
| carga | `carga.stream.c64.p99` (ms) | 245,6 | 245,0 | 1 797 | 631,6 % |
| carga | `carga.stream.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c1.rps` (req/s) | 15,0 | 14,8 | 15,2 | 2,7 % |
| carga | `carga.otlp.c1.p50` (ms) | 65,5 | 64,5 | 65,8 | 2,0 % |
| carga | `carga.otlp.c1.p99` (ms) | 75,1 | 74,8 | 78,3 | 4,7 % |
| carga | `carga.otlp.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c16.rps` (req/s) | 74,9 | 73,0 | 75,2 | 2,9 % |
| carga | `carga.otlp.c16.p50` (ms) | 214,8 | 209,1 | 225,2 | 7,5 % |
| carga | `carga.otlp.c16.p99` (ms) | 260,3 | 257,6 | 270,1 | 4,8 % |
| carga | `carga.otlp.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c64.rps` (req/s) | 170,2 | 166,8 | 173,4 | 3,9 % |
| carga | `carga.otlp.c64.p50` (ms) | 430,9 | 427,8 | 433,6 | 1,3 % |
| carga | `carga.otlp.c64.p99` (ms) | 509,3 | 502,7 | 525,5 | 4,5 % |
| carga | `carga.otlp.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| memória | `memoria.api_mb` (MB) | 267,5 | 265,0 | 270,7 | 2,1 % |
