# Antes e depois: `antes-carga2-2` contra `depois-carga2-2`

Resumo: 18 dentro do ruído, 35 melhorou.

Ganho positivo é sempre melhora. Só conta quando as faixas das rodadas não se tocam e a mediana muda 5 % ou mais.

| Fluxo | Métrica | Antes | Depois | Ganho | Ruído antes / depois | Veredito |
|---|---|---:|---:|---:|---:|---|
| carga | `carga.chat-hit.c1.p50` (ms) | 4,4 | 2,8 | +35,9 % | 3,7 % / 1,4 % | melhorou |
| carga | `carga.chat-hit.c1.rps` (req/s) | 216,0 | 331,2 | +53,3 % | 6,5 % / 3,2 % | melhorou |
| carga | `carga.chat-hit.c16.p50` (ms) | 30,1 | 16,2 | +46,1 % | 1,4 % / 2,1 % | melhorou |
| carga | `carga.chat-hit.c16.p99` (ms) | 88,5 | 35,5 | +59,9 % | 8,1 % / 4,4 % | melhorou |
| carga | `carga.chat-hit.c16.rps` (req/s) | 470,9 | 908,9 | +93,0 % | 1,5 % / 2,1 % | melhorou |
| carga | `carga.chat-hit.c64.p50` (ms) | 135,1 | 80,1 | +40,7 % | 1,1 % / 1,3 % | melhorou |
| carga | `carga.chat-hit.c64.p99` (ms) | 226,4 | 124,8 | +44,9 % | 4,4 % / 12,4 % | melhorou |
| carga | `carga.chat-hit.c64.rps` (req/s) | 459,8 | 779,7 | +69,6 % | 0,5 % / 0,8 % | melhorou |
| carga | `carga.chat-miss.c1.p50` (ms) | 4,6 | 2,8 | +40,0 % | 7,9 % / 0,7 % | melhorou |
| carga | `carga.chat-miss.c1.rps` (req/s) | 205,3 | 342,3 | +66,7 % | 9,0 % / 1,7 % | melhorou |
| carga | `carga.chat-miss.c16.p50` (ms) | 31,1 | 16,9 | +45,8 % | 2,3 % / 1,1 % | melhorou |
| carga | `carga.chat-miss.c16.p99` (ms) | 85,5 | 39,1 | +54,3 % | 5,4 % / 3,9 % | melhorou |
| carga | `carga.chat-miss.c16.rps` (req/s) | 465,0 | 866,3 | +86,3 % | 2,0 % / 1,0 % | melhorou |
| carga | `carga.chat-miss.c64.p50` (ms) | 138,7 | 82,0 | +40,9 % | 1,1 % / 1,7 % | melhorou |
| carga | `carga.chat-miss.c64.p99` (ms) | 233,6 | 142,6 | +39,0 % | 4,9 % / 4,2 % | melhorou |
| carga | `carga.chat-miss.c64.rps` (req/s) | 449,2 | 752,6 | +67,5 % | 1,6 % / 1,1 % | melhorou |
| carga | `carga.otlp.c1.p50` (ms) | 65,6 | 16,1 | +75,5 % | 1,6 % / 1,8 % | melhorou |
| carga | `carga.otlp.c1.p99` (ms) | 73,7 | 20,2 | +72,6 % | 3,9 % / 4,2 % | melhorou |
| carga | `carga.otlp.c1.rps` (req/s) | 15,0 | 60,3 | +302,0 % | 1,3 % / 1,7 % | melhorou |
| carga | `carga.otlp.c16.p50` (ms) | 217,9 | 67,7 | +68,9 % | 3,8 % / 2,9 % | melhorou |
| carga | `carga.otlp.c16.p99` (ms) | 269,3 | 94,3 | +65,0 % | 3,3 % / 47,7 % | melhorou |
| carga | `carga.otlp.c16.rps` (req/s) | 74,4 | 233,7 | +214,1 % | 2,4 % / 3,1 % | melhorou |
| carga | `carga.otlp.c64.p50` (ms) | 433,7 | 136,0 | +68,6 % | 2,0 % / 2,6 % | melhorou |
| carga | `carga.otlp.c64.p99` (ms) | 495,9 | 218,1 | +56,0 % | 2,3 % / 5,1 % | melhorou |
| carga | `carga.otlp.c64.rps` (req/s) | 171,7 | 451,0 | +162,7 % | 3,3 % / 2,4 % | melhorou |
| carga | `carga.stream.c1.p50` (ms) | 4,7 | 2,8 | +40,1 % | 4,9 % / 2,1 % | melhorou |
| carga | `carga.stream.c1.rps` (req/s) | 198,8 | 331,3 | +66,6 % | 7,5 % / 1,7 % | melhorou |
| carga | `carga.stream.c16.p50` (ms) | 32,8 | 18,1 | +44,8 % | 1,6 % / 0,6 % | melhorou |
| carga | `carga.stream.c16.p99` (ms) | 92,6 | 41,8 | +54,9 % | 8,0 % / 3,5 % | melhorou |
| carga | `carga.stream.c16.rps` (req/s) | 434,2 | 810,3 | +86,6 % | 1,4 % / 0,2 % | melhorou |
| carga | `carga.stream.c64.p50` (ms) | 147,8 | 87,4 | +40,9 % | 1,1 % / 2,5 % | melhorou |
| carga | `carga.stream.c64.p99` (ms) | 249,7 | 149,0 | +40,3 % | 3,7 % / 11,8 % | melhorou |
| carga | `carga.stream.c64.rps` (req/s) | 422,3 | 702,6 | +66,4 % | 0,6 % / 1,7 % | melhorou |
| gravação | `gravacao.metricas.pontos_por_s` (pontos/s) | 3 547 | 14 745 | +315,7 % | 40,3 % / 10,0 % | melhorou |
| gravação | `gravacao.otlp.spans_por_s` (spans/s) | 8 090 | 19 218 | +137,5 % | 19,8 % / 7,9 % | melhorou |
| carga | `carga.chat-hit.c1.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-hit.c1.p99` (ms) | 9,6 | 9,5 | +1,5 % | 5,4 % / 5,6 % | dentro do ruído |
| carga | `carga.chat-hit.c16.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-hit.c64.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-miss.c1.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-miss.c1.p99` (ms) | 10,1 | 10,8 | -6,3 % | 11,8 % / 5,6 % | dentro do ruído |
| carga | `carga.chat-miss.c16.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-miss.c64.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.otlp.c1.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.otlp.c16.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.otlp.c64.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.stream.c1.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.stream.c1.p99` (ms) | 12,7 | 11,4 | +9,9 % | 23,0 % / 6,8 % | dentro do ruído |
| carga | `carga.stream.c16.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.stream.c64.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| gravação | `gravacao.dataset.ms_por_item` (ms) | 5,2 | 4,7 | +10,3 % | 16,7 % / 16,4 % | dentro do ruído |
| memória | `api.partida.s` (s) | 1,1 | 1,0 | +4,5 % | 4,5 % / 4,0 % | dentro do ruído |
| memória | `memoria.api_mb` (MB) | 268,1 | 268,3 | -0,1 % | 2,3 % / 0,8 % | dentro do ruído |
