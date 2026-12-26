# Antes e depois: `antes-c64-1` contra `depois-c64-1`

Resumo: 19 dentro do ruído, 22 melhorou, 12 piorou.

Ganho positivo é sempre melhora. Só conta quando as faixas das rodadas não se tocam e a mediana muda 5 % ou mais.

| Fluxo | Métrica | Antes | Depois | Ganho | Ruído antes / depois | Veredito |
|---|---|---:|---:|---:|---:|---|
| carga | `carga.chat-hit.c16.p99` (ms) | 88,2 | 147,0 | -66,6 % | 6,7 % / 11,2 % | piorou |
| carga | `carga.chat-hit.c64.p50` (ms) | 134,4 | 242,3 | -80,3 % | 1,8 % / 54,5 % | piorou |
| carga | `carga.chat-hit.c64.p99` (ms) | 221,1 | 1 750 | -691,8 % | 2,9 % / 8,7 % | piorou |
| carga | `carga.chat-hit.c64.rps` (req/s) | 465,2 | 179,7 | -61,4 % | 0,9 % / 61,0 % | piorou |
| carga | `carga.chat-miss.c16.p99` (ms) | 90,4 | 145,9 | -61,4 % | 7,1 % / 8,4 % | piorou |
| carga | `carga.chat-miss.c64.p50` (ms) | 138,9 | 230,4 | -65,9 % | 0,9 % / 23,2 % | piorou |
| carga | `carga.chat-miss.c64.p99` (ms) | 234,3 | 1 851 | -690,2 % | 3,2 % / 23,1 % | piorou |
| carga | `carga.chat-miss.c64.rps` (req/s) | 449,4 | 176,2 | -60,8 % | 1,0 % / 16,6 % | piorou |
| carga | `carga.otlp.c64.p99` (ms) | 511,4 | 2 064 | -303,5 % | 5,4 % / 27,5 % | piorou |
| carga | `carga.otlp.c64.rps` (req/s) | 170,0 | 133,3 | -21,6 % | 3,1 % / 4,5 % | piorou |
| carga | `carga.stream.c16.p99` (ms) | 89,1 | 144,6 | -62,2 % | 7,3 % / 12,0 % | piorou |
| carga | `carga.stream.c64.p50` (ms) | 148,5 | 246,1 | -65,7 % | 25,3 % / 27,9 % | piorou |
| carga | `carga.chat-hit.c1.p50` (ms) | 4,3 | 2,8 | +34,3 % | 9,7 % / 1,8 % | melhorou |
| carga | `carga.chat-hit.c1.rps` (req/s) | 217,8 | 325,2 | +49,3 % | 12,6 % / 2,6 % | melhorou |
| carga | `carga.chat-hit.c16.p50` (ms) | 30,1 | 14,1 | +53,1 % | 1,8 % / 13,0 % | melhorou |
| carga | `carga.chat-hit.c16.rps` (req/s) | 475,9 | 563,4 | +18,4 % | 1,8 % / 7,0 % | melhorou |
| carga | `carga.chat-miss.c1.p50` (ms) | 4,9 | 2,8 | +43,2 % | 7,2 % / 1,8 % | melhorou |
| carga | `carga.chat-miss.c1.rps` (req/s) | 190,5 | 338,9 | +77,9 % | 9,9 % / 2,2 % | melhorou |
| carga | `carga.chat-miss.c16.p50` (ms) | 31,0 | 14,8 | +52,2 % | 1,8 % / 14,0 % | melhorou |
| carga | `carga.chat-miss.c16.rps` (req/s) | 460,5 | 568,1 | +23,4 % | 1,3 % / 7,5 % | melhorou |
| carga | `carga.otlp.c1.p50` (ms) | 65,0 | 16,2 | +75,0 % | 1,9 % / 1,7 % | melhorou |
| carga | `carga.otlp.c1.p99` (ms) | 74,5 | 19,8 | +73,5 % | 5,2 % / 3,9 % | melhorou |
| carga | `carga.otlp.c1.rps` (req/s) | 15,2 | 59,8 | +293,4 % | 1,3 % / 1,7 % | melhorou |
| carga | `carga.otlp.c16.p50` (ms) | 217,2 | 68,0 | +68,7 % | 4,4 % / 1,7 % | melhorou |
| carga | `carga.otlp.c16.p99` (ms) | 266,7 | 100,3 | +62,4 % | 1,6 % / 36,7 % | melhorou |
| carga | `carga.otlp.c16.rps` (req/s) | 74,0 | 233,6 | +215,7 % | 3,4 % / 1,2 % | melhorou |
| carga | `carga.otlp.c64.p50` (ms) | 431,6 | 339,9 | +21,2 % | 1,2 % / 14,6 % | melhorou |
| carga | `carga.stream.c1.p50` (ms) | 4,8 | 2,8 | +41,3 % | 5,7 % / 1,8 % | melhorou |
| carga | `carga.stream.c1.rps` (req/s) | 194,0 | 336,0 | +73,2 % | 6,4 % / 1,4 % | melhorou |
| carga | `carga.stream.c16.p50` (ms) | 32,9 | 17,4 | +47,2 % | 1,3 % / 1,8 % | melhorou |
| carga | `carga.stream.c16.rps` (req/s) | 437,2 | 552,5 | +26,4 % | 0,7 % / 2,8 % | melhorou |
| gravação | `gravacao.dataset.ms_por_item` (ms) | 5,5 | 4,3 | +23,0 % | 7,9 % / 21,7 % | melhorou |
| gravação | `gravacao.metricas.pontos_por_s` (pontos/s) | 2 143 | 13 975 | +552,0 % | 64,4 % / 3,8 % | melhorou |
| gravação | `gravacao.otlp.spans_por_s` (spans/s) | 8 031 | 18 546 | +130,9 % | 25,1 % / 7,5 % | melhorou |
| carga | `carga.chat-hit.c1.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-hit.c1.p99` (ms) | 9,4 | 9,7 | -2,1 % | 7,8 % / 7,7 % | dentro do ruído |
| carga | `carga.chat-hit.c16.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-hit.c64.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-miss.c1.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-miss.c1.p99` (ms) | 11,7 | 10,9 | +6,3 % | 21,3 % / 6,1 % | dentro do ruído |
| carga | `carga.chat-miss.c16.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-miss.c64.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.otlp.c1.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.otlp.c16.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.otlp.c64.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.stream.c1.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.stream.c1.p99` (ms) | 12,5 | 10,8 | +13,4 % | 22,8 % / 11,5 % | dentro do ruído |
| carga | `carga.stream.c16.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.stream.c64.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.stream.c64.p99` (ms) | 253,9 | 1 713 | -574,4 % | 562,4 % / 21,6 % | dentro do ruído |
| carga | `carga.stream.c64.rps` (req/s) | 419,3 | 172,3 | -58,9 % | 58,0 % / 13,2 % | dentro do ruído |
| memória | `api.partida.s` (s) | 1,0 | 1,1 | -1,6 % | 5,0 % / 22,0 % | dentro do ruído |
| memória | `memoria.api_mb` (MB) | 267,8 | 259,4 | +3,1 % | 0,9 % / 1,2 % | dentro do ruído |
