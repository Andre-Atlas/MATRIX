# Antes e depois: `antes-carga2-3` contra `depois-carga2-3`

Resumo: 18 dentro do ruído, 35 melhorou.

Ganho positivo é sempre melhora. Só conta quando as faixas das rodadas não se tocam e a mediana muda 5 % ou mais.

| Fluxo | Métrica | Antes | Depois | Ganho | Ruído antes / depois | Veredito |
|---|---|---:|---:|---:|---:|---|
| carga | `carga.chat-hit.c1.p50` (ms) | 4,3 | 2,8 | +35,9 % | 13,4 % / 4,3 % | melhorou |
| carga | `carga.chat-hit.c1.rps` (req/s) | 214,2 | 329,2 | +53,7 % | 13,7 % / 6,2 % | melhorou |
| carga | `carga.chat-hit.c16.p50` (ms) | 30,0 | 16,1 | +46,2 % | 2,7 % / 0,8 % | melhorou |
| carga | `carga.chat-hit.c16.p99` (ms) | 87,0 | 36,3 | +58,3 % | 9,3 % / 9,2 % | melhorou |
| carga | `carga.chat-hit.c16.rps` (req/s) | 473,3 | 910,1 | +92,3 % | 1,6 % / 1,5 % | melhorou |
| carga | `carga.chat-hit.c64.p50` (ms) | 135,8 | 79,5 | +41,5 % | 1,0 % / 1,4 % | melhorou |
| carga | `carga.chat-hit.c64.p99` (ms) | 229,0 | 121,6 | +46,9 % | 4,8 % / 11,1 % | melhorou |
| carga | `carga.chat-hit.c64.rps` (req/s) | 460,0 | 782,2 | +70,0 % | 1,5 % / 1,5 % | melhorou |
| carga | `carga.chat-miss.c1.p50` (ms) | 4,7 | 2,8 | +40,5 % | 6,9 % / 2,2 % | melhorou |
| carga | `carga.chat-miss.c1.rps` (req/s) | 203,2 | 337,2 | +65,9 % | 6,3 % / 3,2 % | melhorou |
| carga | `carga.chat-miss.c16.p50` (ms) | 31,2 | 16,8 | +46,0 % | 3,0 % / 2,3 % | melhorou |
| carga | `carga.chat-miss.c16.p99` (ms) | 87,9 | 39,3 | +55,3 % | 6,5 % / 3,7 % | melhorou |
| carga | `carga.chat-miss.c16.rps` (req/s) | 462,2 | 866,9 | +87,6 % | 2,8 % / 2,1 % | melhorou |
| carga | `carga.chat-miss.c64.p50` (ms) | 138,9 | 81,3 | +41,5 % | 2,9 % / 2,2 % | melhorou |
| carga | `carga.chat-miss.c64.p99` (ms) | 232,4 | 141,0 | +39,3 % | 5,3 % / 11,7 % | melhorou |
| carga | `carga.chat-miss.c64.rps` (req/s) | 449,8 | 755,9 | +68,1 % | 3,2 % / 2,3 % | melhorou |
| carga | `carga.otlp.c1.p50` (ms) | 65,3 | 16,0 | +75,4 % | 1,3 % / 2,0 % | melhorou |
| carga | `carga.otlp.c1.p99` (ms) | 75,3 | 19,8 | +73,7 % | 5,7 % / 6,1 % | melhorou |
| carga | `carga.otlp.c1.rps` (req/s) | 15,0 | 60,7 | +304,7 % | 1,3 % / 1,6 % | melhorou |
| carga | `carga.otlp.c16.p50` (ms) | 217,5 | 66,4 | +69,5 % | 4,8 % / 4,8 % | melhorou |
| carga | `carga.otlp.c16.p99` (ms) | 268,8 | 110,3 | +59,0 % | 11,7 % / 36,2 % | melhorou |
| carga | `carga.otlp.c16.rps` (req/s) | 75,0 | 236,7 | +215,6 % | 2,5 % / 3,6 % | melhorou |
| carga | `carga.otlp.c64.p50` (ms) | 435,2 | 137,5 | +68,4 % | 0,9 % / 3,4 % | melhorou |
| carga | `carga.otlp.c64.p99` (ms) | 497,9 | 233,9 | +53,0 % | 0,9 % / 14,6 % | melhorou |
| carga | `carga.otlp.c64.rps` (req/s) | 168,4 | 447,9 | +166,0 % | 4,0 % / 4,4 % | melhorou |
| carga | `carga.stream.c1.p50` (ms) | 4,8 | 2,8 | +41,1 % | 8,0 % / 1,4 % | melhorou |
| carga | `carga.stream.c1.rps` (req/s) | 194,3 | 332,3 | +71,0 % | 9,6 % / 2,4 % | melhorou |
| carga | `carga.stream.c16.p50` (ms) | 32,8 | 18,2 | +44,6 % | 3,0 % / 1,0 % | melhorou |
| carga | `carga.stream.c16.p99` (ms) | 92,2 | 41,9 | +54,6 % | 8,3 % / 6,4 % | melhorou |
| carga | `carga.stream.c16.rps` (req/s) | 435,5 | 806,4 | +85,2 % | 0,8 % / 0,8 % | melhorou |
| carga | `carga.stream.c64.p50` (ms) | 147,6 | 87,7 | +40,6 % | 1,0 % / 1,8 % | melhorou |
| carga | `carga.stream.c64.p99` (ms) | 245,2 | 150,7 | +38,5 % | 2,3 % / 7,8 % | melhorou |
| carga | `carga.stream.c64.rps` (req/s) | 424,0 | 699,1 | +64,9 % | 1,5 % / 1,5 % | melhorou |
| gravação | `gravacao.metricas.pontos_por_s` (pontos/s) | 2 148 | 14 029 | +553,3 % | 66,8 % / 9,0 % | melhorou |
| gravação | `gravacao.otlp.spans_por_s` (spans/s) | 6 406 | 18 229 | +184,6 % | 28,9 % / 6,9 % | melhorou |
| carga | `carga.chat-hit.c1.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-hit.c1.p99` (ms) | 9,8 | 9,4 | +4,8 % | 21,0 % / 7,8 % | dentro do ruído |
| carga | `carga.chat-hit.c16.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-hit.c64.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-miss.c1.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-miss.c1.p99` (ms) | 10,4 | 10,9 | -4,2 % | 7,8 % / 6,3 % | dentro do ruído |
| carga | `carga.chat-miss.c16.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-miss.c64.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.otlp.c1.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.otlp.c16.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.otlp.c64.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.stream.c1.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.stream.c1.p99` (ms) | 12,2 | 11,3 | +7,5 % | 17,8 % / 6,4 % | dentro do ruído |
| carga | `carga.stream.c16.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.stream.c64.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| gravação | `gravacao.dataset.ms_por_item` (ms) | 4,5 | 4,8 | -5,0 % | 33,4 % / 7,8 % | dentro do ruído |
| memória | `api.partida.s` (s) | 1,2 | 1,2 | +2,9 % | 19,9 % / 10,4 % | dentro do ruído |
| memória | `memoria.api_mb` (MB) | 266,9 | 268,7 | -0,7 % | 0,7 % / 0,7 % | dentro do ruído |
