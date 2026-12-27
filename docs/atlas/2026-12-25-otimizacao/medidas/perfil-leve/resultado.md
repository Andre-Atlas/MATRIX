# Medição `perfil-leve`

Apple M5 Pro, 15 CPUs, 24 GB, Python 3.14.9, Node v22.24.0. Bancos: compose. Escala 1. 5 rodada(s). Commit `6b46a6d`. Carga da máquina no começo: 1,2.

Ruído é a faixa entre a menor e a maior rodada, em relação à mediana.

| Fluxo | Métrica | Mediana | Menor | Maior | Ruído |
|---|---|---:|---:|---:|---:|
| memória | `api.partida.s` (s) | 1,0 | 1,0 | 1,2 | 21,5 % |
| gravação | `gravacao.otlp.spans_por_s` (spans/s) | 17 569 | 16 494 | 19 590 | 17,6 % |
| gravação | `gravacao.metricas.pontos_por_s` (pontos/s) | 13 429 | 13 209 | 15 025 | 13,5 % |
| gravação | `gravacao.dataset.ms_por_item` (ms) | 4,7 | 4,6 | 4,9 | 6,5 % |
| leituras | `leitura.auth-me.p50` (ms) | 3,8 | 2,5 | 3,9 | 37,1 % |
| leituras | `leitura.auth-me.p95` (ms) | 4,5 | 3,3 | 4,8 | 33,0 % |
| leituras | `leitura.visao-geral.p50` (ms) | 21,9 | 21,8 | 22,0 | 0,7 % |
| leituras | `leitura.visao-geral.p95` (ms) | 23,3 | 22,7 | 23,7 | 4,3 % |
| leituras | `leitura.traces.p50` (ms) | 25,6 | 25,5 | 26,1 | 2,3 % |
| leituras | `leitura.traces.p95` (ms) | 27,5 | 26,2 | 27,7 | 5,5 % |
| leituras | `leitura.traces-24h.p50` (ms) | 24,8 | 24,7 | 25,2 | 2,0 % |
| leituras | `leitura.traces-24h.p95` (ms) | 26,3 | 25,5 | 29,6 | 15,3 % |
| leituras | `leitura.trace.p50` (ms) | 7,1 | 6,8 | 7,3 | 7,8 % |
| leituras | `leitura.trace.p95` (ms) | 8,2 | 7,7 | 8,5 | 10,5 % |
| leituras | `leitura.sessoes.p50` (ms) | 17,5 | 17,3 | 17,9 | 3,4 % |
| leituras | `leitura.sessoes.p95` (ms) | 18,4 | 18,1 | 20,9 | 15,4 % |
| leituras | `leitura.sessao.p50` (ms) | 24,1 | 23,9 | 24,8 | 3,8 % |
| leituras | `leitura.sessao.p95` (ms) | 25,1 | 25,0 | 27,6 | 10,3 % |
| leituras | `leitura.runs.p50` (ms) | 12,5 | 11,8 | 12,9 | 8,7 % |
| leituras | `leitura.runs.p95` (ms) | 14,2 | 13,7 | 15,7 | 14,1 % |
| leituras | `leitura.run.p50` (ms) | 6,3 | 5,9 | 7,2 | 21,1 % |
| leituras | `leitura.run.p95` (ms) | 7,6 | 7,2 | 8,0 | 10,3 % |
| leituras | `leitura.run-metricas.p50` (ms) | 10,7 | 10,4 | 10,8 | 3,5 % |
| leituras | `leitura.run-metricas.p95` (ms) | 13,1 | 12,5 | 13,5 | 8,0 % |
| leituras | `leitura.datasets.p50` (ms) | 2,2 | 1,9 | 2,7 | 35,7 % |
| leituras | `leitura.datasets.p95` (ms) | 2,8 | 2,2 | 3,1 | 31,7 % |
| leituras | `leitura.dataset.p50` (ms) | 4,1 | 3,8 | 5,8 | 48,8 % |
| leituras | `leitura.dataset.p95` (ms) | 6,0 | 4,2 | 6,4 | 37,7 % |
| leituras | `leitura.experimentos.p50` (ms) | 2,3 | 2,1 | 3,2 | 47,9 % |
| leituras | `leitura.experimentos.p95` (ms) | 2,5 | 2,3 | 3,6 | 52,0 % |
| leituras | `leitura.prompts.p50` (ms) | 3,1 | 2,5 | 3,8 | 41,2 % |
| leituras | `leitura.prompts.p95` (ms) | 3,6 | 2,6 | 4,3 | 45,4 % |
| leituras | `leitura.gateway-stats.p50` (ms) | 1,3 | 1,1 | 1,8 | 50,8 % |
| leituras | `leitura.gateway-stats.p95` (ms) | 1,8 | 1,4 | 2,0 | 36,1 % |
| leituras | `leitura.gateway-logs.p50` (ms) | 2,6 | 2,2 | 3,3 | 43,4 % |
| leituras | `leitura.gateway-logs.p95` (ms) | 3,0 | 2,8 | 3,9 | 37,8 % |
| leituras | `leitura.gateway-provedores.p50` (ms) | 3,5 | 3,0 | 4,0 | 29,5 % |
| leituras | `leitura.gateway-provedores.p95` (ms) | 3,9 | 3,4 | 4,5 | 29,8 % |
| leituras | `leitura.anotacoes.p50` (ms) | 3,2 | 2,6 | 3,7 | 35,1 % |
| leituras | `leitura.anotacoes.p95` (ms) | 3,7 | 3,0 | 4,3 | 34,0 % |
| leituras | `leitura.alertas.p50` (ms) | 3,3 | 2,9 | 4,2 | 41,1 % |
| leituras | `leitura.alertas.p95` (ms) | 4,1 | 3,3 | 4,6 | 31,3 % |
| leituras | `leitura.drift.p50` (ms) | 4,0 | 3,7 | 4,0 | 7,2 % |
| leituras | `leitura.drift.p95` (ms) | 4,7 | 4,5 | 5,4 | 20,8 % |
| leituras | `leitura.modelos.p50` (ms) | 2,4 | 2,4 | 2,5 | 3,2 % |
| leituras | `leitura.modelos.p95` (ms) | 2,8 | 2,7 | 2,8 | 6,1 % |
| telas | `tela.overview.p50` (ms) | 19,5 | 18,5 | 20,0 | 7,6 % |
| telas | `tela.overview.js` (KB gzip) | 180,1 | 180,1 | 180,1 | 0 % |
| telas | `tela.traces.p50` (ms) | 32,5 | 32,1 | 33,3 | 3,8 % |
| telas | `tela.traces.js` (KB gzip) | 180,7 | 180,7 | 180,7 | 0 % |
| telas | `tela.trace.p50` (ms) | 10,7 | 10,6 | 11,3 | 6,5 % |
| telas | `tela.trace.js` (KB gzip) | 198,9 | 198,9 | 198,9 | 0 % |
| telas | `tela.sessions.p50` (ms) | 21,9 | 21,6 | 22,7 | 4,9 % |
| telas | `tela.sessions.js` (KB gzip) | 180,7 | 180,7 | 180,7 | 0 % |
| telas | `tela.session.p50` (ms) | 26,4 | 26,3 | 27,0 | 2,9 % |
| telas | `tela.session.js` (KB gzip) | 181,3 | 181,3 | 181,3 | 0 % |
| telas | `tela.prompts.p50` (ms) | 6,2 | 6,1 | 6,3 | 3,0 % |
| telas | `tela.prompts.js` (KB gzip) | 180,7 | 180,7 | 180,7 | 0 % |
| telas | `tela.playground.p50` (ms) | 6,8 | 6,7 | 7,0 | 4,6 % |
| telas | `tela.playground.js` (KB gzip) | 190,0 | 190,0 | 190,0 | 0 % |
| telas | `tela.datasets.p50` (ms) | 6,2 | 6,1 | 6,3 | 2,8 % |
| telas | `tela.datasets.js` (KB gzip) | 184,5 | 184,5 | 184,5 | 0 % |
| telas | `tela.dataset.p50` (ms) | 12,3 | 12,1 | 12,4 | 2,4 % |
| telas | `tela.dataset.js` (KB gzip) | 205,1 | 205,1 | 205,1 | 0 % |
| telas | `tela.data-sets.p50` (ms) | 6,0 | 5,9 | 6,1 | 3,5 % |
| telas | `tela.data-sets.js` (KB gzip) | 191,2 | 191,2 | 191,2 | 0 % |
| telas | `tela.experiments.p50` (ms) | 6,6 | 6,5 | 6,6 | 2,3 % |
| telas | `tela.experiments.js` (KB gzip) | 181,3 | 181,3 | 181,3 | 0 % |
| telas | `tela.blind.p50` (ms) | 6,5 | 6,4 | 6,5 | 1,8 % |
| telas | `tela.blind.js` (KB gzip) | 185,5 | 185,5 | 185,5 | 0 % |
| telas | `tela.judge.p50` (ms) | 6,5 | 6,4 | 6,6 | 3,5 % |
| telas | `tela.judge.js` (KB gzip) | 185,1 | 185,1 | 185,1 | 0 % |
| telas | `tela.runs.p50` (ms) | 15,0 | 14,8 | 15,2 | 2,1 % |
| telas | `tela.runs.js` (KB gzip) | 188,0 | 188,0 | 188,0 | 0 % |
| telas | `tela.run.p50` (ms) | 12,9 | 12,6 | 13,3 | 5,5 % |
| telas | `tela.run.js` (KB gzip) | 196,6 | 196,6 | 196,6 | 0 % |
| telas | `tela.sweeps.p50` (ms) | 5,9 | 5,8 | 6,1 | 3,7 % |
| telas | `tela.sweeps.js` (KB gzip) | 197,3 | 197,3 | 197,3 | 0 % |
| telas | `tela.training.p50` (ms) | 43,9 | 43,5 | 44,9 | 3,2 % |
| telas | `tela.training.js` (KB gzip) | 200,9 | 200,9 | 200,9 | 0 % |
| telas | `tela.models.p50` (ms) | 6,7 | 6,5 | 6,7 | 3,3 % |
| telas | `tela.models.js` (KB gzip) | 212,0 | 212,0 | 212,0 | 0 % |
| telas | `tela.lineage.p50` (ms) | 5,5 | 5,4 | 5,6 | 3,8 % |
| telas | `tela.lineage.js` (KB gzip) | 192,4 | 192,4 | 192,4 | 0 % |
| telas | `tela.benchmarks.p50` (ms) | 8,8 | 8,7 | 9,0 | 3,3 % |
| telas | `tela.benchmarks.js` (KB gzip) | 201,1 | 201,1 | 201,1 | 0 % |
| telas | `tela.sandboxes.p50` (ms) | 5,9 | 5,8 | 6,1 | 4,5 % |
| telas | `tela.sandboxes.js` (KB gzip) | 200,0 | 200,0 | 200,0 | 0 % |
| telas | `tela.drift.p50` (ms) | 6,5 | 6,4 | 6,5 | 2,5 % |
| telas | `tela.drift.js` (KB gzip) | 184,3 | 184,3 | 184,3 | 0 % |
| telas | `tela.safety.p50` (ms) | 6,4 | 6,3 | 6,6 | 4,7 % |
| telas | `tela.safety.js` (KB gzip) | 200,4 | 200,4 | 200,4 | 0 % |
| telas | `tela.gateway.p50` (ms) | 8,4 | 8,4 | 8,8 | 4,6 % |
| telas | `tela.gateway.js` (KB gzip) | 203,9 | 203,9 | 203,9 | 0 % |
| telas | `tela.annotations.p50` (ms) | 5,7 | 5,5 | 5,9 | 6,3 % |
| telas | `tela.annotations.js` (KB gzip) | 180,7 | 180,7 | 180,7 | 0 % |
| telas | `tela.alerts.p50` (ms) | 6,9 | 6,8 | 7,1 | 4,2 % |
| telas | `tela.alerts.js` (KB gzip) | 180,7 | 180,7 | 180,7 | 0 % |
| telas | `tela.settings.p50` (ms) | 8,1 | 7,9 | 8,3 | 5,2 % |
| telas | `tela.settings.js` (KB gzip) | 185,1 | 185,1 | 185,1 | 0 % |
| memória | `memoria.web_mb` (MB) | 229,7 | 194,9 | 231,7 | 16,0 % |
| carga | `carga.chat-miss.c1.rps` (req/s) | 328,2 | 324,7 | 332,2 | 2,3 % |
| carga | `carga.chat-miss.c1.p50` (ms) | 2,9 | 2,8 | 2,9 | 2,5 % |
| carga | `carga.chat-miss.c1.p99` (ms) | 11,2 | 10,7 | 11,5 | 7,3 % |
| carga | `carga.chat-miss.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-miss.c16.rps` (req/s) | 872,9 | 861,0 | 880,2 | 2,2 % |
| carga | `carga.chat-miss.c16.p50` (ms) | 16,7 | 16,6 | 17,1 | 2,5 % |
| carga | `carga.chat-miss.c16.p99` (ms) | 38,8 | 38,0 | 39,2 | 3,0 % |
| carga | `carga.chat-miss.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-miss.c64.rps` (req/s) | 764,4 | 760,7 | 770,9 | 1,3 % |
| carga | `carga.chat-miss.c64.p50` (ms) | 80,1 | 79,9 | 81,4 | 1,9 % |
| carga | `carga.chat-miss.c64.p99` (ms) | 142,0 | 129,7 | 145,5 | 11,1 % |
| carga | `carga.chat-miss.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c1.rps` (req/s) | 334,5 | 328,2 | 340,0 | 3,5 % |
| carga | `carga.chat-hit.c1.p50` (ms) | 2,8 | 2,7 | 2,8 | 2,2 % |
| carga | `carga.chat-hit.c1.p99` (ms) | 9,4 | 9,4 | 9,8 | 3,7 % |
| carga | `carga.chat-hit.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c16.rps` (req/s) | 923,6 | 906,0 | 932,6 | 2,9 % |
| carga | `carga.chat-hit.c16.p50` (ms) | 16,0 | 15,9 | 16,3 | 2,6 % |
| carga | `carga.chat-hit.c16.p99` (ms) | 34,8 | 33,9 | 36,0 | 6,0 % |
| carga | `carga.chat-hit.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c64.rps` (req/s) | 789,9 | 784,5 | 792,5 | 1,0 % |
| carga | `carga.chat-hit.c64.p50` (ms) | 78,4 | 77,9 | 79,0 | 1,3 % |
| carga | `carga.chat-hit.c64.p99` (ms) | 138,9 | 132,2 | 141,6 | 6,7 % |
| carga | `carga.chat-hit.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c1.rps` (req/s) | 328,7 | 322,5 | 332,0 | 2,9 % |
| carga | `carga.stream.c1.p50` (ms) | 2,9 | 2,9 | 2,9 | 2,1 % |
| carga | `carga.stream.c1.p99` (ms) | 11,7 | 11,3 | 11,9 | 4,9 % |
| carga | `carga.stream.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c16.rps` (req/s) | 814,9 | 804,5 | 818,7 | 1,7 % |
| carga | `carga.stream.c16.p50` (ms) | 18,0 | 17,9 | 18,1 | 1,5 % |
| carga | `carga.stream.c16.p99` (ms) | 42,8 | 41,2 | 44,1 | 6,8 % |
| carga | `carga.stream.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c64.rps` (req/s) | 710,9 | 704,4 | 717,3 | 1,8 % |
| carga | `carga.stream.c64.p50` (ms) | 86,5 | 86,2 | 87,7 | 1,7 % |
| carga | `carga.stream.c64.p99` (ms) | 147,3 | 136,1 | 148,8 | 8,6 % |
| carga | `carga.stream.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c1.rps` (req/s) | 59,8 | 59,0 | 60,7 | 2,8 % |
| carga | `carga.otlp.c1.p50` (ms) | 16,2 | 15,9 | 16,5 | 3,8 % |
| carga | `carga.otlp.c1.p99` (ms) | 19,8 | 19,6 | 22,1 | 12,5 % |
| carga | `carga.otlp.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c16.rps` (req/s) | 237,1 | 233,5 | 240,3 | 2,9 % |
| carga | `carga.otlp.c16.p50` (ms) | 66,8 | 66,0 | 69,4 | 5,1 % |
| carga | `carga.otlp.c16.p99` (ms) | 86,1 | 83,6 | 123,6 | 46,5 % |
| carga | `carga.otlp.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c64.rps` (req/s) | 453,4 | 447,9 | 460,2 | 2,7 % |
| carga | `carga.otlp.c64.p50` (ms) | 136,6 | 133,6 | 137,6 | 2,9 % |
| carga | `carga.otlp.c64.p99` (ms) | 224,1 | 220,8 | 229,3 | 3,8 % |
| carga | `carga.otlp.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| memória | `memoria.api_mb` (MB) | 275,5 | 274,9 | 275,8 | 0,3 % |
