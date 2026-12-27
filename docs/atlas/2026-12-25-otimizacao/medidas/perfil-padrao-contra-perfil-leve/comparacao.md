# Antes e depois: `perfil-padrao` contra `perfil-leve`

Resumo: 141 dentro do ruído, 9 melhorou.

Ganho positivo é sempre melhora. Só conta quando as faixas das rodadas não se tocam e a mediana muda 5 % ou mais.

| Fluxo | Métrica | Antes | Depois | Ganho | Ruído antes / depois | Veredito |
|---|---|---:|---:|---:|---:|---|
| leituras | `leitura.auth-me.p95` (ms) | 5,0 | 4,5 | +9,7 % | 18,1 % / 33,0 % | melhorou |
| leituras | `leitura.run-metricas.p50` (ms) | 11,5 | 10,7 | +7,1 % | 7,0 % / 3,5 % | melhorou |
| leituras | `leitura.runs.p50` (ms) | 13,3 | 12,5 | +5,8 % | 3,2 % / 8,7 % | melhorou |
| leituras | `leitura.sessao.p50` (ms) | 25,7 | 24,1 | +6,3 % | 2,2 % / 3,8 % | melhorou |
| leituras | `leitura.sessoes.p50` (ms) | 18,5 | 17,5 | +5,4 % | 2,4 % / 3,4 % | melhorou |
| leituras | `leitura.traces.p50` (ms) | 27,2 | 25,6 | +5,9 % | 1,8 % / 2,3 % | melhorou |
| leituras | `leitura.visao-geral.p50` (ms) | 23,2 | 21,9 | +5,7 % | 2,0 % / 0,7 % | melhorou |
| telas | `tela.runs.p50` (ms) | 15,9 | 15,0 | +5,7 % | 11,5 % / 2,1 % | melhorou |
| telas | `tela.session.p50` (ms) | 28,4 | 26,4 | +6,8 % | 3,4 % / 2,9 % | melhorou |
| carga | `carga.chat-hit.c1.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-hit.c1.p50` (ms) | 2,8 | 2,8 | -0,7 % | 1,4 % / 2,2 % | dentro do ruído |
| carga | `carga.chat-hit.c1.p99` (ms) | 9,4 | 9,4 | +0,1 % | 13,0 % / 3,7 % | dentro do ruído |
| carga | `carga.chat-hit.c1.rps` (req/s) | 337,7 | 334,5 | -0,9 % | 1,4 % / 3,5 % | dentro do ruído |
| carga | `carga.chat-hit.c16.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-hit.c16.p50` (ms) | 16,1 | 16,0 | +0,4 % | 2,4 % / 2,6 % | dentro do ruído |
| carga | `carga.chat-hit.c16.p99` (ms) | 35,1 | 34,8 | +0,9 % | 9,0 % / 6,0 % | dentro do ruído |
| carga | `carga.chat-hit.c16.rps` (req/s) | 924,0 | 923,6 | +0,0 % | 1,9 % / 2,9 % | dentro do ruído |
| carga | `carga.chat-hit.c64.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-hit.c64.p50` (ms) | 78,4 | 78,4 | +0,1 % | 1,5 % / 1,3 % | dentro do ruído |
| carga | `carga.chat-hit.c64.p99` (ms) | 134,1 | 138,9 | -3,6 % | 14,8 % / 6,7 % | dentro do ruído |
| carga | `carga.chat-hit.c64.rps` (req/s) | 784,7 | 789,9 | +0,7 % | 1,2 % / 1,0 % | dentro do ruído |
| carga | `carga.chat-miss.c1.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-miss.c1.p50` (ms) | 2,8 | 2,9 | -1,8 % | 1,8 % / 2,5 % | dentro do ruído |
| carga | `carga.chat-miss.c1.p99` (ms) | 11,0 | 11,2 | -1,2 % | 6,5 % / 7,3 % | dentro do ruído |
| carga | `carga.chat-miss.c1.rps` (req/s) | 332,7 | 328,2 | -1,4 % | 2,3 % / 2,3 % | dentro do ruído |
| carga | `carga.chat-miss.c16.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-miss.c16.p50` (ms) | 16,8 | 16,7 | +0,2 % | 1,4 % / 2,5 % | dentro do ruído |
| carga | `carga.chat-miss.c16.p99` (ms) | 38,8 | 38,8 | +0,1 % | 4,8 % / 3,0 % | dentro do ruído |
| carga | `carga.chat-miss.c16.rps` (req/s) | 870,9 | 872,9 | +0,2 % | 2,1 % / 2,2 % | dentro do ruído |
| carga | `carga.chat-miss.c64.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-miss.c64.p50` (ms) | 81,1 | 80,1 | +1,2 % | 1,7 % / 1,9 % | dentro do ruído |
| carga | `carga.chat-miss.c64.p99` (ms) | 130,7 | 142,0 | -8,7 % | 10,2 % / 11,1 % | dentro do ruído |
| carga | `carga.chat-miss.c64.rps` (req/s) | 764,3 | 764,4 | +0,0 % | 0,8 % / 1,3 % | dentro do ruído |
| carga | `carga.otlp.c1.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.otlp.c1.p50` (ms) | 16,3 | 16,2 | +0,6 % | 3,1 % / 3,8 % | dentro do ruído |
| carga | `carga.otlp.c1.p99` (ms) | 20,2 | 19,8 | +2,1 % | 7,8 % / 12,5 % | dentro do ruído |
| carga | `carga.otlp.c1.rps` (req/s) | 59,3 | 59,8 | +0,8 % | 2,5 % / 2,8 % | dentro do ruído |
| carga | `carga.otlp.c16.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.otlp.c16.p50` (ms) | 66,6 | 66,8 | -0,3 % | 1,4 % / 5,1 % | dentro do ruído |
| carga | `carga.otlp.c16.p99` (ms) | 117,8 | 86,1 | +26,9 % | 41,3 % / 46,5 % | dentro do ruído |
| carga | `carga.otlp.c16.rps` (req/s) | 236,9 | 237,1 | +0,1 % | 1,6 % / 2,9 % | dentro do ruído |
| carga | `carga.otlp.c64.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.otlp.c64.p50` (ms) | 136,5 | 136,6 | -0,1 % | 2,6 % / 2,9 % | dentro do ruído |
| carga | `carga.otlp.c64.p99` (ms) | 221,3 | 224,1 | -1,2 % | 13,9 % / 3,8 % | dentro do ruído |
| carga | `carga.otlp.c64.rps` (req/s) | 454,5 | 453,4 | -0,2 % | 2,7 % / 2,7 % | dentro do ruído |
| carga | `carga.stream.c1.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.stream.c1.p50` (ms) | 2,9 | 2,9 | -1,4 % | 3,8 % / 2,1 % | dentro do ruído |
| carga | `carga.stream.c1.p99` (ms) | 11,6 | 11,7 | -1,5 % | 6,2 % / 4,9 % | dentro do ruído |
| carga | `carga.stream.c1.rps` (req/s) | 333,1 | 328,7 | -1,3 % | 3,5 % / 2,9 % | dentro do ruído |
| carga | `carga.stream.c16.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.stream.c16.p50` (ms) | 18,1 | 18,0 | +0,6 % | 0,3 % / 1,5 % | dentro do ruído |
| carga | `carga.stream.c16.p99` (ms) | 40,6 | 42,8 | -5,5 % | 5,2 % / 6,8 % | dentro do ruído |
| carga | `carga.stream.c16.rps` (req/s) | 811,2 | 814,9 | +0,5 % | 1,0 % / 1,7 % | dentro do ruído |
| carga | `carga.stream.c64.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.stream.c64.p50` (ms) | 87,0 | 86,5 | +0,6 % | 3,7 % / 1,7 % | dentro do ruído |
| carga | `carga.stream.c64.p99` (ms) | 156,2 | 147,3 | +5,7 % | 13,5 % / 8,6 % | dentro do ruído |
| carga | `carga.stream.c64.rps` (req/s) | 708,7 | 710,9 | +0,3 % | 3,5 % / 1,8 % | dentro do ruído |
| gravação | `gravacao.dataset.ms_por_item` (ms) | 4,5 | 4,7 | -4,5 % | 8,7 % / 6,5 % | dentro do ruído |
| gravação | `gravacao.metricas.pontos_por_s` (pontos/s) | 13 387 | 13 429 | +0,3 % | 11,4 % / 13,5 % | dentro do ruído |
| gravação | `gravacao.otlp.spans_por_s` (spans/s) | 16 871 | 17 569 | +4,1 % | 15,8 % / 17,6 % | dentro do ruído |
| leituras | `leitura.alertas.p50` (ms) | 2,8 | 3,3 | -20,6 % | 59,7 % / 41,1 % | dentro do ruído |
| leituras | `leitura.alertas.p95` (ms) | 3,0 | 4,1 | -37,1 % | 74,6 % / 31,3 % | dentro do ruído |
| leituras | `leitura.anotacoes.p50` (ms) | 2,7 | 3,2 | -19,9 % | 53,5 % / 35,1 % | dentro do ruído |
| leituras | `leitura.anotacoes.p95` (ms) | 3,0 | 3,7 | -23,1 % | 58,1 % / 34,0 % | dentro do ruído |
| leituras | `leitura.auth-me.p50` (ms) | 3,9 | 3,8 | +2,3 % | 30,4 % / 37,1 % | dentro do ruído |
| leituras | `leitura.dataset.p50` (ms) | 5,4 | 4,1 | +24,3 % | 29,0 % / 48,8 % | dentro do ruído |
| leituras | `leitura.dataset.p95` (ms) | 5,8 | 6,0 | -4,0 % | 32,3 % / 37,7 % | dentro do ruído |
| leituras | `leitura.datasets.p50` (ms) | 2,0 | 2,2 | -9,3 % | 42,5 % / 35,7 % | dentro do ruído |
| leituras | `leitura.datasets.p95` (ms) | 2,3 | 2,8 | -21,7 % | 89,0 % / 31,7 % | dentro do ruído |
| leituras | `leitura.drift.p50` (ms) | 3,7 | 4,0 | -8,9 % | 48,0 % / 7,2 % | dentro do ruído |
| leituras | `leitura.drift.p95` (ms) | 4,3 | 4,7 | -9,1 % | 73,1 % / 20,8 % | dentro do ruído |
| leituras | `leitura.experimentos.p50` (ms) | 2,2 | 2,3 | -5,5 % | 33,3 % / 47,9 % | dentro do ruído |
| leituras | `leitura.experimentos.p95` (ms) | 3,2 | 2,5 | +19,6 % | 31,9 % / 52,0 % | dentro do ruído |
| leituras | `leitura.gateway-logs.p50` (ms) | 2,6 | 2,6 | -0,8 % | 45,9 % / 43,4 % | dentro do ruído |
| leituras | `leitura.gateway-logs.p95` (ms) | 3,2 | 3,0 | +6,1 % | 55,2 % / 37,8 % | dentro do ruído |
| leituras | `leitura.gateway-provedores.p50` (ms) | 3,0 | 3,5 | -18,7 % | 55,7 % / 29,5 % | dentro do ruído |
| leituras | `leitura.gateway-provedores.p95` (ms) | 3,5 | 3,9 | -10,0 % | 61,2 % / 29,8 % | dentro do ruído |
| leituras | `leitura.gateway-stats.p50` (ms) | 1,1 | 1,3 | -15,1 % | 61,6 % / 50,8 % | dentro do ruído |
| leituras | `leitura.gateway-stats.p95` (ms) | 1,4 | 1,8 | -27,5 % | 59,4 % / 36,1 % | dentro do ruído |
| leituras | `leitura.modelos.p50` (ms) | 2,2 | 2,4 | -13,0 % | 28,7 % / 3,2 % | dentro do ruído |
| leituras | `leitura.modelos.p95` (ms) | 2,4 | 2,8 | -16,2 % | 26,4 % / 6,1 % | dentro do ruído |
| leituras | `leitura.prompts.p50` (ms) | 2,6 | 3,1 | -22,3 % | 42,8 % / 41,2 % | dentro do ruído |
| leituras | `leitura.prompts.p95` (ms) | 3,5 | 3,6 | -1,1 % | 30,7 % / 45,4 % | dentro do ruído |
| leituras | `leitura.run-metricas.p95` (ms) | 13,7 | 13,1 | +4,7 % | 5,7 % / 8,0 % | dentro do ruído |
| leituras | `leitura.run.p50` (ms) | 6,4 | 6,3 | +1,2 % | 16,2 % / 21,1 % | dentro do ruído |
| leituras | `leitura.run.p95` (ms) | 7,9 | 7,6 | +4,2 % | 18,8 % / 10,3 % | dentro do ruído |
| leituras | `leitura.runs.p95` (ms) | 15,1 | 14,2 | +6,5 % | 6,2 % / 14,1 % | dentro do ruído |
| leituras | `leitura.sessao.p95` (ms) | 27,5 | 25,1 | +8,6 % | 7,5 % / 10,3 % | dentro do ruído |
| leituras | `leitura.sessoes.p95` (ms) | 19,7 | 18,4 | +6,7 % | 3,3 % / 15,4 % | dentro do ruído |
| leituras | `leitura.trace.p50` (ms) | 7,2 | 7,1 | +0,7 % | 13,7 % / 7,8 % | dentro do ruído |
| leituras | `leitura.trace.p95` (ms) | 8,4 | 8,2 | +3,1 % | 6,7 % / 10,5 % | dentro do ruído |
| leituras | `leitura.traces-24h.p50` (ms) | 25,8 | 24,8 | +4,1 % | 5,8 % / 2,0 % | dentro do ruído |
| leituras | `leitura.traces-24h.p95` (ms) | 27,4 | 26,3 | +4,0 % | 9,9 % / 15,3 % | dentro do ruído |
| leituras | `leitura.traces.p95` (ms) | 28,9 | 27,5 | +4,6 % | 5,8 % / 5,5 % | dentro do ruído |
| leituras | `leitura.visao-geral.p95` (ms) | 24,5 | 23,3 | +4,8 % | 3,2 % / 4,3 % | dentro do ruído |
| memória | `api.partida.s` (s) | 1,2 | 1,0 | +16,1 % | 10,8 % / 21,5 % | dentro do ruído |
| memória | `memoria.api_mb` (MB) | 274,9 | 275,5 | -0,2 % | 0,6 % / 0,3 % | dentro do ruído |
| memória | `memoria.web_mb` (MB) | 209,0 | 229,7 | -9,9 % | 15,1 % / 16,0 % | dentro do ruído |
| telas | `tela.alerts.js` (KB gzip) | 180,7 | 180,7 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.alerts.p50` (ms) | 6,9 | 6,9 | +0,2 % | 4,1 % / 4,2 % | dentro do ruído |
| telas | `tela.annotations.js` (KB gzip) | 180,7 | 180,7 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.annotations.p50` (ms) | 5,7 | 5,7 | -0,8 % | 10,4 % / 6,3 % | dentro do ruído |
| telas | `tela.benchmarks.js` (KB gzip) | 201,1 | 201,1 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.benchmarks.p50` (ms) | 8,7 | 8,8 | -1,5 % | 1,7 % / 3,3 % | dentro do ruído |
| telas | `tela.blind.js` (KB gzip) | 185,5 | 185,5 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.blind.p50` (ms) | 6,5 | 6,5 | +1,0 % | 3,3 % / 1,8 % | dentro do ruído |
| telas | `tela.data-sets.js` (KB gzip) | 191,2 | 191,2 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.data-sets.p50` (ms) | 6,0 | 6,0 | +1,5 % | 3,1 % / 3,5 % | dentro do ruído |
| telas | `tela.dataset.js` (KB gzip) | 205,1 | 205,1 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.dataset.p50` (ms) | 12,6 | 12,3 | +2,9 % | 4,2 % / 2,4 % | dentro do ruído |
| telas | `tela.datasets.js` (KB gzip) | 184,5 | 184,5 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.datasets.p50` (ms) | 6,2 | 6,2 | -0,5 % | 3,7 % / 2,8 % | dentro do ruído |
| telas | `tela.drift.js` (KB gzip) | 184,3 | 184,3 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.drift.p50` (ms) | 6,5 | 6,5 | +0,9 % | 3,1 % / 2,5 % | dentro do ruído |
| telas | `tela.experiments.js` (KB gzip) | 181,3 | 181,3 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.experiments.p50` (ms) | 6,6 | 6,6 | -0,1 % | 3,5 % / 2,3 % | dentro do ruído |
| telas | `tela.gateway.js` (KB gzip) | 203,9 | 203,9 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.gateway.p50` (ms) | 8,4 | 8,4 | -0,3 % | 10,5 % / 4,6 % | dentro do ruído |
| telas | `tela.judge.js` (KB gzip) | 185,1 | 185,1 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.judge.p50` (ms) | 6,5 | 6,5 | +0,1 % | 4,0 % / 3,5 % | dentro do ruído |
| telas | `tela.lineage.js` (KB gzip) | 192,4 | 192,4 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.lineage.p50` (ms) | 5,6 | 5,5 | +1,8 % | 7,5 % / 3,8 % | dentro do ruído |
| telas | `tela.models.js` (KB gzip) | 212,0 | 212,0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.models.p50` (ms) | 6,6 | 6,7 | -1,7 % | 4,2 % / 3,3 % | dentro do ruído |
| telas | `tela.overview.js` (KB gzip) | 180,1 | 180,1 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.overview.p50` (ms) | 20,6 | 19,5 | +5,6 % | 6,5 % / 7,6 % | dentro do ruído |
| telas | `tela.playground.js` (KB gzip) | 190,0 | 190,0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.playground.p50` (ms) | 6,9 | 6,8 | +1,5 % | 3,6 % / 4,6 % | dentro do ruído |
| telas | `tela.prompts.js` (KB gzip) | 180,7 | 180,7 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.prompts.p50` (ms) | 6,3 | 6,2 | +0,9 % | 10,1 % / 3,0 % | dentro do ruído |
| telas | `tela.run.js` (KB gzip) | 196,6 | 196,6 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.run.p50` (ms) | 13,6 | 12,9 | +4,5 % | 5,0 % / 5,5 % | dentro do ruído |
| telas | `tela.runs.js` (KB gzip) | 188,0 | 188,0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.safety.js` (KB gzip) | 200,4 | 200,4 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.safety.p50` (ms) | 6,5 | 6,4 | +2,6 % | 4,0 % / 4,7 % | dentro do ruído |
| telas | `tela.sandboxes.js` (KB gzip) | 200,0 | 200,0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.sandboxes.p50` (ms) | 6,0 | 5,9 | +0,9 % | 4,2 % / 4,5 % | dentro do ruído |
| telas | `tela.session.js` (KB gzip) | 181,3 | 181,3 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.sessions.js` (KB gzip) | 180,7 | 180,7 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.sessions.p50` (ms) | 23,2 | 21,9 | +5,4 % | 3,1 % / 4,9 % | dentro do ruído |
| telas | `tela.settings.js` (KB gzip) | 185,1 | 185,1 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.settings.p50` (ms) | 8,1 | 8,1 | +0,2 % | 2,0 % / 5,2 % | dentro do ruído |
| telas | `tela.sweeps.js` (KB gzip) | 197,3 | 197,3 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.sweeps.p50` (ms) | 6,1 | 5,9 | +2,9 % | 6,0 % / 3,7 % | dentro do ruído |
| telas | `tela.trace.js` (KB gzip) | 198,9 | 198,9 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.trace.p50` (ms) | 11,0 | 10,7 | +2,8 % | 10,7 % / 6,5 % | dentro do ruído |
| telas | `tela.traces.js` (KB gzip) | 180,7 | 180,7 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.traces.p50` (ms) | 33,9 | 32,5 | +4,3 % | 4,2 % / 3,8 % | dentro do ruído |
| telas | `tela.training.js` (KB gzip) | 200,9 | 200,9 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.training.p50` (ms) | 46,4 | 43,9 | +5,5 % | 5,4 % / 3,2 % | dentro do ruído |
