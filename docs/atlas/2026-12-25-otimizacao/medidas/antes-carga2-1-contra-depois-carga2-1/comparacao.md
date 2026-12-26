# Antes e depois: `antes-carga2-1` contra `depois-carga2-1`

Resumo: 17 dentro do ruído, 35 melhorou, 1 piorou.

Ganho positivo é sempre melhora. Só conta quando as faixas das rodadas não se tocam e a mediana muda 5 % ou mais.

| Fluxo | Métrica | Antes | Depois | Ganho | Ruído antes / depois | Veredito |
|---|---|---:|---:|---:|---:|---|
| carga | `carga.chat-miss.c1.p99` (ms) | 10,3 | 11,1 | -7,0 % | 6,8 % / 4,8 % | piorou |
| carga | `carga.chat-hit.c1.p50` (ms) | 4,3 | 2,8 | +36,2 % | 9,2 % / 4,0 % | melhorou |
| carga | `carga.chat-hit.c1.rps` (req/s) | 216,2 | 332,3 | +53,7 % | 9,2 % / 5,8 % | melhorou |
| carga | `carga.chat-hit.c16.p50` (ms) | 30,1 | 16,1 | +46,4 % | 2,1 % / 3,0 % | melhorou |
| carga | `carga.chat-hit.c16.p99` (ms) | 89,5 | 35,2 | +60,6 % | 5,5 % / 4,3 % | melhorou |
| carga | `carga.chat-hit.c16.rps` (req/s) | 472,7 | 912,3 | +93,0 % | 0,7 % / 2,7 % | melhorou |
| carga | `carga.chat-hit.c64.p50` (ms) | 134,6 | 79,8 | +40,7 % | 2,1 % / 2,0 % | melhorou |
| carga | `carga.chat-hit.c64.p99` (ms) | 221,2 | 126,5 | +42,8 % | 6,4 % / 14,3 % | melhorou |
| carga | `carga.chat-hit.c64.rps` (req/s) | 462,2 | 779,5 | +68,6 % | 2,3 % / 3,2 % | melhorou |
| carga | `carga.chat-miss.c1.p50` (ms) | 4,5 | 2,7 | +40,0 % | 5,5 % / 2,2 % | melhorou |
| carga | `carga.chat-miss.c1.rps` (req/s) | 207,7 | 339,7 | +63,6 % | 4,8 % / 3,0 % | melhorou |
| carga | `carga.chat-miss.c16.p50` (ms) | 30,9 | 16,9 | +45,4 % | 2,1 % / 3,3 % | melhorou |
| carga | `carga.chat-miss.c16.p99` (ms) | 87,0 | 39,4 | +54,7 % | 5,9 % / 6,1 % | melhorou |
| carga | `carga.chat-miss.c16.rps` (req/s) | 463,7 | 866,8 | +86,9 % | 0,9 % / 3,1 % | melhorou |
| carga | `carga.chat-miss.c64.p50` (ms) | 138,2 | 82,4 | +40,4 % | 0,9 % / 2,7 % | melhorou |
| carga | `carga.chat-miss.c64.p99` (ms) | 227,9 | 144,1 | +36,8 % | 3,4 % / 15,9 % | melhorou |
| carga | `carga.chat-miss.c64.rps` (req/s) | 452,3 | 750,3 | +65,9 % | 1,2 % / 2,8 % | melhorou |
| carga | `carga.otlp.c1.p50` (ms) | 65,5 | 16,1 | +75,4 % | 2,1 % / 2,1 % | melhorou |
| carga | `carga.otlp.c1.p99` (ms) | 76,0 | 20,6 | +72,8 % | 5,0 % / 6,0 % | melhorou |
| carga | `carga.otlp.c1.rps` (req/s) | 15,0 | 60,2 | +301,3 % | 2,7 % / 1,2 % | melhorou |
| carga | `carga.otlp.c16.p50` (ms) | 220,9 | 66,4 | +69,9 % | 5,5 % / 4,3 % | melhorou |
| carga | `carga.otlp.c16.p99` (ms) | 267,0 | 118,8 | +55,5 % | 15,0 % / 39,1 % | melhorou |
| carga | `carga.otlp.c16.rps` (req/s) | 73,3 | 236,8 | +223,1 % | 3,1 % / 3,2 % | melhorou |
| carga | `carga.otlp.c64.p50` (ms) | 434,6 | 139,1 | +68,0 % | 0,7 % / 2,1 % | melhorou |
| carga | `carga.otlp.c64.p99` (ms) | 501,7 | 228,4 | +54,5 % | 0,9 % / 7,0 % | melhorou |
| carga | `carga.otlp.c64.rps` (req/s) | 170,0 | 442,9 | +160,5 % | 3,9 % / 3,5 % | melhorou |
| carga | `carga.stream.c1.p50` (ms) | 4,6 | 2,8 | +38,7 % | 7,0 % / 3,6 % | melhorou |
| carga | `carga.stream.c1.rps` (req/s) | 205,3 | 331,5 | +61,5 % | 6,3 % / 3,1 % | melhorou |
| carga | `carga.stream.c16.p50` (ms) | 32,9 | 18,2 | +44,6 % | 4,0 % / 2,9 % | melhorou |
| carga | `carga.stream.c16.p99` (ms) | 92,2 | 41,5 | +55,0 % | 17,6 % / 7,7 % | melhorou |
| carga | `carga.stream.c16.rps` (req/s) | 434,5 | 803,5 | +84,9 % | 2,6 % / 2,7 % | melhorou |
| carga | `carga.stream.c64.p50` (ms) | 148,4 | 88,3 | +40,5 % | 1,5 % / 2,9 % | melhorou |
| carga | `carga.stream.c64.p99` (ms) | 244,2 | 140,9 | +42,3 % | 4,0 % / 11,5 % | melhorou |
| carga | `carga.stream.c64.rps` (req/s) | 422,8 | 700,5 | +65,7 % | 1,5 % / 2,5 % | melhorou |
| gravação | `gravacao.metricas.pontos_por_s` (pontos/s) | 3 546 | 14 659 | +313,4 % | 1,3 % / 11,3 % | melhorou |
| gravação | `gravacao.otlp.spans_por_s` (spans/s) | 7 660 | 17 823 | +132,7 % | 22,7 % / 8,1 % | melhorou |
| carga | `carga.chat-hit.c1.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-hit.c1.p99` (ms) | 9,6 | 9,3 | +2,6 % | 6,8 % / 7,3 % | dentro do ruído |
| carga | `carga.chat-hit.c16.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-hit.c64.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-miss.c1.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-miss.c16.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-miss.c64.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.otlp.c1.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.otlp.c16.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.otlp.c64.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.stream.c1.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.stream.c1.p99` (ms) | 11,2 | 11,2 | -0,4 % | 17,2 % / 6,7 % | dentro do ruído |
| carga | `carga.stream.c16.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.stream.c64.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| gravação | `gravacao.dataset.ms_por_item` (ms) | 5,2 | 4,7 | +10,3 % | 36,8 % / 27,9 % | dentro do ruído |
| memória | `api.partida.s` (s) | 1,2 | 1,2 | +0,4 % | 18,4 % / 12,9 % | dentro do ruído |
| memória | `memoria.api_mb` (MB) | 268,0 | 268,2 | -0,1 % | 2,2 % / 0,5 % | dentro do ruído |
