# Antes e depois: `antes-c64-3` contra `depois-c64-3`

Resumo: 21 dentro do ruído, 21 melhorou, 11 piorou.

Ganho positivo é sempre melhora. Só conta quando as faixas das rodadas não se tocam e a mediana muda 5 % ou mais.

| Fluxo | Métrica | Antes | Depois | Ganho | Ruído antes / depois | Veredito |
|---|---|---:|---:|---:|---:|---|
| carga | `carga.chat-hit.c16.p99` (ms) | 84,0 | 147,2 | -75,4 % | 8,0 % / 13,1 % | piorou |
| carga | `carga.chat-hit.c64.p50` (ms) | 135,7 | 262,3 | -93,2 % | 1,0 % / 18,4 % | piorou |
| carga | `carga.chat-hit.c64.p99` (ms) | 221,6 | 1 727 | -679,2 % | 5,5 % / 9,6 % | piorou |
| carga | `carga.chat-hit.c64.rps` (req/s) | 461,7 | 162,9 | -64,7 % | 1,2 % / 13,0 % | piorou |
| carga | `carga.chat-miss.c16.p99` (ms) | 90,4 | 149,7 | -65,5 % | 9,2 % / 5,9 % | piorou |
| carga | `carga.chat-miss.c64.p50` (ms) | 140,8 | 259,2 | -84,1 % | 29,8 % / 15,2 % | piorou |
| carga | `carga.chat-miss.c64.rps` (req/s) | 442,6 | 167,9 | -62,1 % | 59,8 % / 9,8 % | piorou |
| carga | `carga.otlp.c64.p99` (ms) | 508,1 | 2 113 | -315,9 % | 3,1 % / 16,7 % | piorou |
| carga | `carga.otlp.c64.rps` (req/s) | 168,8 | 137,5 | -18,5 % | 3,3 % / 6,1 % | piorou |
| carga | `carga.stream.c16.p99` (ms) | 91,5 | 144,5 | -57,9 % | 9,7 % / 13,7 % | piorou |
| carga | `carga.stream.c64.p50` (ms) | 147,8 | 231,9 | -56,9 % | 36,6 % / 41,1 % | piorou |
| carga | `carga.chat-hit.c1.p50` (ms) | 4,5 | 2,8 | +36,8 % | 11,7 % / 6,4 % | melhorou |
| carga | `carga.chat-hit.c1.rps` (req/s) | 208,1 | 329,7 | +58,4 % | 12,8 % / 8,7 % | melhorou |
| carga | `carga.chat-hit.c16.p50` (ms) | 29,8 | 13,9 | +53,4 % | 1,6 % / 15,8 % | melhorou |
| carga | `carga.chat-hit.c16.rps` (req/s) | 481,0 | 557,1 | +15,8 % | 2,5 % / 6,7 % | melhorou |
| carga | `carga.chat-miss.c1.p50` (ms) | 4,8 | 2,8 | +42,5 % | 13,8 % / 4,3 % | melhorou |
| carga | `carga.chat-miss.c1.rps` (req/s) | 195,3 | 340,7 | +74,4 % | 17,8 % / 4,9 % | melhorou |
| carga | `carga.chat-miss.c16.p50` (ms) | 31,0 | 14,8 | +52,1 % | 3,6 % / 11,1 % | melhorou |
| carga | `carga.chat-miss.c16.rps` (req/s) | 461,2 | 565,6 | +22,6 % | 1,3 % / 5,7 % | melhorou |
| carga | `carga.otlp.c1.p50` (ms) | 65,1 | 16,1 | +75,2 % | 2,3 % / 1,4 % | melhorou |
| carga | `carga.otlp.c1.p99` (ms) | 74,5 | 20,8 | +72,1 % | 7,8 % / 7,3 % | melhorou |
| carga | `carga.otlp.c1.rps` (req/s) | 15,0 | 59,8 | +298,7 % | 1,3 % / 1,7 % | melhorou |
| carga | `carga.otlp.c16.p50` (ms) | 214,9 | 68,0 | +68,3 % | 6,2 % / 1,0 % | melhorou |
| carga | `carga.otlp.c16.p99` (ms) | 264,3 | 88,6 | +66,5 % | 3,7 % / 37,5 % | melhorou |
| carga | `carga.otlp.c16.rps` (req/s) | 74,8 | 233,9 | +212,7 % | 3,6 % / 0,9 % | melhorou |
| carga | `carga.otlp.c64.p50` (ms) | 428,3 | 298,3 | +30,4 % | 2,1 % / 18,2 % | melhorou |
| carga | `carga.stream.c1.p50` (ms) | 4,8 | 2,8 | +40,8 % | 6,5 % / 4,3 % | melhorou |
| carga | `carga.stream.c1.rps` (req/s) | 195,5 | 335,8 | +71,8 % | 7,5 % / 5,3 % | melhorou |
| carga | `carga.stream.c16.p50` (ms) | 32,8 | 17,3 | +47,1 % | 2,3 % / 4,7 % | melhorou |
| carga | `carga.stream.c16.rps` (req/s) | 435,7 | 568,5 | +30,5 % | 1,7 % / 7,8 % | melhorou |
| gravação | `gravacao.metricas.pontos_por_s` (pontos/s) | 3 541 | 13 957 | +294,2 % | 39,8 % / 3,9 % | melhorou |
| gravação | `gravacao.otlp.spans_por_s` (spans/s) | 7 138 | 18 410 | +157,9 % | 29,6 % / 5,2 % | melhorou |
| carga | `carga.chat-hit.c1.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-hit.c1.p99` (ms) | 9,6 | 9,7 | -1,0 % | 30,9 % / 11,9 % | dentro do ruído |
| carga | `carga.chat-hit.c16.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-hit.c64.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-miss.c1.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-miss.c1.p99` (ms) | 10,5 | 10,9 | -3,2 % | 25,6 % / 15,1 % | dentro do ruído |
| carga | `carga.chat-miss.c16.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-miss.c64.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-miss.c64.p99` (ms) | 245,9 | 1 640 | -566,7 % | 633,7 % / 8,2 % | dentro do ruído |
| carga | `carga.otlp.c1.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.otlp.c16.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.otlp.c64.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.stream.c1.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.stream.c1.p99` (ms) | 11,3 | 11,3 | +0,5 % | 19,8 % / 5,8 % | dentro do ruído |
| carga | `carga.stream.c16.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.stream.c64.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.stream.c64.p99` (ms) | 254,3 | 1 707 | -571,4 % | 605,9 % / 12,4 % | dentro do ruído |
| carga | `carga.stream.c64.rps` (req/s) | 422,2 | 176,3 | -58,2 % | 59,5 % / 30,5 % | dentro do ruído |
| gravação | `gravacao.dataset.ms_por_item` (ms) | 4,8 | 4,5 | +4,9 % | 32,4 % / 8,8 % | dentro do ruído |
| memória | `api.partida.s` (s) | 1,0 | 1,2 | -11,5 % | 22,3 % / 14,9 % | dentro do ruído |
| memória | `memoria.api_mb` (MB) | 268,2 | 260,1 | +3,0 % | 1,2 % / 1,2 % | dentro do ruído |
