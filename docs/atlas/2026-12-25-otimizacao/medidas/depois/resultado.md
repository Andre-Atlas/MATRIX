# Medição `depois`

Apple M5 Pro, 15 CPUs, 24 GB, Python 3.14.9, Node v22.24.0. Bancos: compose. Escala 1. 5 rodada(s). Commit `dd42f8a`. Carga da máquina no começo: 1,1.

Ruído é a faixa entre a menor e a maior rodada, em relação à mediana.

| Fluxo | Métrica | Mediana | Menor | Maior | Ruído |
|---|---|---:|---:|---:|---:|
| memória | `api.partida.s` (s) | 1,1 | 1,1 | 1,2 | 14,1 % |
| gravação | `gravacao.otlp.spans_por_s` (spans/s) | 17 872 | 16 997 | 18 555 | 8,7 % |
| gravação | `gravacao.metricas.pontos_por_s` (pontos/s) | 13 962 | 13 701 | 14 213 | 3,7 % |
| gravação | `gravacao.dataset.ms_por_item` (ms) | 4,4 | 3,7 | 4,7 | 22,6 % |
| leituras | `leitura.auth-me.p50` (ms) | 3,3 | 2,6 | 4,3 | 52,7 % |
| leituras | `leitura.auth-me.p95` (ms) | 3,5 | 2,9 | 5,2 | 65,1 % |
| leituras | `leitura.visao-geral.p50` (ms) | 22,9 | 21,9 | 23,2 | 5,9 % |
| leituras | `leitura.visao-geral.p95` (ms) | 24,5 | 22,9 | 24,9 | 8,0 % |
| leituras | `leitura.traces.p50` (ms) | 27,2 | 26,2 | 27,9 | 6,5 % |
| leituras | `leitura.traces.p95` (ms) | 29,0 | 28,3 | 29,9 | 5,3 % |
| leituras | `leitura.traces-24h.p50` (ms) | 26,4 | 26,2 | 26,7 | 1,9 % |
| leituras | `leitura.traces-24h.p95` (ms) | 28,0 | 27,5 | 29,5 | 7,0 % |
| leituras | `leitura.trace.p50` (ms) | 7,8 | 6,2 | 8,0 | 24,1 % |
| leituras | `leitura.trace.p95` (ms) | 8,5 | 8,3 | 8,7 | 4,3 % |
| leituras | `leitura.sessoes.p50` (ms) | 18,1 | 17,9 | 18,4 | 2,9 % |
| leituras | `leitura.sessoes.p95` (ms) | 19,3 | 18,8 | 21,0 | 11,5 % |
| leituras | `leitura.sessao.p50` (ms) | 25,9 | 25,9 | 26,3 | 1,5 % |
| leituras | `leitura.sessao.p95` (ms) | 27,6 | 27,1 | 29,5 | 9,0 % |
| leituras | `leitura.runs.p50` (ms) | 13,1 | 12,8 | 13,7 | 6,7 % |
| leituras | `leitura.runs.p95` (ms) | 15,1 | 14,7 | 15,3 | 3,8 % |
| leituras | `leitura.run.p50` (ms) | 6,0 | 5,8 | 6,4 | 10,1 % |
| leituras | `leitura.run.p95` (ms) | 7,2 | 6,8 | 7,8 | 12,9 % |
| leituras | `leitura.run-metricas.p50` (ms) | 11,8 | 11,4 | 11,9 | 4,0 % |
| leituras | `leitura.run-metricas.p95` (ms) | 14,2 | 12,3 | 16,4 | 28,9 % |
| leituras | `leitura.datasets.p50` (ms) | 2,1 | 2,0 | 2,7 | 34,2 % |
| leituras | `leitura.datasets.p95` (ms) | 2,6 | 2,3 | 3,2 | 31,4 % |
| leituras | `leitura.dataset.p50` (ms) | 4,1 | 3,6 | 5,5 | 46,0 % |
| leituras | `leitura.dataset.p95` (ms) | 5,6 | 4,3 | 6,6 | 40,7 % |
| leituras | `leitura.experimentos.p50` (ms) | 2,2 | 1,9 | 2,8 | 41,2 % |
| leituras | `leitura.experimentos.p95` (ms) | 2,4 | 2,1 | 3,3 | 48,7 % |
| leituras | `leitura.prompts.p50` (ms) | 2,6 | 2,2 | 3,4 | 45,0 % |
| leituras | `leitura.prompts.p95` (ms) | 3,3 | 2,6 | 3,9 | 39,0 % |
| leituras | `leitura.gateway-stats.p50` (ms) | 1,2 | 1,1 | 1,2 | 11,4 % |
| leituras | `leitura.gateway-stats.p95` (ms) | 1,4 | 1,2 | 1,9 | 45,9 % |
| leituras | `leitura.gateway-logs.p50` (ms) | 2,2 | 2,0 | 2,6 | 26,3 % |
| leituras | `leitura.gateway-logs.p95` (ms) | 2,9 | 2,1 | 3,3 | 39,4 % |
| leituras | `leitura.gateway-provedores.p50` (ms) | 2,8 | 2,4 | 3,4 | 35,7 % |
| leituras | `leitura.gateway-provedores.p95` (ms) | 3,6 | 2,5 | 3,9 | 39,7 % |
| leituras | `leitura.anotacoes.p50` (ms) | 2,9 | 2,1 | 3,4 | 43,3 % |
| leituras | `leitura.anotacoes.p95` (ms) | 3,5 | 2,3 | 4,3 | 59,0 % |
| leituras | `leitura.alertas.p50` (ms) | 3,1 | 2,1 | 4,1 | 63,7 % |
| leituras | `leitura.alertas.p95` (ms) | 3,7 | 2,2 | 4,4 | 57,9 % |
| leituras | `leitura.drift.p50` (ms) | 3,9 | 2,6 | 4,1 | 38,5 % |
| leituras | `leitura.drift.p95` (ms) | 4,6 | 2,8 | 5,5 | 58,0 % |
| leituras | `leitura.modelos.p50` (ms) | 2,4 | 2,2 | 2,5 | 11,5 % |
| leituras | `leitura.modelos.p95` (ms) | 2,7 | 2,4 | 2,7 | 11,6 % |
| telas | `tela.overview.p50` (ms) | 21,0 | 20,6 | 21,2 | 2,9 % |
| telas | `tela.overview.js` (KB gzip) | 180,1 | 180,1 | 180,1 | 0 % |
| telas | `tela.traces.p50` (ms) | 34,6 | 33,6 | 34,9 | 3,5 % |
| telas | `tela.traces.js` (KB gzip) | 180,7 | 180,7 | 180,7 | 0 % |
| telas | `tela.trace.p50` (ms) | 10,9 | 10,7 | 11,2 | 4,7 % |
| telas | `tela.trace.js` (KB gzip) | 198,9 | 198,9 | 198,9 | 0 % |
| telas | `tela.sessions.p50` (ms) | 23,1 | 22,7 | 23,2 | 2,1 % |
| telas | `tela.sessions.js` (KB gzip) | 180,7 | 180,7 | 180,7 | 0 % |
| telas | `tela.session.p50` (ms) | 28,9 | 28,5 | 29,2 | 2,2 % |
| telas | `tela.session.js` (KB gzip) | 181,3 | 181,3 | 181,3 | 0 % |
| telas | `tela.prompts.p50` (ms) | 6,6 | 6,4 | 6,7 | 4,3 % |
| telas | `tela.prompts.js` (KB gzip) | 180,7 | 180,7 | 180,7 | 0 % |
| telas | `tela.playground.p50` (ms) | 7,0 | 6,8 | 7,1 | 3,8 % |
| telas | `tela.playground.js` (KB gzip) | 190,0 | 190,0 | 190,0 | 0 % |
| telas | `tela.datasets.p50` (ms) | 6,3 | 6,2 | 6,4 | 3,5 % |
| telas | `tela.datasets.js` (KB gzip) | 184,5 | 184,5 | 184,5 | 0 % |
| telas | `tela.dataset.p50` (ms) | 12,1 | 12,1 | 12,6 | 4,1 % |
| telas | `tela.dataset.js` (KB gzip) | 205,1 | 205,1 | 205,1 | 0 % |
| telas | `tela.data-sets.p50` (ms) | 6,1 | 5,9 | 6,1 | 3,6 % |
| telas | `tela.data-sets.js` (KB gzip) | 191,2 | 191,2 | 191,2 | 0 % |
| telas | `tela.experiments.p50` (ms) | 6,6 | 6,5 | 6,7 | 3,1 % |
| telas | `tela.experiments.js` (KB gzip) | 181,3 | 181,3 | 181,3 | 0 % |
| telas | `tela.blind.p50` (ms) | 6,4 | 6,3 | 6,7 | 5,4 % |
| telas | `tela.blind.js` (KB gzip) | 185,5 | 185,5 | 185,5 | 0 % |
| telas | `tela.judge.p50` (ms) | 6,6 | 6,5 | 6,7 | 3,1 % |
| telas | `tela.judge.js` (KB gzip) | 185,1 | 185,1 | 185,1 | 0 % |
| telas | `tela.runs.p50` (ms) | 16,0 | 15,8 | 16,3 | 3,1 % |
| telas | `tela.runs.js` (KB gzip) | 188,0 | 188,0 | 188,0 | 0 % |
| telas | `tela.run.p50` (ms) | 13,7 | 13,3 | 13,8 | 3,4 % |
| telas | `tela.run.js` (KB gzip) | 196,6 | 196,6 | 196,6 | 0 % |
| telas | `tela.sweeps.p50` (ms) | 6,1 | 6,0 | 6,2 | 4,0 % |
| telas | `tela.sweeps.js` (KB gzip) | 197,3 | 197,3 | 197,3 | 0 % |
| telas | `tela.training.p50` (ms) | 46,0 | 45,8 | 46,4 | 1,4 % |
| telas | `tela.training.js` (KB gzip) | 200,9 | 200,9 | 200,9 | 0 % |
| telas | `tela.models.p50` (ms) | 6,7 | 6,5 | 6,8 | 4,4 % |
| telas | `tela.models.js` (KB gzip) | 212,0 | 212,0 | 212,0 | 0 % |
| telas | `tela.lineage.p50` (ms) | 5,7 | 5,6 | 5,9 | 5,8 % |
| telas | `tela.lineage.js` (KB gzip) | 192,4 | 192,4 | 192,4 | 0 % |
| telas | `tela.benchmarks.p50` (ms) | 8,8 | 8,6 | 9,1 | 5,9 % |
| telas | `tela.benchmarks.js` (KB gzip) | 201,1 | 201,1 | 201,1 | 0 % |
| telas | `tela.sandboxes.p50` (ms) | 6,0 | 6,0 | 6,1 | 2,2 % |
| telas | `tela.sandboxes.js` (KB gzip) | 200,0 | 200,0 | 200,0 | 0 % |
| telas | `tela.drift.p50` (ms) | 6,6 | 6,5 | 6,6 | 1,9 % |
| telas | `tela.drift.js` (KB gzip) | 184,3 | 184,3 | 184,3 | 0 % |
| telas | `tela.safety.p50` (ms) | 6,5 | 6,4 | 6,7 | 4,2 % |
| telas | `tela.safety.js` (KB gzip) | 200,4 | 200,4 | 200,4 | 0 % |
| telas | `tela.gateway.p50` (ms) | 8,7 | 8,6 | 10,7 | 24,3 % |
| telas | `tela.gateway.js` (KB gzip) | 203,9 | 203,9 | 203,9 | 0 % |
| telas | `tela.annotations.p50` (ms) | 5,9 | 5,8 | 5,9 | 2,5 % |
| telas | `tela.annotations.js` (KB gzip) | 180,7 | 180,7 | 180,7 | 0 % |
| telas | `tela.alerts.p50` (ms) | 6,9 | 6,8 | 7,1 | 4,3 % |
| telas | `tela.alerts.js` (KB gzip) | 180,7 | 180,7 | 180,7 | 0 % |
| telas | `tela.settings.p50` (ms) | 8,2 | 8,1 | 8,6 | 5,1 % |
| telas | `tela.settings.js` (KB gzip) | 185,1 | 185,1 | 185,1 | 0 % |
| navegador | `navegador.overview.fcp` (ms) | 60,0 | 52,0 | 68,0 | 26,7 % |
| navegador | `navegador.overview.lcp` (ms) | 60,0 | 52,0 | 68,0 | 26,7 % |
| navegador | `navegador.overview.script` (ms) | 0,774 | 0,421 | 3,6 | 407,2 % |
| navegador | `navegador.overview.layout` (ms) | 0,59 | 0,417 | 1,7 | 221,2 % |
| navegador | `navegador.overview.cls` (índice) | 0 | 0 | 0 | 0 % |
| navegador | `navegador.overview.dom` (nós) | 154,0 | 154,0 | 154,0 | 0 % |
| navegador | `navegador.traces.fcp` (ms) | 100,0 | 100,0 | 108,0 | 8,0 % |
| navegador | `navegador.traces.lcp` (ms) | 100,0 | 100,0 | 108,0 | 8,0 % |
| navegador | `navegador.traces.script` (ms) | 0,502 | 0,172 | 7,3 | 1 422 % |
| navegador | `navegador.traces.layout` (ms) | 6,2 | 4,9 | 6,7 | 28,2 % |
| navegador | `navegador.traces.cls` (índice) | 0 | 0 | 0 | 0 % |
| navegador | `navegador.traces.dom` (nós) | 1 285 | 1 285 | 1 285 | 0 % |
| navegador | `navegador.trace.fcp` (ms) | 56,0 | 52,0 | 56,0 | 7,1 % |
| navegador | `navegador.trace.lcp` (ms) | 56,0 | 52,0 | 56,0 | 7,1 % |
| navegador | `navegador.trace.script` (ms) | 5,1 | 4,2 | 5,2 | 20,0 % |
| navegador | `navegador.trace.layout` (ms) | 2,1 | 0,233 | 2,9 | 124,5 % |
| navegador | `navegador.trace.cls` (índice) | 0 | 0 | 0 | 0 % |
| navegador | `navegador.trace.dom` (nós) | 274,0 | 274,0 | 274,0 | 0 % |
| navegador | `navegador.experiments.fcp` (ms) | 44,0 | 40,0 | 48,0 | 18,2 % |
| navegador | `navegador.experiments.lcp` (ms) | 44,0 | 40,0 | 48,0 | 18,2 % |
| navegador | `navegador.experiments.script` (ms) | 3,8 | 0,078 | 3,9 | 99,4 % |
| navegador | `navegador.experiments.layout` (ms) | 1,2 | 0,33 | 1,4 | 90,4 % |
| navegador | `navegador.experiments.cls` (índice) | 0 | 0 | 0 | 0 % |
| navegador | `navegador.experiments.dom` (nós) | 94,0 | 94,0 | 94,0 | 0 % |
| navegador | `navegador.dataset.fcp` (ms) | 68,0 | 64,0 | 76,0 | 17,6 % |
| navegador | `navegador.dataset.lcp` (ms) | 68,0 | 64,0 | 76,0 | 17,6 % |
| navegador | `navegador.dataset.script` (ms) | 5,7 | 5,5 | 6,0 | 8,8 % |
| navegador | `navegador.dataset.layout` (ms) | 4,7 | 0,334 | 8,5 | 172,4 % |
| navegador | `navegador.dataset.cls` (índice) | 0 | 0 | 0 | 0 % |
| navegador | `navegador.dataset.dom` (nós) | 2 187 | 2 187 | 2 187 | 0 % |
| navegador | `navegador.run.fcp` (ms) | 56,0 | 52,0 | 60,0 | 14,3 % |
| navegador | `navegador.run.lcp` (ms) | 56,0 | 52,0 | 60,0 | 14,3 % |
| navegador | `navegador.run.script` (ms) | 0,185 | 0,119 | 4,3 | 2 271 % |
| navegador | `navegador.run.layout` (ms) | 0,515 | 0,133 | 1,8 | 330,1 % |
| navegador | `navegador.run.cls` (índice) | 0 | 0 | 0 | 0 % |
| navegador | `navegador.run.dom` (nós) | 175,0 | 175,0 | 175,0 | 0 % |
| navegador | `navegador.training.fcp` (ms) | 112,0 | 108,0 | 124,0 | 14,3 % |
| navegador | `navegador.training.lcp` (ms) | 112,0 | 108,0 | 124,0 | 14,3 % |
| navegador | `navegador.training.script` (ms) | 0,208 | 0,094 | 5,7 | 2 714 % |
| navegador | `navegador.training.layout` (ms) | 4,3 | 2,9 | 4,5 | 36,1 % |
| navegador | `navegador.training.cls` (índice) | 0 | 0 | 0 | 0 % |
| navegador | `navegador.training.dom` (nós) | 877,0 | 877,0 | 877,0 | 0 % |
| navegador | `navegador.models.fcp` (ms) | 48,0 | 40,0 | 52,0 | 25,0 % |
| navegador | `navegador.models.lcp` (ms) | 48,0 | 40,0 | 52,0 | 25,0 % |
| navegador | `navegador.models.script` (ms) | 4,0 | 3,4 | 4,4 | 23,7 % |
| navegador | `navegador.models.layout` (ms) | 0,534 | 0,253 | 1,5 | 239,5 % |
| navegador | `navegador.models.cls` (índice) | 0 | 0 | 0 | 0 % |
| navegador | `navegador.models.dom` (nós) | 134,0 | 134,0 | 134,0 | 0 % |
| navegador | `navegador.gateway.fcp` (ms) | 52,0 | 48,0 | 52,0 | 7,7 % |
| navegador | `navegador.gateway.lcp` (ms) | 52,0 | 48,0 | 52,0 | 7,7 % |
| navegador | `navegador.gateway.script` (ms) | 6,1 | 5,8 | 6,2 | 6,1 % |
| navegador | `navegador.gateway.layout` (ms) | 4,3 | 1,4 | 4,5 | 70,7 % |
| navegador | `navegador.gateway.cls` (índice) | 0 | 0 | 0 | 0 % |
| navegador | `navegador.gateway.dom` (nós) | 561,0 | 561,0 | 561,0 | 0 % |
| navegador | `navegador.lineage.fcp` (ms) | 44,0 | 44,0 | 48,0 | 9,1 % |
| navegador | `navegador.lineage.lcp` (ms) | 44,0 | 44,0 | 48,0 | 9,1 % |
| navegador | `navegador.lineage.script` (ms) | 4,0 | 0,031 | 4,1 | 102,9 % |
| navegador | `navegador.lineage.layout` (ms) | 0,494 | 0,107 | 1,7 | 321,7 % |
| navegador | `navegador.lineage.cls` (índice) | 0 | 0 | 0 | 0 % |
| navegador | `navegador.lineage.dom` (nós) | 110,0 | 110,0 | 110,0 | 0 % |
| memória | `memoria.web_mb` (MB) | 275,5 | 199,7 | 279,3 | 28,9 % |
| worker | `worker.drift.ms` (ms) | 23,5 | 22,2 | 26,1 | 16,8 % |
| worker | `worker.experimento.ms` (ms) | 10,7 | 10,4 | 15,5 | 47,8 % |
| worker | `worker.fila.s` (s) | 0,183 | 0,179 | 0,189 | 5,4 % |
| worker | `worker.espera_para_comecar.media` (ms) | 23,9 | 21,1 | 28,8 | 32,2 % |
| memória | `memoria.worker_mb` (MB) | 151,8 | 151,3 | 154,1 | 1,8 % |
| SDK | `sdk.python.span_llm_us` (µs) | 12,2 | 12,2 | 12,3 | 1,5 % |
| SDK | `sdk.python.span_vazio_us` (µs) | 8,9 | 8,8 | 9,0 | 2,1 % |
| SDK | `sdk.python.metrica_us` (µs) | 0,308 | 0,3 | 0,312 | 3,8 % |
| SDK | `sdk.typescript.span_llm_us` (µs) | 1,3 | 1,3 | 1,4 | 2,7 % |
| carga | `carga.chat-miss.c1.rps` (req/s) | 328,7 | 322,8 | 332,3 | 2,9 % |
| carga | `carga.chat-miss.c1.p50` (ms) | 2,8 | 2,8 | 2,9 | 2,1 % |
| carga | `carga.chat-miss.c1.p99` (ms) | 10,9 | 10,7 | 11,2 | 4,5 % |
| carga | `carga.chat-miss.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-miss.c16.rps` (req/s) | 553,7 | 533,3 | 576,6 | 7,8 % |
| carga | `carga.chat-miss.c16.p50` (ms) | 14,2 | 13,8 | 15,9 | 15,4 % |
| carga | `carga.chat-miss.c16.p99` (ms) | 145,2 | 138,3 | 152,3 | 9,7 % |
| carga | `carga.chat-miss.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-miss.c64.rps` (req/s) | 177,1 | 159,5 | 193,4 | 19,1 % |
| carga | `carga.chat-miss.c64.p50` (ms) | 261,2 | 231,3 | 275,2 | 16,8 % |
| carga | `carga.chat-miss.c64.p99` (ms) | 1 691 | 1 667 | 1 825 | 9,4 % |
| carga | `carga.chat-miss.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c1.rps` (req/s) | 316,7 | 308,0 | 320,4 | 3,9 % |
| carga | `carga.chat-hit.c1.p50` (ms) | 2,9 | 2,9 | 3,0 | 2,8 % |
| carga | `carga.chat-hit.c1.p99` (ms) | 10,0 | 9,7 | 10,5 | 8,6 % |
| carga | `carga.chat-hit.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c16.rps` (req/s) | 557,4 | 545,0 | 576,3 | 5,6 % |
| carga | `carga.chat-hit.c16.p50` (ms) | 14,1 | 13,3 | 14,2 | 7,0 % |
| carga | `carga.chat-hit.c16.p99` (ms) | 148,3 | 146,7 | 154,9 | 5,6 % |
| carga | `carga.chat-hit.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c64.rps` (req/s) | 196,6 | 170,7 | 286,9 | 59,1 % |
| carga | `carga.chat-hit.c64.p50` (ms) | 195,9 | 120,4 | 252,0 | 67,2 % |
| carga | `carga.chat-hit.c64.p99` (ms) | 1 559 | 1 444 | 1 776 | 21,3 % |
| carga | `carga.chat-hit.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c1.rps` (req/s) | 335,2 | 332,0 | 336,7 | 1,4 % |
| carga | `carga.stream.c1.p50` (ms) | 2,8 | 2,8 | 2,9 | 1,8 % |
| carga | `carga.stream.c1.p99` (ms) | 11,4 | 10,9 | 11,9 | 8,4 % |
| carga | `carga.stream.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c16.rps` (req/s) | 555,0 | 545,6 | 567,5 | 3,9 % |
| carga | `carga.stream.c16.p50` (ms) | 17,2 | 16,9 | 17,4 | 2,9 % |
| carga | `carga.stream.c16.p99` (ms) | 141,4 | 139,7 | 148,8 | 6,5 % |
| carga | `carga.stream.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c64.rps` (req/s) | 173,1 | 170,0 | 195,5 | 14,7 % |
| carga | `carga.stream.c64.p50` (ms) | 233,1 | 218,9 | 244,9 | 11,1 % |
| carga | `carga.stream.c64.p99` (ms) | 1 787 | 1 489 | 1 900 | 23,0 % |
| carga | `carga.stream.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c1.rps` (req/s) | 60,0 | 59,7 | 60,7 | 1,7 % |
| carga | `carga.otlp.c1.p50` (ms) | 16,2 | 16,0 | 16,2 | 1,5 % |
| carga | `carga.otlp.c1.p99` (ms) | 20,2 | 19,1 | 22,2 | 15,5 % |
| carga | `carga.otlp.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c16.rps` (req/s) | 234,2 | 229,7 | 235,0 | 2,3 % |
| carga | `carga.otlp.c16.p50` (ms) | 67,9 | 67,0 | 69,0 | 2,9 % |
| carga | `carga.otlp.c16.p99` (ms) | 87,8 | 85,7 | 127,0 | 47,1 % |
| carga | `carga.otlp.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c64.rps` (req/s) | 134,1 | 132,4 | 137,0 | 3,4 % |
| carga | `carga.otlp.c64.p50` (ms) | 331,8 | 320,0 | 344,1 | 7,3 % |
| carga | `carga.otlp.c64.p99` (ms) | 2 040 | 1 860 | 2 179 | 15,7 % |
| carga | `carga.otlp.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| memória | `memoria.api_mb` (MB) | 266,6 | 266,0 | 269,5 | 1,3 % |

## O que cada tela pede à API (passada de perfil)

| Tela | Chamadas | Tempo somado na API (ms) | Comandos SQL | HTML (KB) |
|---|---:|---:|---:|---:|
| training | 9,0 | 95,7 | 18,0 | 389,6 |
| run | 5,0 | 50,5 | 18,0 | 37,1 |
| gateway | 5,0 | 20,4 | 8,0 | 67,0 |
| dataset | 4,0 | 24,4 | 12,0 | 322,8 |
| benchmarks | 4,0 | 20,3 | 6,0 | 30,9 |
| alerts | 4,0 | 16,1 | 8,0 | 21,2 |
| playground | 3,0 | 11,5 | 6,0 | 23,3 |
| experiments | 3,0 | 10,8 | 6,0 | 21,3 |
| blind | 3,0 | 10,7 | 6,0 | 22,9 |
| judge | 3,0 | 10,9 | 6,0 | 21,1 |
| models | 3,0 | 11,0 | 6,0 | 22,8 |
| drift | 3,0 | 11,3 | 7,0 | 21,3 |
| safety | 3,0 | 9,7 | 6,0 | 25,3 |
| overview | 2,0 | 20,8 | 3,0 | 31,2 |
| traces | 2,0 | 30,6 | 4,0 | 295,1 |
| trace | 2,0 | 9,4 | 4,0 | 58,1 |
| sessions | 2,0 | 21,3 | 3,0 | 154,7 |
| session | 2,0 | 28,6 | 4,0 | 120,3 |
| prompts | 2,0 | 6,6 | 5,0 | 21,7 |
| datasets | 2,0 | 6,4 | 4,0 | 24,7 |
| data-sets | 2,0 | 6,7 | 5,0 | 19,4 |
| runs | 2,0 | 15,2 | 4,0 | 124,8 |
| sweeps | 2,0 | 6,5 | 4,0 | 24,7 |
| sandboxes | 2,0 | 7,4 | 4,0 | 22,7 |
| annotations | 2,0 | 5,9 | 4,0 | 21,0 |
| settings | 2,0 | 5,5 | 4,0 | 26,9 |
| lineage | 1,0 | 3,2 | 2,0 | 20,5 |

## Banco por rota (passada de perfil)

| Rota | Tempo (ms) | SQL | SQL (ms) | ClickHouse | ClickHouse (ms) | Resposta (KB) |
|---|---:|---:|---:|---:|---:|---:|
| traces | 26,7 | 2,0 | 1,3 | 1,0 | 21,2 | 49,2 |
| traces-24h | 25,9 | 2,0 | 1,3 | 1,0 | 20,4 | 49,2 |
| sessao | 25,8 | 2,0 | 1,2 | 1,0 | 9,6 | 20,8 |
| visao-geral | 23,1 | 1,0 | 0,46 | 1,0 | 15,6 | 0,347 |
| sessoes | 17,7 | 1,0 | 0,41 | 1,0 | 15,0 | 8,6 |
| runs | 12,9 | 2,0 | 0,98 | 1,0 | 7,5 | 19,4 |
| run-metricas | 11,7 | 2,0 | 0,77 | 1,0 | 6,5 | 52,3 |
| run | 7,2 | 2,0 | 1,1 | 1,0 | 3,4 | 0,479 |
| trace | 6,5 | 2,0 | 0,91 | 1,0 | 3,1 | 15,8 |
| dataset | 4,0 | 4,0 | 1,4 | 0 | 0 | 61,4 |
| auth-me | 3,5 | 2,0 | 1,3 | 0 | 0 | 0,273 |
| modelos | 2,6 | 2,0 | 0,78 | 0 | 0 | 0,0303 |
| prompts | 2,5 | 3,0 | 1,0 | 0 | 0 | 0,102 |
| drift | 2,5 | 3,0 | 1,0 | 0 | 0 | 0,043 |
| gateway-provedores | 2,3 | 2,0 | 0,87 | 0 | 0 | 2,1 |
| experimentos | 2,0 | 2,0 | 0,74 | 0 | 0 | 0,0117 |
| datasets | 2,0 | 2,0 | 0,75 | 0 | 0 | 0,297 |
| gateway-logs | 1,9 | 2,0 | 0,85 | 0 | 0 | 0,0205 |
| alertas | 1,9 | 2,0 | 0,82 | 0 | 0 | 0,0303 |
| anotacoes | 1,8 | 2,0 | 0,75 | 0 | 0 | 0,0303 |
| gateway-stats | 1,1 | 1,1 | 0,33 | 0 | 0 | 1,6 |

## Comandos que mais pesam (passada de perfil)

| Fase | Banco | Vezes | Total (ms) | Maior (ms) | Comando |
|---|---|---:|---:|---:|---|
| carga-otlp | clickhouse | 3 432 | 138 530 | 105,6 | `INSERT 'matrix_perf'.'spans'` |
| carga-chat-miss | sql | 9 053 | 9 897 | 54,6 | `INSERT INTO gateway_requests (id, project_id, ts, route, model, provider, status, latency_ms, input_tokens, output_tokens, cost_usd, cache_hit, simulated, error_sanitized, ttft_ms,` |
| carga-otlp | sql | 3 432 | 9 759 | 23,3 | `SELECT rules.id, rules.project_id, rules.name, rules.enabled, rules.condition, rules.actions, rules.dataset_id, rules.webhook, rules.created_at FROM rules WHERE rules.project_id = ` |
| carga-stream | sql | 9 099 | 9 518 | 10,2 | `INSERT INTO gateway_requests (id, project_id, ts, route, model, provider, status, latency_ms, input_tokens, output_tokens, cost_usd, cache_hit, simulated, error_sanitized, ttft_ms,` |
| carga-chat-hit | sql | 9 642 | 9 006 | 54,5 | `INSERT INTO gateway_requests (id, project_id, ts, route, model, provider, status, latency_ms, input_tokens, output_tokens, cost_usd, cache_hit, simulated, error_sanitized, ttft_ms,` |
| carga-chat-miss | sql | 9 053 | 8 628 | 53,4 | `SELECT api_keys.id, api_keys.project_id, api_keys.prefix, api_keys.key_hash, api_keys.created_at, api_keys.last_used_at, api_keys.revoked_at, api_keys.name, api_keys.scopes, api_ke` |
| carga-chat-miss | sql | 9 053 | 8 479 | 54,7 | `INSERT INTO gateway_rate_windows (project_id, scope, window_start, request_count, token_count) VALUES (…) ON CONFLICT (project_id, scope, window_start) DO UPDATE SET request_count ` |
| carga-stream | sql | 9 099 | 8 373 | 8,5 | `SELECT api_keys.id, api_keys.project_id, api_keys.prefix, api_keys.key_hash, api_keys.created_at, api_keys.last_used_at, api_keys.revoked_at, api_keys.name, api_keys.scopes, api_ke` |
| carga-stream | sql | 9 099 | 8 253 | 51,1 | `INSERT INTO gateway_rate_windows (project_id, scope, window_start, request_count, token_count) VALUES (…) ON CONFLICT (project_id, scope, window_start) DO UPDATE SET request_count ` |
| carga-chat-miss | sql | 9 053 | 7 794 | 57,0 | `UPDATE gateway_rate_windows SET token_count=CASE WHEN (gateway_rate_windows.token_count + %(delta)s::BIGINT < %(param_1)s::BIGINT) THEN %(param_2)s::INTEGER ELSE gateway_rate_windo` |
| carga-stream | sql | 9 099 | 7 590 | 7,6 | `UPDATE gateway_rate_windows SET token_count=CASE WHEN (gateway_rate_windows.token_count + %(delta)s::BIGINT < %(param_1)s::BIGINT) THEN %(param_2)s::INTEGER ELSE gateway_rate_windo` |
| carga-chat-hit | sql | 9 642 | 7 434 | 53,9 | `SELECT api_keys.id, api_keys.project_id, api_keys.prefix, api_keys.key_hash, api_keys.created_at, api_keys.last_used_at, api_keys.revoked_at, api_keys.name, api_keys.scopes, api_ke` |
| carga-chat-hit | sql | 9 642 | 7 309 | 55,1 | `INSERT INTO gateway_rate_windows (project_id, scope, window_start, request_count, token_count) VALUES (…) ON CONFLICT (project_id, scope, window_start) DO UPDATE SET request_count ` |
| carga-chat-hit | sql | 9 642 | 6 659 | 9,0 | `UPDATE gateway_rate_windows SET token_count=CASE WHEN (gateway_rate_windows.token_count + %(delta)s::BIGINT < %(param_1)s::BIGINT) THEN %(param_2)s::INTEGER ELSE gateway_rate_windo` |
| carga-otlp | sql | 3 431 | 4 717 | 54,1 | `SELECT api_keys.id, api_keys.project_id, api_keys.prefix, api_keys.key_hash, api_keys.created_at, api_keys.last_used_at, api_keys.revoked_at, api_keys.name, api_keys.scopes, api_ke` |
| leituras | clickhouse | 96,0 | 2 000 | 22,5 | `SELECT trace_id, toUnixTimestamp64Micro(min(start_time)) AS ts, toUnixTimestamp64Micro(max(end_time)) AS te, count() AS span_count, sumIf(input_tokens, kind IN ('EMBEDDING', 'LLM')` |
| gravacao | clickhouse | 160,0 | 1 712 | 16,1 | `INSERT 'matrix_perf'.'run_metrics'` |
| gravacao | clickhouse | 40,0 | 833,2 | 185,0 | `INSERT 'matrix_perf'.'spans'` |
| leituras | clickhouse | 64,0 | 788,9 | 17,3 | `SELECT sid, argMinIf(uid, tuple(ts, trace_id), uid != '') AS user_id, count() AS trace_count, min(ts) AS first_seen, max(te) AS last_seen, sum(cost) AS total_cost FROM ( SELECT tra` |
| leituras | clickhouse | 32,0 | 646,3 | 30,5 | `SELECT model, count() AS calls, sum(cost_usd) AS model_cost FROM ( SELECT project_id, trace_id, span_id, parent_span_id, name, kind, start_time, end_time, status, model, input_toke` |
| carga-chat-hit | clickhouse | 83,0 | 568,3 | 13,4 | `INSERT 'matrix_perf'.'spans'` |
| carga-stream | clickhouse | 81,0 | 562,8 | 14,0 | `INSERT 'matrix_perf'.'spans'` |
| carga-chat-miss | clickhouse | 83,0 | 549,5 | 16,1 | `INSERT 'matrix_perf'.'spans'` |
| leituras | clickhouse | 32,0 | 499,8 | 21,9 | `SELECT count() AS trace_count, avg(has_error) AS error_rate, quantileExactInclusive(0.5)((te - ts) / 1000) AS p50, quantileExactInclusive(0.95)((te - ts) / 1000) AS p95, sum(cost) ` |
| leituras | clickhouse | 64,0 | 347,4 | 10,1 | `SELECT run_id, key, argMax(value, tuple(step, version)) AS v FROM 'matrix_perf'.'run_metrics' WHERE project_id = {project_id:String} AND run_id IN {run_ids:Array(String)} AND NOT s` |

## Funções no topo: API · gravação

| Função | No topo | Em qualquer ponto |
|---|---:|---:|
| `socket.py:SocketIO.readinto` | 45,8 % | 45,8 % |
| `psycopg/connection.py:Connection.wait` | 10,8 % | 16,6 % |
| `http/client.py:HTTPConnection.send` | 3,9 % | 3,9 % |
| `psycopg/_cursor_base.py:BaseCursor._send_query_prepared` | 2,3 % | 2,3 % |
| `psycopg/_connection_base.py:BaseConnection._exec_command` | 2,0 % | 2,0 % |
| `json/encoder.py:JSONEncoder.iterencode` | 1,9 % | 1,9 % |
| `json/encoder.py:JSONEncoder.__init__` | 1,4 % | 1,4 % |
| `<string>:__create_fn__.__init__` | 1,3 % | 1,3 % |
| `<frozen importlib._bootstrap>:ModuleSpec.parent` | 1,1 % | 1,1 % |
| `urllib3/util/wait.py:poll_wait_for_socket.do_poll` | 1,1 % | 1,1 % |
| `pydantic/main.py:BaseModel.__init__` | 1,0 % | 1,5 % |
| `<frozen importlib._bootstrap_external>:FileLoader.get_data` | 1,0 % | 1,0 % |

## Funções no topo: API · leituras

| Função | No topo | Em qualquer ponto |
|---|---:|---:|
| `socket.py:SocketIO.readinto` | 65,1 % | 65,1 % |
| `psycopg/connection.py:Connection.wait` | 10,1 % | 13,1 % |
| `threading.py:Condition.wait` | 8,2 % | 8,2 % |
| `http/client.py:HTTPConnection.send` | 2,0 % | 2,0 % |
| `psycopg/_connection_base.py:BaseConnection._exec_command` | 1,6 % | 1,6 % |
| `urllib3/util/wait.py:poll_wait_for_socket.do_poll` | 0,74 % | 0,74 % |
| `clickhouse_connect/driver/httputil.py:ResponseSource.__init__.zstd_decompress` | 0,66 % | 0,66 % |
| `clickhouse_connect/driver/query.py:QueryContext.is_command` | 0,57 % | 0,57 % |
| `uuid.py:uuid4` | 0,57 % | 0,57 % |
| `psycopg/_cursor_base.py:BaseCursor._maybe_prepare_gen` | 0,41 % | 1,3 % |
| `clickhouse_connect/driver/query.py:QueryContext.has_limit` | 0,41 % | 0,41 % |
| `psycopg/_cursor_base.py:BaseCursor._execute_send` | 0,41 % | 0,41 % |

## Funções no topo: API · telas da web

| Função | No topo | Em qualquer ponto |
|---|---:|---:|
| `socket.py:SocketIO.readinto` | 34,3 % | 34,3 % |
| `psycopg/connection.py:Connection.wait` | 32,1 % | 45,9 % |
| `psycopg/_connection_base.py:BaseConnection._exec_command` | 7,3 % | 7,4 % |
| `threading.py:Condition.wait` | 4,2 % | 4,2 % |
| `psycopg/_cursor_base.py:BaseCursor._execute_send` | 3,6 % | 3,6 % |
| `psycopg/_cursor_base.py:BaseCursor._maybe_prepare_gen` | 2,2 % | 6,5 % |
| `matrix_server/api/runs.py:_iso` | 1,3 % | 1,4 % |
| `urllib3/util/wait.py:poll_wait_for_socket.do_poll` | 0,91 % | 0,91 % |
| `matrix_server/runs/store.py:ClickHouseMetricStore.read_series` | 0,73 % | 6,7 % |
| `clickhouse_connect/driver/httputil.py:ResponseSource.__init__.zstd_decompress` | 0,73 % | 0,73 % |
| `selectors.py:KqueueSelector.select` | 0,73 % | 0,73 % |
| `http/client.py:HTTPConnection.send` | 0,54 % | 0,73 % |

## Funções no topo: API · com o worker

| Função | No topo | Em qualquer ponto |
|---|---:|---:|
| `psycopg/connection.py:Connection.wait` | 56,7 % | 73,3 % |
| `psycopg/_cursor_base.py:BaseCursor._execute_send` | 10,0 % | 10,0 % |
| `psycopg/_connection_base.py:BaseConnection._exec_command` | 6,7 % | 6,7 % |
| `sqlalchemy/engine/default.py:DefaultExecutionContext._init_compiled` | 3,3 % | 6,7 % |
| `sqlalchemy/sql/compiler.py:SQLCompiler.visit_insert` | 3,3 % | 6,7 % |
| `fastapi/routing.py:_get_fastapi_scope` | 3,3 % | 3,3 % |
| `sqlalchemy/orm/mapper.py:Mapper._gen_cache_key` | 3,3 % | 3,3 % |
| `sqlalchemy/orm/state.py:InstanceState._commit_all_states` | 3,3 % | 3,3 % |
| `sqlalchemy/sql/compiler.py:SQLCompiler.construct_params` | 3,3 % | 3,3 % |
| `sqlalchemy/sql/crud.py:_create_bind_param` | 3,3 % | 3,3 % |
| `starlette/datastructures.py:QueryParams.__init__` | 3,3 % | 3,3 % |
| `matrix_server/api/drift.py:create_report` | 0 % | 46,7 % |

## Funções no topo: API · gateway sem cache

| Função | No topo | Em qualquer ponto |
|---|---:|---:|
| `psycopg/connection.py:Connection.wait` | 34,7 % | 83,5 % |
| `psycopg/_cursor_base.py:BaseCursor._maybe_prepare_gen` | 32,7 % | 49,1 % |
| `psycopg/_cursor_base.py:BaseCursor._send_query_prepared` | 14,9 % | 14,9 % |
| `random.py:SystemRandom.randbytes` | 2,1 % | 2,1 % |
| `psycopg/_cursor_base.py:BaseCursor._execute_send` | 1,3 % | 1,3 % |
| `socket.py:SocketIO.readinto` | 0,73 % | 0,73 % |
| `psycopg/_connection_base.py:BaseConnection._exec_command` | 0,58 % | 0,58 % |
| `json/encoder.py:JSONEncoder.iterencode` | 0,5 % | 0,5 % |
| `uuid.py:uuid4` | 0,45 % | 0,47 % |
| `matrix_server/safety/evaluator.py:_redact_plain` | 0,35 % | 0,35 % |
| `matrix_server/safety/encoding.py:_replace_leetspeak` | 0,32 % | 1,1 % |
| `matrix_server/safety/encoding.py:_replace_rot13` | 0,29 % | 0,46 % |

## Funções no topo: API · gateway com cache

| Função | No topo | Em qualquer ponto |
|---|---:|---:|
| `psycopg/connection.py:Connection.wait` | 40,3 % | 85,7 % |
| `psycopg/_cursor_base.py:BaseCursor._maybe_prepare_gen` | 29,3 % | 45,5 % |
| `psycopg/_cursor_base.py:BaseCursor._send_query_prepared` | 14,9 % | 14,9 % |
| `random.py:SystemRandom.randbytes` | 2,6 % | 2,6 % |
| `psycopg/_cursor_base.py:BaseCursor._execute_send` | 1,0 % | 1,0 % |
| `socket.py:SocketIO.readinto` | 0,75 % | 0,75 % |
| `psycopg/_connection_base.py:BaseConnection._exec_command` | 0,38 % | 0,4 % |
| `json/encoder.py:JSONEncoder.iterencode` | 0,36 % | 0,36 % |
| `matrix_server/safety/evaluator.py:_redact_plain` | 0,32 % | 0,32 % |
| `psycopg/_cursor_base.py:BaseCursor._send_prepare` | 0,24 % | 0,24 % |
| `http/client.py:HTTPConnection.send` | 0,23 % | 0,23 % |
| `uvicorn/protocols/http/httptools_impl.py:RequestResponseCycle.send` | 0,22 % | 0,26 % |

## Funções no topo: API · gateway em stream

| Função | No topo | Em qualquer ponto |
|---|---:|---:|
| `psycopg/connection.py:Connection.wait` | 35,3 % | 79,5 % |
| `psycopg/_cursor_base.py:BaseCursor._maybe_prepare_gen` | 30,3 % | 44,7 % |
| `psycopg/_cursor_base.py:BaseCursor._send_query_prepared` | 13,3 % | 13,3 % |
| `random.py:SystemRandom.randbytes` | 2,4 % | 2,4 % |
| `psycopg/_cursor_base.py:BaseCursor._execute_send` | 0,96 % | 0,96 % |
| `uuid.py:uuid4` | 0,91 % | 0,92 % |
| `uvicorn/protocols/http/httptools_impl.py:RequestResponseCycle.send` | 0,72 % | 0,72 % |
| `psycopg/_connection_base.py:BaseConnection._exec_command` | 0,61 % | 0,61 % |
| `socket.py:SocketIO.readinto` | 0,56 % | 0,56 % |
| `json/encoder.py:JSONEncoder.iterencode` | 0,52 % | 0,52 % |
| `matrix_server/safety/encoding.py:_common` | 0,37 % | 0,4 % |
| `matrix_server/safety/evaluator.py:_redact_plain` | 0,34 % | 0,34 % |

## Funções no topo: API · ingestão OTLP

| Função | No topo | Em qualquer ponto |
|---|---:|---:|
| `socket.py:SocketIO.readinto` | 73,4 % | 73,4 % |
| `psycopg/_cursor_base.py:BaseCursor._maybe_prepare_gen` | 3,8 % | 5,7 % |
| `http/client.py:HTTPConnection.send` | 3,7 % | 5,2 % |
| `psycopg/connection.py:Connection.wait` | 2,8 % | 7,7 % |
| `psycopg/_cursor_base.py:BaseCursor._send_query_prepared` | 1,7 % | 1,7 % |
| `threading.py:Condition.__enter__` | 1,4 % | 1,4 % |
| `urllib3/util/wait.py:poll_wait_for_socket.do_poll` | 1,3 % | 1,3 % |
| `urllib3/util/connection.py:create_connection` | 0,97 % | 1,5 % |
| `compression/zstd/__init__.py:compress` | 0,67 % | 0,67 % |
| `socket.py:socket._real_close` | 0,64 % | 0,64 % |
| `clickhouse_connect/driver/httputil.py:ResponseSource.__init__.zstd_decompress` | 0,45 % | 0,45 % |
| `urllib3/connection.py:HTTPConnection.getresponse` | 0,39 % | 73,8 % |

## Funções no topo: Worker

| Função | No topo | Em qualquer ponto |
|---|---:|---:|
| `psycopg/connection.py:Connection.wait` | 86,5 % | 88,4 % |
| `<frozen importlib._bootstrap_external>:FileLoader.get_data` | 1,6 % | 1,6 % |
| `<frozen importlib._bootstrap>:_call_with_frames_removed` | 1,5 % | 6,5 % |
| `<frozen importlib._bootstrap_external>:_path_stat` | 1,1 % | 1,1 % |
| `psycopg/_connection_base.py:BaseConnection._exec_command` | 1,0 % | 1,0 % |
| `psycopg/_cursor_base.py:BaseCursor._execute_send` | 0,5 % | 0,5 % |
| `numpy/lib/_function_base_impl.py:_quantile` | 0,4 % | 0,45 % |
| `matrix_server/drift/stats.py:_ks_exact` | 0,4 % | 0,4 % |
| `<string>:<module>` | 0,35 % | 0,35 % |
| `psycopg/_connection_base.py:BaseConnection._connect_gen` | 0,3 % | 0,3 % |
| `psycopg/_cursor_base.py:BaseCursor._maybe_prepare_gen` | 0,25 % | 0,65 % |
| `matrix_server/drift/text.py:readability.<genexpr>` | 0,25 % | 0,25 % |

## Funções no topo: Web (Next.js no servidor)

| Função | No topo | Em qualquer ponto |
|---|---:|---:|
| `(garbage collector)` | 5,0 % | 5,0 % |
| `(program)` | 3,7 % | 3,7 % |
| `node:fs:readFileSync` | 3,4 % | 3,4 % |
| `…xt/dist/compiled/next-server/app-page-turbo.runtime.prod.js:(anônima)` | 2,6 % | 23,2 % |
| `node:internal/process/task_queues:processTicksAndRejections` | 2,3 % | 47,0 % |
| `…xt/dist/compiled/next-server/app-page-turbo.runtime.prod.js:e` | 2,0 % | 5,0 % |
| `node:internal/stream_base_commons:handleWriteReq` | 1,7 % | 1,7 % |
| `next/dist/server/base-server.js:handleRequestImpl` | 1,6 % | 4,7 % |
| `node:zlib:processChunk` | 1,5 % | 1,5 % |
| `…/server/chunks/ssr/[root-of-the-server]__16f1n-44h_53_._.js:(anônima)` | 1,4 % | 4,9 % |
| `node:internal/modules/cjs/loader:wrapSafe` | 1,4 % | 1,4 % |
| `node:internal/stream_base_commons:writevGeneric` | 1,3 % | 1,5 % |

## Funções no topo: Web (navegador)

| Função | No topo | Em qualquer ponto |
|---|---:|---:|
| `(program)` | 74,5 % | 74,5 % |
| `fetch` | 2,9 % | 2,9 % |
| `/_next/static/chunks/1w998bag4a2ul.js:(anônima)` | 1,4 % | 8,0 % |
| `(anônima)` | 1,3 % | 2,5 % |
| `/_next/static/chunks/2-oqhxvqwfls1.js:a` | 1,3 % | 2,0 % |
| `/_next/static/chunks/2-oqhxvqwfls1.js:d` | 1,2 % | 4,1 % |
| `/_next/static/chunks/2-oqhxvqwfls1.js:ao` | 1,1 % | 3,8 % |
| `/_next/static/chunks/2-oqhxvqwfls1.js:(anônima)` | 0,82 % | 3,0 % |
| `get Temporal` | 0,76 % | 0,76 % |
| `/_next/static/chunks/2-oqhxvqwfls1.js:push.Object.defineProperty.value` | 0,75 % | 0,9 % |
| `/_next/static/chunks/2-oqhxvqwfls1.js:t` | 0,72 % | 1,4 % |
| `digest` | 0,55 % | 0,55 % |
