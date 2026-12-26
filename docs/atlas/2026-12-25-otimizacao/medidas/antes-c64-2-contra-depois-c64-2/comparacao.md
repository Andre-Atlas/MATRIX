# Antes e depois: `antes-c64-2` contra `depois-c64-2`

Resumo: 23 dentro do ruído, 21 melhorou, 9 piorou.

Ganho positivo é sempre melhora. Só conta quando as faixas das rodadas não se tocam e a mediana muda 5 % ou mais.

| Fluxo | Métrica | Antes | Depois | Ganho | Ruído antes / depois | Veredito |
|---|---|---:|---:|---:|---:|---|
| carga | `carga.chat-hit.c16.p99` (ms) | 84,5 | 142,0 | -68,0 % | 6,8 % / 11,8 % | piorou |
| carga | `carga.chat-hit.c64.p50` (ms) | 134,8 | 253,6 | -88,1 % | 1,7 % / 57,5 % | piorou |
| carga | `carga.chat-hit.c64.p99` (ms) | 221,5 | 1 638 | -639,6 % | 5,0 % / 13,1 % | piorou |
| carga | `carga.chat-hit.c64.rps` (req/s) | 463,9 | 176,5 | -62,0 % | 1,0 % / 63,5 % | piorou |
| carga | `carga.chat-miss.c16.p99` (ms) | 90,7 | 146,4 | -61,4 % | 5,5 % / 9,7 % | piorou |
| carga | `carga.chat-miss.c64.p50` (ms) | 139,7 | 236,3 | -69,1 % | 19,5 % / 47,8 % | piorou |
| carga | `carga.otlp.c64.p99` (ms) | 509,3 | 1 997 | -292,2 % | 4,5 % / 15,4 % | piorou |
| carga | `carga.otlp.c64.rps` (req/s) | 170,2 | 134,6 | -20,9 % | 3,9 % / 4,5 % | piorou |
| carga | `carga.stream.c16.p99` (ms) | 95,1 | 145,3 | -52,7 % | 6,6 % / 5,0 % | piorou |
| carga | `carga.chat-hit.c1.p50` (ms) | 4,3 | 2,8 | +34,6 % | 6,5 % / 3,9 % | melhorou |
| carga | `carga.chat-hit.c1.rps` (req/s) | 218,3 | 325,9 | +49,3 % | 9,6 % / 5,4 % | melhorou |
| carga | `carga.chat-hit.c16.p50` (ms) | 30,0 | 14,9 | +50,4 % | 3,6 % / 7,4 % | melhorou |
| carga | `carga.chat-hit.c16.rps` (req/s) | 478,0 | 579,6 | +21,3 % | 2,7 % / 2,7 % | melhorou |
| carga | `carga.chat-miss.c1.p50` (ms) | 4,7 | 2,7 | +41,8 % | 11,8 % / 3,3 % | melhorou |
| carga | `carga.chat-miss.c1.rps` (req/s) | 200,7 | 347,8 | +73,3 % | 15,1 % / 4,2 % | melhorou |
| carga | `carga.chat-miss.c16.p50` (ms) | 30,5 | 14,2 | +53,5 % | 1,8 % / 5,8 % | melhorou |
| carga | `carga.chat-miss.c16.rps` (req/s) | 463,5 | 555,4 | +19,8 % | 1,0 % / 4,4 % | melhorou |
| carga | `carga.otlp.c1.p50` (ms) | 65,5 | 16,1 | +75,4 % | 2,0 % / 1,4 % | melhorou |
| carga | `carga.otlp.c1.p99` (ms) | 75,1 | 20,0 | +73,4 % | 4,7 % / 5,3 % | melhorou |
| carga | `carga.otlp.c1.rps` (req/s) | 15,0 | 59,9 | +299,3 % | 2,7 % / 1,3 % | melhorou |
| carga | `carga.otlp.c16.p50` (ms) | 214,8 | 68,1 | +68,3 % | 7,5 % / 2,1 % | melhorou |
| carga | `carga.otlp.c16.p99` (ms) | 260,3 | 124,8 | +52,0 % | 4,8 % / 12,4 % | melhorou |
| carga | `carga.otlp.c16.rps` (req/s) | 74,9 | 232,7 | +210,7 % | 2,9 % / 1,1 % | melhorou |
| carga | `carga.otlp.c64.p50` (ms) | 430,9 | 327,5 | +24,0 % | 1,3 % / 7,5 % | melhorou |
| carga | `carga.stream.c1.p50` (ms) | 4,7 | 2,8 | +40,3 % | 3,2 % / 2,9 % | melhorou |
| carga | `carga.stream.c1.rps` (req/s) | 200,3 | 339,2 | +69,3 % | 6,6 % / 2,6 % | melhorou |
| carga | `carga.stream.c16.p50` (ms) | 32,8 | 16,6 | +49,2 % | 1,7 % / 5,0 % | melhorou |
| carga | `carga.stream.c16.rps` (req/s) | 436,2 | 549,2 | +25,9 % | 0,6 % / 8,6 % | melhorou |
| gravação | `gravacao.metricas.pontos_por_s` (pontos/s) | 3 535 | 14 050 | +297,4 % | 0,5 % / 11,0 % | melhorou |
| gravação | `gravacao.otlp.spans_por_s` (spans/s) | 7 969 | 18 123 | +127,4 % | 26,5 % / 8,7 % | melhorou |
| carga | `carga.chat-hit.c1.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-hit.c1.p99` (ms) | 9,6 | 9,9 | -3,7 % | 18,5 % / 7,9 % | dentro do ruído |
| carga | `carga.chat-hit.c16.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-hit.c64.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-miss.c1.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-miss.c1.p99` (ms) | 10,1 | 10,8 | -6,5 % | 27,9 % / 4,7 % | dentro do ruído |
| carga | `carga.chat-miss.c16.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-miss.c64.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-miss.c64.p99` (ms) | 499,3 | 1 711 | -242,7 % | 289,3 % / 14,2 % | dentro do ruído |
| carga | `carga.chat-miss.c64.rps` (req/s) | 397,7 | 171,6 | -56,9 % | 60,8 % / 30,4 % | dentro do ruído |
| carga | `carga.otlp.c1.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.otlp.c16.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.otlp.c64.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.stream.c1.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.stream.c1.p99` (ms) | 11,3 | 11,6 | -2,8 % | 26,0 % / 3,6 % | dentro do ruído |
| carga | `carga.stream.c16.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.stream.c64.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.stream.c64.p50` (ms) | 147,6 | 266,1 | -80,3 % | 39,9 % / 41,7 % | dentro do ruído |
| carga | `carga.stream.c64.p99` (ms) | 245,6 | 1 641 | -568,1 % | 631,6 % / 17,5 % | dentro do ruído |
| carga | `carga.stream.c64.rps` (req/s) | 422,0 | 165,2 | -60,9 % | 59,3 % / 51,2 % | dentro do ruído |
| gravação | `gravacao.dataset.ms_por_item` (ms) | 5,2 | 4,4 | +15,2 % | 40,3 % / 44,3 % | dentro do ruído |
| memória | `api.partida.s` (s) | 1,2 | 1,2 | -0,8 % | 16,5 % / 8,2 % | dentro do ruído |
| memória | `memoria.api_mb` (MB) | 267,5 | 259,6 | +3,0 % | 2,1 % / 0,8 % | dentro do ruído |
