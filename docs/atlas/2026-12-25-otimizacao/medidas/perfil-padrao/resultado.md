# Medição `perfil-padrao`

Apple M5 Pro, 15 CPUs, 24 GB, Python 3.14.9, Node v22.24.0. Bancos: compose. Escala 1. 5 rodada(s). Commit `7b2a699`. Carga da máquina no começo: 1,1.

Ruído é a faixa entre a menor e a maior rodada, em relação à mediana.

| Fluxo | Métrica | Mediana | Menor | Maior | Ruído |
|---|---|---:|---:|---:|---:|
| memória | `api.partida.s` (s) | 1,2 | 1,1 | 1,2 | 10,8 % |
| gravação | `gravacao.otlp.spans_por_s` (spans/s) | 16 871 | 16 285 | 18 942 | 15,8 % |
| gravação | `gravacao.metricas.pontos_por_s` (pontos/s) | 13 387 | 13 287 | 14 816 | 11,4 % |
| gravação | `gravacao.dataset.ms_por_item` (ms) | 4,5 | 4,4 | 4,8 | 8,7 % |
| leituras | `leitura.auth-me.p50` (ms) | 3,9 | 3,2 | 4,4 | 30,4 % |
| leituras | `leitura.auth-me.p95` (ms) | 5,0 | 4,8 | 5,7 | 18,1 % |
| leituras | `leitura.visao-geral.p50` (ms) | 23,2 | 22,9 | 23,3 | 2,0 % |
| leituras | `leitura.visao-geral.p95` (ms) | 24,5 | 24,0 | 24,8 | 3,2 % |
| leituras | `leitura.traces.p50` (ms) | 27,2 | 27,0 | 27,4 | 1,8 % |
| leituras | `leitura.traces.p95` (ms) | 28,9 | 28,3 | 29,9 | 5,8 % |
| leituras | `leitura.traces-24h.p50` (ms) | 25,8 | 25,6 | 27,1 | 5,8 % |
| leituras | `leitura.traces-24h.p95` (ms) | 27,4 | 26,7 | 29,5 | 9,9 % |
| leituras | `leitura.trace.p50` (ms) | 7,2 | 6,6 | 7,6 | 13,7 % |
| leituras | `leitura.trace.p95` (ms) | 8,4 | 8,1 | 8,7 | 6,7 % |
| leituras | `leitura.sessoes.p50` (ms) | 18,5 | 18,4 | 18,9 | 2,4 % |
| leituras | `leitura.sessoes.p95` (ms) | 19,7 | 19,2 | 19,9 | 3,3 % |
| leituras | `leitura.sessao.p50` (ms) | 25,7 | 25,2 | 25,8 | 2,2 % |
| leituras | `leitura.sessao.p95` (ms) | 27,5 | 27,0 | 29,1 | 7,5 % |
| leituras | `leitura.runs.p50` (ms) | 13,3 | 13,0 | 13,4 | 3,2 % |
| leituras | `leitura.runs.p95` (ms) | 15,1 | 14,4 | 15,4 | 6,2 % |
| leituras | `leitura.run.p50` (ms) | 6,4 | 6,1 | 7,1 | 16,2 % |
| leituras | `leitura.run.p95` (ms) | 7,9 | 7,0 | 8,4 | 18,8 % |
| leituras | `leitura.run-metricas.p50` (ms) | 11,5 | 10,9 | 11,7 | 7,0 % |
| leituras | `leitura.run-metricas.p95` (ms) | 13,7 | 13,0 | 13,8 | 5,7 % |
| leituras | `leitura.datasets.p50` (ms) | 2,0 | 1,9 | 2,8 | 42,5 % |
| leituras | `leitura.datasets.p95` (ms) | 2,3 | 2,1 | 4,2 | 89,0 % |
| leituras | `leitura.dataset.p50` (ms) | 5,4 | 3,9 | 5,5 | 29,0 % |
| leituras | `leitura.dataset.p95` (ms) | 5,8 | 4,1 | 6,0 | 32,3 % |
| leituras | `leitura.experimentos.p50` (ms) | 2,2 | 2,1 | 2,8 | 33,3 % |
| leituras | `leitura.experimentos.p95` (ms) | 3,2 | 2,3 | 3,3 | 31,9 % |
| leituras | `leitura.prompts.p50` (ms) | 2,6 | 2,4 | 3,5 | 42,8 % |
| leituras | `leitura.prompts.p95` (ms) | 3,5 | 2,7 | 3,8 | 30,7 % |
| leituras | `leitura.gateway-stats.p50` (ms) | 1,1 | 1,1 | 1,8 | 61,6 % |
| leituras | `leitura.gateway-stats.p95` (ms) | 1,4 | 1,3 | 2,1 | 59,4 % |
| leituras | `leitura.gateway-logs.p50` (ms) | 2,6 | 1,9 | 3,1 | 45,9 % |
| leituras | `leitura.gateway-logs.p95` (ms) | 3,2 | 2,0 | 3,8 | 55,2 % |
| leituras | `leitura.gateway-provedores.p50` (ms) | 3,0 | 2,2 | 3,8 | 55,7 % |
| leituras | `leitura.gateway-provedores.p95` (ms) | 3,5 | 2,3 | 4,5 | 61,2 % |
| leituras | `leitura.anotacoes.p50` (ms) | 2,7 | 1,9 | 3,3 | 53,5 % |
| leituras | `leitura.anotacoes.p95` (ms) | 3,0 | 2,0 | 3,7 | 58,1 % |
| leituras | `leitura.alertas.p50` (ms) | 2,8 | 1,8 | 3,4 | 59,7 % |
| leituras | `leitura.alertas.p95` (ms) | 3,0 | 2,0 | 4,2 | 74,6 % |
| leituras | `leitura.drift.p50` (ms) | 3,7 | 2,2 | 3,9 | 48,0 % |
| leituras | `leitura.drift.p95` (ms) | 4,3 | 2,5 | 5,6 | 73,1 % |
| leituras | `leitura.modelos.p50` (ms) | 2,2 | 1,9 | 2,5 | 28,7 % |
| leituras | `leitura.modelos.p95` (ms) | 2,4 | 2,1 | 2,8 | 26,4 % |
| telas | `tela.overview.p50` (ms) | 20,6 | 20,0 | 21,3 | 6,5 % |
| telas | `tela.overview.js` (KB gzip) | 180,1 | 180,1 | 180,1 | 0 % |
| telas | `tela.traces.p50` (ms) | 33,9 | 33,6 | 35,0 | 4,2 % |
| telas | `tela.traces.js` (KB gzip) | 180,7 | 180,7 | 180,7 | 0 % |
| telas | `tela.trace.p50` (ms) | 11,0 | 10,7 | 11,9 | 10,7 % |
| telas | `tela.trace.js` (KB gzip) | 198,9 | 198,9 | 198,9 | 0 % |
| telas | `tela.sessions.p50` (ms) | 23,2 | 22,7 | 23,4 | 3,1 % |
| telas | `tela.sessions.js` (KB gzip) | 180,7 | 180,7 | 180,7 | 0 % |
| telas | `tela.session.p50` (ms) | 28,4 | 28,2 | 29,2 | 3,4 % |
| telas | `tela.session.js` (KB gzip) | 181,3 | 181,3 | 181,3 | 0 % |
| telas | `tela.prompts.p50` (ms) | 6,3 | 6,2 | 6,9 | 10,1 % |
| telas | `tela.prompts.js` (KB gzip) | 180,7 | 180,7 | 180,7 | 0 % |
| telas | `tela.playground.p50` (ms) | 6,9 | 6,7 | 6,9 | 3,6 % |
| telas | `tela.playground.js` (KB gzip) | 190,0 | 190,0 | 190,0 | 0 % |
| telas | `tela.datasets.p50` (ms) | 6,2 | 6,1 | 6,3 | 3,7 % |
| telas | `tela.datasets.js` (KB gzip) | 184,5 | 184,5 | 184,5 | 0 % |
| telas | `tela.dataset.p50` (ms) | 12,6 | 12,2 | 12,7 | 4,2 % |
| telas | `tela.dataset.js` (KB gzip) | 205,1 | 205,1 | 205,1 | 0 % |
| telas | `tela.data-sets.p50` (ms) | 6,0 | 6,0 | 6,1 | 3,1 % |
| telas | `tela.data-sets.js` (KB gzip) | 191,2 | 191,2 | 191,2 | 0 % |
| telas | `tela.experiments.p50` (ms) | 6,6 | 6,5 | 6,7 | 3,5 % |
| telas | `tela.experiments.js` (KB gzip) | 181,3 | 181,3 | 181,3 | 0 % |
| telas | `tela.blind.p50` (ms) | 6,5 | 6,5 | 6,7 | 3,3 % |
| telas | `tela.blind.js` (KB gzip) | 185,5 | 185,5 | 185,5 | 0 % |
| telas | `tela.judge.p50` (ms) | 6,5 | 6,3 | 6,6 | 4,0 % |
| telas | `tela.judge.js` (KB gzip) | 185,1 | 185,1 | 185,1 | 0 % |
| telas | `tela.runs.p50` (ms) | 15,9 | 15,7 | 17,5 | 11,5 % |
| telas | `tela.runs.js` (KB gzip) | 188,0 | 188,0 | 188,0 | 0 % |
| telas | `tela.run.p50` (ms) | 13,6 | 13,4 | 14,1 | 5,0 % |
| telas | `tela.run.js` (KB gzip) | 196,6 | 196,6 | 196,6 | 0 % |
| telas | `tela.sweeps.p50` (ms) | 6,1 | 5,9 | 6,3 | 6,0 % |
| telas | `tela.sweeps.js` (KB gzip) | 197,3 | 197,3 | 197,3 | 0 % |
| telas | `tela.training.p50` (ms) | 46,4 | 44,9 | 47,4 | 5,4 % |
| telas | `tela.training.js` (KB gzip) | 200,9 | 200,9 | 200,9 | 0 % |
| telas | `tela.models.p50` (ms) | 6,6 | 6,4 | 6,6 | 4,2 % |
| telas | `tela.models.js` (KB gzip) | 212,0 | 212,0 | 212,0 | 0 % |
| telas | `tela.lineage.p50` (ms) | 5,6 | 5,4 | 5,9 | 7,5 % |
| telas | `tela.lineage.js` (KB gzip) | 192,4 | 192,4 | 192,4 | 0 % |
| telas | `tela.benchmarks.p50` (ms) | 8,7 | 8,6 | 8,8 | 1,7 % |
| telas | `tela.benchmarks.js` (KB gzip) | 201,1 | 201,1 | 201,1 | 0 % |
| telas | `tela.sandboxes.p50` (ms) | 6,0 | 5,9 | 6,2 | 4,2 % |
| telas | `tela.sandboxes.js` (KB gzip) | 200,0 | 200,0 | 200,0 | 0 % |
| telas | `tela.drift.p50` (ms) | 6,5 | 6,5 | 6,7 | 3,1 % |
| telas | `tela.drift.js` (KB gzip) | 184,3 | 184,3 | 184,3 | 0 % |
| telas | `tela.safety.p50` (ms) | 6,5 | 6,4 | 6,7 | 4,0 % |
| telas | `tela.safety.js` (KB gzip) | 200,4 | 200,4 | 200,4 | 0 % |
| telas | `tela.gateway.p50` (ms) | 8,4 | 8,4 | 9,3 | 10,5 % |
| telas | `tela.gateway.js` (KB gzip) | 203,9 | 203,9 | 203,9 | 0 % |
| telas | `tela.annotations.p50` (ms) | 5,7 | 5,6 | 6,1 | 10,4 % |
| telas | `tela.annotations.js` (KB gzip) | 180,7 | 180,7 | 180,7 | 0 % |
| telas | `tela.alerts.p50` (ms) | 6,9 | 6,8 | 7,0 | 4,1 % |
| telas | `tela.alerts.js` (KB gzip) | 180,7 | 180,7 | 180,7 | 0 % |
| telas | `tela.settings.p50` (ms) | 8,1 | 8,0 | 8,2 | 2,0 % |
| telas | `tela.settings.js` (KB gzip) | 185,1 | 185,1 | 185,1 | 0 % |
| memória | `memoria.web_mb` (MB) | 209,0 | 195,4 | 226,9 | 15,1 % |
| carga | `carga.chat-miss.c1.rps` (req/s) | 332,7 | 328,2 | 335,8 | 2,3 % |
| carga | `carga.chat-miss.c1.p50` (ms) | 2,8 | 2,8 | 2,9 | 1,8 % |
| carga | `carga.chat-miss.c1.p99` (ms) | 11,0 | 10,6 | 11,3 | 6,5 % |
| carga | `carga.chat-miss.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-miss.c16.rps` (req/s) | 870,9 | 859,0 | 877,2 | 2,1 % |
| carga | `carga.chat-miss.c16.p50` (ms) | 16,8 | 16,7 | 16,9 | 1,4 % |
| carga | `carga.chat-miss.c16.p99` (ms) | 38,8 | 38,3 | 40,2 | 4,8 % |
| carga | `carga.chat-miss.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-miss.c64.rps` (req/s) | 764,3 | 761,2 | 767,3 | 0,8 % |
| carga | `carga.chat-miss.c64.p50` (ms) | 81,1 | 80,3 | 81,7 | 1,7 % |
| carga | `carga.chat-miss.c64.p99` (ms) | 130,7 | 127,1 | 140,5 | 10,2 % |
| carga | `carga.chat-miss.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c1.rps` (req/s) | 337,7 | 335,0 | 339,7 | 1,4 % |
| carga | `carga.chat-hit.c1.p50` (ms) | 2,8 | 2,7 | 2,8 | 1,4 % |
| carga | `carga.chat-hit.c1.p99` (ms) | 9,4 | 9,3 | 10,5 | 13,0 % |
| carga | `carga.chat-hit.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c16.rps` (req/s) | 924,0 | 908,0 | 925,9 | 1,9 % |
| carga | `carga.chat-hit.c16.p50` (ms) | 16,1 | 15,9 | 16,3 | 2,4 % |
| carga | `carga.chat-hit.c16.p99` (ms) | 35,1 | 34,4 | 37,5 | 9,0 % |
| carga | `carga.chat-hit.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c64.rps` (req/s) | 784,7 | 781,5 | 790,7 | 1,2 % |
| carga | `carga.chat-hit.c64.p50` (ms) | 78,4 | 78,3 | 79,4 | 1,5 % |
| carga | `carga.chat-hit.c64.p99` (ms) | 134,1 | 125,6 | 145,5 | 14,8 % |
| carga | `carga.chat-hit.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c1.rps` (req/s) | 333,1 | 325,7 | 337,3 | 3,5 % |
| carga | `carga.stream.c1.p50` (ms) | 2,9 | 2,8 | 2,9 | 3,8 % |
| carga | `carga.stream.c1.p99` (ms) | 11,6 | 11,0 | 11,7 | 6,2 % |
| carga | `carga.stream.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c16.rps` (req/s) | 811,2 | 805,2 | 813,4 | 1,0 % |
| carga | `carga.stream.c16.p50` (ms) | 18,1 | 18,0 | 18,1 | 0,3 % |
| carga | `carga.stream.c16.p99` (ms) | 40,6 | 40,2 | 42,3 | 5,2 % |
| carga | `carga.stream.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c64.rps` (req/s) | 708,7 | 686,5 | 711,2 | 3,5 % |
| carga | `carga.stream.c64.p50` (ms) | 87,0 | 86,1 | 89,3 | 3,7 % |
| carga | `carga.stream.c64.p99` (ms) | 156,2 | 138,1 | 159,2 | 13,5 % |
| carga | `carga.stream.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c1.rps` (req/s) | 59,3 | 59,2 | 60,7 | 2,5 % |
| carga | `carga.otlp.c1.p50` (ms) | 16,3 | 15,9 | 16,4 | 3,1 % |
| carga | `carga.otlp.c1.p99` (ms) | 20,2 | 19,7 | 21,2 | 7,8 % |
| carga | `carga.otlp.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c16.rps` (req/s) | 236,9 | 234,9 | 238,7 | 1,6 % |
| carga | `carga.otlp.c16.p50` (ms) | 66,6 | 66,5 | 67,5 | 1,4 % |
| carga | `carga.otlp.c16.p99` (ms) | 117,8 | 88,8 | 137,5 | 41,3 % |
| carga | `carga.otlp.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c64.rps` (req/s) | 454,5 | 450,7 | 463,0 | 2,7 % |
| carga | `carga.otlp.c64.p50` (ms) | 136,5 | 133,7 | 137,2 | 2,6 % |
| carga | `carga.otlp.c64.p99` (ms) | 221,3 | 214,2 | 244,9 | 13,9 % |
| carga | `carga.otlp.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| memória | `memoria.api_mb` (MB) | 274,9 | 274,2 | 275,8 | 0,6 % |
