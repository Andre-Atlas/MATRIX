# Medição `antes-bis`

Apple M5 Pro, 15 CPUs, 24 GB, Python 3.14.9, Node v22.24.0. Bancos: compose. Escala 1. 5 rodada(s). Commit `10239ca` com mudanças locais. Carga da máquina no começo: 8,1.

Ruído é a faixa entre a menor e a maior rodada, em relação à mediana.

| Fluxo | Métrica | Mediana | Menor | Maior | Ruído |
|---|---|---:|---:|---:|---:|
| memória | `api.partida.s` (s) | 1,1 | 1,1 | 1,3 | 17,7 % |
| gravação | `gravacao.otlp.spans_por_s` (spans/s) | 7 962 | 6 123 | 8 155 | 25,5 % |
| gravação | `gravacao.metricas.pontos_por_s` (pontos/s) | 3 513 | 2 148 | 3 560 | 40,2 % |
| gravação | `gravacao.dataset.ms_por_item` (ms) | 4,7 | 3,2 | 5,6 | 50,1 % |
| leituras | `leitura.auth-me.p50` (ms) | 3,3 | 2,3 | 3,4 | 32,7 % |
| leituras | `leitura.auth-me.p95` (ms) | 3,7 | 2,5 | 4,0 | 42,0 % |
| leituras | `leitura.visao-geral.p50` (ms) | 37,1 | 36,3 | 38,0 | 4,5 % |
| leituras | `leitura.visao-geral.p95` (ms) | 39,4 | 38,6 | 42,2 | 9,0 % |
| leituras | `leitura.traces.p50` (ms) | 28,8 | 28,4 | 28,9 | 1,7 % |
| leituras | `leitura.traces.p95` (ms) | 33,4 | 31,9 | 34,5 | 7,8 % |
| leituras | `leitura.traces-24h.p50` (ms) | 27,4 | 26,3 | 28,3 | 7,3 % |
| leituras | `leitura.traces-24h.p95` (ms) | 32,9 | 29,9 | 33,9 | 12,2 % |
| leituras | `leitura.trace.p50` (ms) | 7,9 | 7,2 | 8,1 | 11,5 % |
| leituras | `leitura.trace.p95` (ms) | 8,9 | 8,3 | 9,2 | 10,0 % |
| leituras | `leitura.sessoes.p50` (ms) | 19,1 | 19,0 | 19,9 | 4,7 % |
| leituras | `leitura.sessoes.p95` (ms) | 21,0 | 19,7 | 21,7 | 9,7 % |
| leituras | `leitura.sessao.p50` (ms) | 46,4 | 45,9 | 47,3 | 2,9 % |
| leituras | `leitura.sessao.p95` (ms) | 49,4 | 48,0 | 51,8 | 7,7 % |
| leituras | `leitura.runs.p50` (ms) | 14,2 | 13,0 | 14,3 | 9,5 % |
| leituras | `leitura.runs.p95` (ms) | 15,9 | 15,6 | 18,3 | 16,6 % |
| leituras | `leitura.run.p50` (ms) | 7,4 | 6,3 | 8,1 | 24,2 % |
| leituras | `leitura.run.p95` (ms) | 8,5 | 7,5 | 9,0 | 16,6 % |
| leituras | `leitura.run-metricas.p50` (ms) | 12,7 | 12,0 | 13,3 | 9,8 % |
| leituras | `leitura.run-metricas.p95` (ms) | 13,4 | 13,2 | 14,4 | 9,1 % |
| leituras | `leitura.datasets.p50` (ms) | 2,5 | 2,4 | 2,6 | 6,9 % |
| leituras | `leitura.datasets.p95` (ms) | 3,4 | 2,8 | 3,8 | 27,9 % |
| leituras | `leitura.dataset.p50` (ms) | 4,2 | 4,1 | 6,0 | 46,9 % |
| leituras | `leitura.dataset.p95` (ms) | 5,6 | 4,4 | 6,9 | 44,8 % |
| leituras | `leitura.experimentos.p50` (ms) | 2,4 | 2,3 | 3,1 | 31,3 % |
| leituras | `leitura.experimentos.p95` (ms) | 2,6 | 2,6 | 3,3 | 24,8 % |
| leituras | `leitura.prompts.p50` (ms) | 2,9 | 2,6 | 3,9 | 45,8 % |
| leituras | `leitura.prompts.p95` (ms) | 3,4 | 2,8 | 4,4 | 45,8 % |
| leituras | `leitura.gateway-stats.p50` (ms) | 1,7 | 1,5 | 1,8 | 17,3 % |
| leituras | `leitura.gateway-stats.p95` (ms) | 1,9 | 1,7 | 2,2 | 29,7 % |
| leituras | `leitura.gateway-logs.p50` (ms) | 2,3 | 2,2 | 2,6 | 18,7 % |
| leituras | `leitura.gateway-logs.p95` (ms) | 2,4 | 2,3 | 3,0 | 27,8 % |
| leituras | `leitura.gateway-provedores.p50` (ms) | 2,6 | 2,5 | 3,0 | 16,7 % |
| leituras | `leitura.gateway-provedores.p95` (ms) | 2,9 | 2,8 | 3,6 | 29,6 % |
| leituras | `leitura.anotacoes.p50` (ms) | 2,3 | 2,2 | 2,4 | 10,6 % |
| leituras | `leitura.anotacoes.p95` (ms) | 2,5 | 2,4 | 2,8 | 16,4 % |
| leituras | `leitura.alertas.p50` (ms) | 2,2 | 2,1 | 2,5 | 14,4 % |
| leituras | `leitura.alertas.p95` (ms) | 2,4 | 2,2 | 3,4 | 49,5 % |
| leituras | `leitura.drift.p50` (ms) | 2,7 | 2,6 | 3,6 | 37,9 % |
| leituras | `leitura.drift.p95` (ms) | 3,0 | 2,8 | 4,6 | 60,2 % |
| leituras | `leitura.modelos.p50` (ms) | 2,5 | 2,3 | 2,7 | 18,0 % |
| leituras | `leitura.modelos.p95` (ms) | 2,8 | 2,4 | 3,7 | 44,8 % |
| telas | `tela.overview.p50` (ms) | 29,8 | 29,0 | 30,5 | 5,1 % |
| telas | `tela.overview.js` (KB gzip) | 180,1 | 180,1 | 180,1 | 0 % |
| telas | `tela.traces.p50` (ms) | 35,2 | 33,7 | 36,1 | 6,6 % |
| telas | `tela.traces.js` (KB gzip) | 180,7 | 180,7 | 180,7 | 0 % |
| telas | `tela.trace.p50` (ms) | 11,9 | 11,5 | 12,0 | 4,6 % |
| telas | `tela.trace.js` (KB gzip) | 251,3 | 251,3 | 251,3 | 0 % |
| telas | `tela.sessions.p50` (ms) | 23,6 | 22,9 | 24,1 | 5,1 % |
| telas | `tela.sessions.js` (KB gzip) | 180,7 | 180,7 | 180,7 | 0 % |
| telas | `tela.session.p50` (ms) | 51,4 | 49,8 | 53,9 | 7,9 % |
| telas | `tela.session.js` (KB gzip) | 181,3 | 181,3 | 181,3 | 0 % |
| telas | `tela.prompts.p50` (ms) | 6,4 | 6,2 | 6,6 | 5,5 % |
| telas | `tela.prompts.js` (KB gzip) | 180,7 | 180,7 | 180,7 | 0 % |
| telas | `tela.playground.p50` (ms) | 7,7 | 7,1 | 8,0 | 11,0 % |
| telas | `tela.playground.js` (KB gzip) | 189,8 | 189,8 | 189,8 | 0 % |
| telas | `tela.datasets.p50` (ms) | 6,3 | 6,2 | 6,3 | 2,2 % |
| telas | `tela.datasets.js` (KB gzip) | 184,3 | 184,3 | 184,3 | 0 % |
| telas | `tela.dataset.p50` (ms) | 13,0 | 12,5 | 14,6 | 15,4 % |
| telas | `tela.dataset.js` (KB gzip) | 204,9 | 204,9 | 204,9 | 0 % |
| telas | `tela.data-sets.p50` (ms) | 6,4 | 6,3 | 6,5 | 4,4 % |
| telas | `tela.data-sets.js` (KB gzip) | 191,1 | 191,1 | 191,1 | 0 % |
| telas | `tela.experiments.p50` (ms) | 6,5 | 6,3 | 6,7 | 5,2 % |
| telas | `tela.experiments.js` (KB gzip) | 181,3 | 181,3 | 181,3 | 0 % |
| telas | `tela.blind.p50` (ms) | 6,5 | 6,5 | 6,7 | 3,3 % |
| telas | `tela.blind.js` (KB gzip) | 185,4 | 185,4 | 185,4 | 0 % |
| telas | `tela.judge.p50` (ms) | 6,7 | 6,5 | 7,5 | 14,9 % |
| telas | `tela.judge.js` (KB gzip) | 184,9 | 184,9 | 184,9 | 0 % |
| telas | `tela.runs.p50` (ms) | 17,0 | 16,2 | 17,3 | 6,7 % |
| telas | `tela.runs.js` (KB gzip) | 187,8 | 187,8 | 187,8 | 0 % |
| telas | `tela.run.p50` (ms) | 12,8 | 12,2 | 13,6 | 11,0 % |
| telas | `tela.run.js` (KB gzip) | 196,4 | 196,4 | 196,4 | 0 % |
| telas | `tela.sweeps.p50` (ms) | 5,9 | 5,8 | 6,0 | 3,2 % |
| telas | `tela.sweeps.js` (KB gzip) | 192,3 | 192,3 | 192,3 | 0 % |
| telas | `tela.training.p50` (ms) | 74,1 | 72,6 | 76,9 | 5,9 % |
| telas | `tela.training.js` (KB gzip) | 208,2 | 208,2 | 208,2 | 0 % |
| telas | `tela.models.p50` (ms) | 6,8 | 6,7 | 7,0 | 4,8 % |
| telas | `tela.models.js` (KB gzip) | 265,4 | 265,4 | 265,4 | 0 % |
| telas | `tela.lineage.p50` (ms) | 5,5 | 5,4 | 5,6 | 4,1 % |
| telas | `tela.lineage.js` (KB gzip) | 247,4 | 247,4 | 247,4 | 0 % |
| telas | `tela.benchmarks.p50` (ms) | 8,9 | 8,9 | 9,5 | 7,1 % |
| telas | `tela.benchmarks.js` (KB gzip) | 200,4 | 200,4 | 200,4 | 0 % |
| telas | `tela.sandboxes.p50` (ms) | 6,2 | 6,1 | 6,4 | 5,8 % |
| telas | `tela.sandboxes.js` (KB gzip) | 199,8 | 199,8 | 199,8 | 0 % |
| telas | `tela.drift.p50` (ms) | 6,7 | 6,6 | 6,8 | 3,1 % |
| telas | `tela.drift.js` (KB gzip) | 184,1 | 184,1 | 184,1 | 0 % |
| telas | `tela.safety.p50` (ms) | 6,7 | 6,7 | 6,9 | 2,8 % |
| telas | `tela.safety.js` (KB gzip) | 200,2 | 200,2 | 200,2 | 0 % |
| telas | `tela.gateway.p50` (ms) | 9,2 | 9,0 | 9,4 | 3,7 % |
| telas | `tela.gateway.js` (KB gzip) | 205,6 | 205,6 | 205,6 | 0 % |
| telas | `tela.annotations.p50` (ms) | 13,5 | 13,0 | 13,9 | 6,4 % |
| telas | `tela.annotations.js` (KB gzip) | 190,0 | 190,0 | 190,0 | 0 % |
| telas | `tela.alerts.p50` (ms) | 6,9 | 6,8 | 7,2 | 5,0 % |
| telas | `tela.alerts.js` (KB gzip) | 180,7 | 180,7 | 180,7 | 0 % |
| telas | `tela.settings.p50` (ms) | 7,6 | 7,6 | 7,9 | 3,9 % |
| telas | `tela.settings.js` (KB gzip) | 184,9 | 184,9 | 184,9 | 0 % |
| navegador | `navegador.overview.fcp` (ms) | 40,0 | 32,0 | 44,0 | 30,0 % |
| navegador | `navegador.overview.lcp` (ms) | 336,0 | 332,0 | 340,0 | 2,4 % |
| navegador | `navegador.overview.script` (ms) | 4,9 | 4,3 | 5,5 | 24,3 % |
| navegador | `navegador.overview.layout` (ms) | 2,2 | 0,88 | 3,2 | 103,6 % |
| navegador | `navegador.overview.cls` (índice) | 0 | 0 | 0 | 0 % |
| navegador | `navegador.overview.dom` (nós) | 151,0 | 151,0 | 151,0 | 0 % |
| navegador | `navegador.traces.fcp` (ms) | 44,0 | 36,0 | 44,0 | 18,2 % |
| navegador | `navegador.traces.lcp` (ms) | 352,0 | 348,0 | 352,0 | 1,1 % |
| navegador | `navegador.traces.script` (ms) | 0,857 | 0,144 | 10,1 | 1 160 % |
| navegador | `navegador.traces.layout` (ms) | 7,5 | 6,1 | 10,8 | 62,5 % |
| navegador | `navegador.traces.cls` (índice) | 0 | 0 | 0 | 0 % |
| navegador | `navegador.traces.dom` (nós) | 1 271 | 1 271 | 1 271 | 0 % |
| navegador | `navegador.trace.fcp` (ms) | 52,0 | 52,0 | 56,0 | 7,7 % |
| navegador | `navegador.trace.lcp` (ms) | 52,0 | 52,0 | 56,0 | 7,7 % |
| navegador | `navegador.trace.script` (ms) | 4,2 | 0,052 | 5,4 | 129,6 % |
| navegador | `navegador.trace.layout` (ms) | 2,0 | 0,9 | 2,6 | 81,8 % |
| navegador | `navegador.trace.cls` (índice) | 0 | 0 | 0 | 0 % |
| navegador | `navegador.trace.dom` (nós) | 271,0 | 271,0 | 271,0 | 0 % |
| navegador | `navegador.experiments.fcp` (ms) | 40,0 | 36,0 | 44,0 | 20,0 % |
| navegador | `navegador.experiments.lcp` (ms) | 40,0 | 36,0 | 44,0 | 20,0 % |
| navegador | `navegador.experiments.script` (ms) | 3,7 | 0,018 | 4,0 | 108,6 % |
| navegador | `navegador.experiments.layout` (ms) | 0,952 | 0,311 | 1,3 | 102,7 % |
| navegador | `navegador.experiments.cls` (índice) | 0 | 0 | 0 | 0 % |
| navegador | `navegador.experiments.dom` (nós) | 84,0 | 84,0 | 84,0 | 0 % |
| navegador | `navegador.dataset.fcp` (ms) | 68,0 | 60,0 | 72,0 | 17,6 % |
| navegador | `navegador.dataset.lcp` (ms) | 68,0 | 60,0 | 72,0 | 17,6 % |
| navegador | `navegador.dataset.script` (ms) | 5,7 | 5,7 | 6,0 | 5,3 % |
| navegador | `navegador.dataset.layout` (ms) | 8,6 | 7,7 | 8,8 | 12,9 % |
| navegador | `navegador.dataset.cls` (índice) | 0 | 0 | 0 | 0 % |
| navegador | `navegador.dataset.dom` (nós) | 2 182 | 2 182 | 2 182 | 0 % |
| navegador | `navegador.run.fcp` (ms) | 52,0 | 44,0 | 60,0 | 30,8 % |
| navegador | `navegador.run.lcp` (ms) | 52,0 | 44,0 | 60,0 | 30,8 % |
| navegador | `navegador.run.script` (ms) | 4,5 | 3,9 | 4,8 | 20,3 % |
| navegador | `navegador.run.layout` (ms) | 1,4 | 0,475 | 1,9 | 100,4 % |
| navegador | `navegador.run.cls` (índice) | 0 | 0 | 0 | 0 % |
| navegador | `navegador.run.dom` (nós) | 169,0 | 169,0 | 169,0 | 0 % |
| navegador | `navegador.training.fcp` (ms) | 140,0 | 128,0 | 140,0 | 8,6 % |
| navegador | `navegador.training.lcp` (ms) | 140,0 | 128,0 | 140,0 | 8,6 % |
| navegador | `navegador.training.script` (ms) | 4,7 | 4,7 | 4,9 | 5,5 % |
| navegador | `navegador.training.layout` (ms) | 3,7 | 3,2 | 3,8 | 15,6 % |
| navegador | `navegador.training.cls` (índice) | 0 | 0 | 0 | 0 % |
| navegador | `navegador.training.dom` (nós) | 870,0 | 870,0 | 870,0 | 0 % |
| navegador | `navegador.models.fcp` (ms) | 40,0 | 28,0 | 44,0 | 40,0 % |
| navegador | `navegador.models.lcp` (ms) | 40,0 | 28,0 | 44,0 | 40,0 % |
| navegador | `navegador.models.script` (ms) | 4,4 | 0,521 | 4,4 | 89,8 % |
| navegador | `navegador.models.layout` (ms) | 0,486 | 0,46 | 1,4 | 199,6 % |
| navegador | `navegador.models.cls` (índice) | 0 | 0 | 0 | 0 % |
| navegador | `navegador.models.dom` (nós) | 130,0 | 130,0 | 130,0 | 0 % |
| navegador | `navegador.gateway.fcp` (ms) | 52,0 | 48,0 | 60,0 | 23,1 % |
| navegador | `navegador.gateway.lcp` (ms) | 52,0 | 48,0 | 60,0 | 23,1 % |
| navegador | `navegador.gateway.script` (ms) | 6,0 | 5,3 | 6,3 | 16,0 % |
| navegador | `navegador.gateway.layout` (ms) | 4,1 | 1,6 | 5,0 | 81,5 % |
| navegador | `navegador.gateway.cls` (índice) | 0 | 0 | 0 | 0 % |
| navegador | `navegador.gateway.dom` (nós) | 600,0 | 600,0 | 600,0 | 0 % |
| navegador | `navegador.lineage.fcp` (ms) | 36,0 | 36,0 | 44,0 | 22,2 % |
| navegador | `navegador.lineage.lcp` (ms) | 36,0 | 36,0 | 44,0 | 22,2 % |
| navegador | `navegador.lineage.script` (ms) | 0,602 | 0,094 | 4,6 | 741,9 % |
| navegador | `navegador.lineage.layout` (ms) | 0,574 | 0,426 | 1,6 | 208,9 % |
| navegador | `navegador.lineage.cls` (índice) | 0 | 0 | 0 | 0 % |
| navegador | `navegador.lineage.dom` (nós) | 107,0 | 107,0 | 107,0 | 0 % |
| memória | `memoria.web_mb` (MB) | 275,8 | 211,8 | 288,3 | 27,7 % |
| worker | `worker.drift.ms` (ms) | 25,9 | 20,5 | 30,3 | 38,1 % |
| worker | `worker.experimento.ms` (ms) | 10,7 | 10,4 | 12,6 | 21,3 % |
| worker | `worker.fila.s` (s) | 0,183 | 0,179 | 0,185 | 3,3 % |
| worker | `worker.espera_para_comecar.media` (ms) | 469,3 | 468,1 | 471,4 | 0,7 % |
| memória | `memoria.worker_mb` (MB) | 150,9 | 150,8 | 151,6 | 0,5 % |
| SDK | `sdk.python.span_llm_us` (µs) | 12,8 | 12,6 | 13,2 | 4,4 % |
| SDK | `sdk.python.span_vazio_us` (µs) | 9,3 | 9,0 | 9,5 | 5,1 % |
| SDK | `sdk.python.metrica_us` (µs) | 0,306 | 0,303 | 0,322 | 6,0 % |
| SDK | `sdk.typescript.span_llm_us` (µs) | 1,4 | 1,4 | 1,4 | 4,6 % |
| carga | `carga.chat-miss.c1.rps` (req/s) | 215,5 | 197,7 | 221,4 | 11,0 % |
| carga | `carga.chat-miss.c1.p50` (ms) | 4,5 | 4,3 | 4,8 | 10,1 % |
| carga | `carga.chat-miss.c1.p99` (ms) | 10,1 | 9,8 | 10,5 | 6,8 % |
| carga | `carga.chat-miss.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-miss.c16.rps` (req/s) | 460,3 | 457,0 | 463,5 | 1,4 % |
| carga | `carga.chat-miss.c16.p50` (ms) | 31,0 | 30,7 | 31,7 | 3,3 % |
| carga | `carga.chat-miss.c16.p99` (ms) | 88,3 | 85,3 | 89,1 | 4,3 % |
| carga | `carga.chat-miss.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-miss.c64.rps` (req/s) | 450,2 | 443,4 | 450,5 | 1,6 % |
| carga | `carga.chat-miss.c64.p50` (ms) | 139,6 | 138,0 | 141,1 | 2,2 % |
| carga | `carga.chat-miss.c64.p99` (ms) | 232,2 | 225,9 | 233,0 | 3,1 % |
| carga | `carga.chat-miss.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c1.rps` (req/s) | 207,2 | 198,8 | 222,5 | 11,4 % |
| carga | `carga.chat-hit.c1.p50` (ms) | 4,5 | 4,3 | 4,7 | 8,9 % |
| carga | `carga.chat-hit.c1.p99` (ms) | 9,5 | 9,5 | 10,9 | 14,5 % |
| carga | `carga.chat-hit.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c16.rps` (req/s) | 470,8 | 465,3 | 472,8 | 1,6 % |
| carga | `carga.chat-hit.c16.p50` (ms) | 30,1 | 29,9 | 30,3 | 1,6 % |
| carga | `carga.chat-hit.c16.p99` (ms) | 91,2 | 86,1 | 96,9 | 11,8 % |
| carga | `carga.chat-hit.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c64.rps` (req/s) | 453,4 | 267,5 | 454,7 | 41,3 % |
| carga | `carga.chat-hit.c64.p50` (ms) | 138,4 | 136,6 | 186,2 | 35,9 % |
| carga | `carga.chat-hit.c64.p99` (ms) | 234,9 | 227,3 | 584,4 | 152,0 % |
| carga | `carga.chat-hit.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c1.rps` (req/s) | 199,5 | 136,0 | 216,7 | 40,5 % |
| carga | `carga.stream.c1.p50` (ms) | 4,6 | 4,4 | 4,7 | 6,7 % |
| carga | `carga.stream.c1.p99` (ms) | 12,1 | 10,6 | 25,0 | 119,9 % |
| carga | `carga.stream.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c16.rps` (req/s) | 431,5 | 425,0 | 435,5 | 2,4 % |
| carga | `carga.stream.c16.p50` (ms) | 33,3 | 32,9 | 33,4 | 1,5 % |
| carga | `carga.stream.c16.p99` (ms) | 95,4 | 87,6 | 98,5 | 11,5 % |
| carga | `carga.stream.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c64.rps` (req/s) | 418,5 | 414,7 | 423,3 | 2,1 % |
| carga | `carga.stream.c64.p50` (ms) | 149,5 | 148,1 | 151,5 | 2,3 % |
| carga | `carga.stream.c64.p99` (ms) | 246,8 | 240,4 | 249,6 | 3,7 % |
| carga | `carga.stream.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c1.rps` (req/s) | 15,0 | 14,8 | 15,0 | 1,3 % |
| carga | `carga.otlp.c1.p50` (ms) | 65,8 | 65,7 | 66,5 | 1,2 % |
| carga | `carga.otlp.c1.p99` (ms) | 76,1 | 73,4 | 76,7 | 4,4 % |
| carga | `carga.otlp.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c16.rps` (req/s) | 75,2 | 73,0 | 75,4 | 3,2 % |
| carga | `carga.otlp.c16.p50` (ms) | 216,4 | 215,1 | 221,8 | 3,1 % |
| carga | `carga.otlp.c16.p99` (ms) | 268,6 | 264,9 | 269,5 | 1,7 % |
| carga | `carga.otlp.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c64.rps` (req/s) | 171,8 | 166,9 | 172,9 | 3,5 % |
| carga | `carga.otlp.c64.p50` (ms) | 430,3 | 426,8 | 432,9 | 1,4 % |
| carga | `carga.otlp.c64.p99` (ms) | 511,5 | 507,3 | 518,7 | 2,2 % |
| carga | `carga.otlp.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| memória | `memoria.api_mb` (MB) | 274,3 | 249,0 | 275,6 | 9,7 % |
