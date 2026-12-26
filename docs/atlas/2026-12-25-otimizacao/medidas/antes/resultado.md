# Medição `antes`

Apple M5 Pro, 15 CPUs, 24 GB, Python 3.14.9, Node v22.24.0. Bancos: compose. Escala 1. 5 rodada(s). Commit `10239ca` com mudanças locais. Carga da máquina no começo: 3,5.

Ruído é a faixa entre a menor e a maior rodada, em relação à mediana.

| Fluxo | Métrica | Mediana | Menor | Maior | Ruído |
|---|---|---:|---:|---:|---:|
| memória | `api.partida.s` (s) | 1,3 | 1,2 | 1,4 | 16,6 % |
| gravação | `gravacao.otlp.spans_por_s` (spans/s) | 7 889 | 6 114 | 8 028 | 24,3 % |
| gravação | `gravacao.metricas.pontos_por_s` (pontos/s) | 3 514 | 3 437 | 3 559 | 3,5 % |
| gravação | `gravacao.dataset.ms_por_item` (ms) | 5,0 | 3,1 | 5,4 | 46,1 % |
| leituras | `leitura.auth-me.p50` (ms) | 3,7 | 2,3 | 3,8 | 39,1 % |
| leituras | `leitura.auth-me.p95` (ms) | 4,2 | 2,5 | 7,0 | 105,7 % |
| leituras | `leitura.visao-geral.p50` (ms) | 37,5 | 36,5 | 39,3 | 7,2 % |
| leituras | `leitura.visao-geral.p95` (ms) | 40,3 | 39,0 | 49,0 | 24,7 % |
| leituras | `leitura.traces.p50` (ms) | 28,2 | 27,8 | 29,8 | 7,0 % |
| leituras | `leitura.traces.p95` (ms) | 32,0 | 31,7 | 34,3 | 8,2 % |
| leituras | `leitura.traces-24h.p50` (ms) | 27,4 | 27,1 | 28,5 | 5,0 % |
| leituras | `leitura.traces-24h.p95` (ms) | 31,9 | 30,0 | 33,8 | 11,8 % |
| leituras | `leitura.trace.p50` (ms) | 7,7 | 7,2 | 8,2 | 12,3 % |
| leituras | `leitura.trace.p95` (ms) | 8,8 | 8,4 | 11,1 | 31,2 % |
| leituras | `leitura.sessoes.p50` (ms) | 19,5 | 19,0 | 20,0 | 5,1 % |
| leituras | `leitura.sessoes.p95` (ms) | 21,0 | 20,3 | 21,7 | 6,8 % |
| leituras | `leitura.sessao.p50` (ms) | 45,8 | 45,4 | 47,5 | 4,5 % |
| leituras | `leitura.sessao.p95` (ms) | 51,1 | 49,5 | 53,6 | 8,0 % |
| leituras | `leitura.runs.p50` (ms) | 13,5 | 13,0 | 13,8 | 5,8 % |
| leituras | `leitura.runs.p95` (ms) | 14,7 | 13,4 | 16,5 | 20,9 % |
| leituras | `leitura.run.p50` (ms) | 7,0 | 6,9 | 7,2 | 4,9 % |
| leituras | `leitura.run.p95` (ms) | 8,0 | 8,0 | 9,1 | 13,2 % |
| leituras | `leitura.run-metricas.p50` (ms) | 12,3 | 11,9 | 13,4 | 12,7 % |
| leituras | `leitura.run-metricas.p95` (ms) | 15,1 | 13,4 | 15,8 | 15,7 % |
| leituras | `leitura.datasets.p50` (ms) | 2,4 | 2,4 | 2,8 | 15,9 % |
| leituras | `leitura.datasets.p95` (ms) | 3,2 | 2,8 | 3,5 | 22,5 % |
| leituras | `leitura.dataset.p50` (ms) | 4,3 | 4,0 | 4,5 | 10,9 % |
| leituras | `leitura.dataset.p95` (ms) | 6,6 | 4,4 | 8,6 | 64,2 % |
| leituras | `leitura.experimentos.p50` (ms) | 2,3 | 2,3 | 2,6 | 14,1 % |
| leituras | `leitura.experimentos.p95` (ms) | 2,7 | 2,5 | 3,7 | 46,2 % |
| leituras | `leitura.prompts.p50` (ms) | 2,7 | 2,6 | 3,0 | 14,3 % |
| leituras | `leitura.prompts.p95` (ms) | 3,4 | 2,7 | 4,3 | 44,9 % |
| leituras | `leitura.gateway-stats.p50` (ms) | 1,6 | 1,5 | 1,8 | 15,2 % |
| leituras | `leitura.gateway-stats.p95` (ms) | 1,9 | 1,7 | 2,4 | 35,5 % |
| leituras | `leitura.gateway-logs.p50` (ms) | 2,3 | 2,2 | 2,6 | 14,4 % |
| leituras | `leitura.gateway-logs.p95` (ms) | 2,6 | 2,4 | 3,5 | 42,8 % |
| leituras | `leitura.gateway-provedores.p50` (ms) | 2,7 | 2,6 | 2,9 | 11,1 % |
| leituras | `leitura.gateway-provedores.p95` (ms) | 3,0 | 2,7 | 3,7 | 31,4 % |
| leituras | `leitura.anotacoes.p50` (ms) | 2,2 | 2,1 | 2,5 | 16,3 % |
| leituras | `leitura.anotacoes.p95` (ms) | 2,6 | 2,2 | 2,7 | 17,6 % |
| leituras | `leitura.alertas.p50` (ms) | 2,2 | 2,1 | 2,4 | 11,5 % |
| leituras | `leitura.alertas.p95` (ms) | 2,4 | 2,2 | 2,5 | 12,1 % |
| leituras | `leitura.drift.p50` (ms) | 2,8 | 2,6 | 3,6 | 35,2 % |
| leituras | `leitura.drift.p95` (ms) | 3,0 | 2,8 | 4,2 | 47,9 % |
| leituras | `leitura.modelos.p50` (ms) | 2,4 | 2,3 | 2,7 | 17,7 % |
| leituras | `leitura.modelos.p95` (ms) | 2,6 | 2,5 | 2,8 | 13,4 % |
| telas | `tela.overview.p50` (ms) | 29,9 | 29,4 | 31,1 | 5,8 % |
| telas | `tela.overview.js` (KB gzip) | 180,1 | 180,1 | 180,1 | 0 % |
| telas | `tela.traces.p50` (ms) | 35,4 | 34,9 | 36,4 | 4,1 % |
| telas | `tela.traces.js` (KB gzip) | 180,7 | 180,7 | 180,7 | 0 % |
| telas | `tela.trace.p50` (ms) | 12,5 | 11,9 | 12,8 | 7,4 % |
| telas | `tela.trace.js` (KB gzip) | 251,3 | 251,3 | 251,3 | 0 % |
| telas | `tela.sessions.p50` (ms) | 24,0 | 23,0 | 24,8 | 7,3 % |
| telas | `tela.sessions.js` (KB gzip) | 180,7 | 180,7 | 180,7 | 0 % |
| telas | `tela.session.p50` (ms) | 50,5 | 48,4 | 53,5 | 10,1 % |
| telas | `tela.session.js` (KB gzip) | 181,3 | 181,3 | 181,3 | 0 % |
| telas | `tela.prompts.p50` (ms) | 6,5 | 6,3 | 6,6 | 4,9 % |
| telas | `tela.prompts.js` (KB gzip) | 180,7 | 180,7 | 180,7 | 0 % |
| telas | `tela.playground.p50` (ms) | 7,6 | 7,3 | 8,1 | 9,4 % |
| telas | `tela.playground.js` (KB gzip) | 189,8 | 189,8 | 189,8 | 0 % |
| telas | `tela.datasets.p50` (ms) | 6,3 | 6,2 | 6,5 | 5,8 % |
| telas | `tela.datasets.js` (KB gzip) | 184,3 | 184,3 | 184,3 | 0 % |
| telas | `tela.dataset.p50` (ms) | 13,1 | 12,7 | 14,4 | 13,1 % |
| telas | `tela.dataset.js` (KB gzip) | 204,9 | 204,9 | 204,9 | 0 % |
| telas | `tela.data-sets.p50` (ms) | 6,3 | 6,3 | 6,6 | 5,8 % |
| telas | `tela.data-sets.js` (KB gzip) | 191,1 | 191,1 | 191,1 | 0 % |
| telas | `tela.experiments.p50` (ms) | 6,6 | 6,4 | 6,7 | 5,7 % |
| telas | `tela.experiments.js` (KB gzip) | 181,3 | 181,3 | 181,3 | 0 % |
| telas | `tela.blind.p50` (ms) | 6,6 | 6,4 | 6,8 | 6,4 % |
| telas | `tela.blind.js` (KB gzip) | 185,4 | 185,4 | 185,4 | 0 % |
| telas | `tela.judge.p50` (ms) | 6,7 | 6,4 | 8,0 | 24,2 % |
| telas | `tela.judge.js` (KB gzip) | 184,9 | 184,9 | 184,9 | 0 % |
| telas | `tela.runs.p50` (ms) | 17,0 | 16,5 | 17,1 | 3,4 % |
| telas | `tela.runs.js` (KB gzip) | 187,8 | 187,8 | 187,8 | 0 % |
| telas | `tela.run.p50` (ms) | 12,9 | 12,7 | 12,9 | 1,1 % |
| telas | `tela.run.js` (KB gzip) | 196,4 | 196,4 | 196,4 | 0 % |
| telas | `tela.sweeps.p50` (ms) | 6,0 | 5,8 | 6,5 | 11,7 % |
| telas | `tela.sweeps.js` (KB gzip) | 192,3 | 192,3 | 192,3 | 0 % |
| telas | `tela.training.p50` (ms) | 75,0 | 73,2 | 76,6 | 4,5 % |
| telas | `tela.training.js` (KB gzip) | 208,2 | 208,2 | 208,2 | 0 % |
| telas | `tela.models.p50` (ms) | 6,9 | 6,7 | 7,2 | 7,0 % |
| telas | `tela.models.js` (KB gzip) | 265,4 | 265,4 | 265,4 | 0 % |
| telas | `tela.lineage.p50` (ms) | 5,7 | 5,5 | 5,8 | 5,2 % |
| telas | `tela.lineage.js` (KB gzip) | 247,4 | 247,4 | 247,4 | 0 % |
| telas | `tela.benchmarks.p50` (ms) | 9,0 | 8,9 | 10,0 | 12,2 % |
| telas | `tela.benchmarks.js` (KB gzip) | 200,4 | 200,4 | 200,4 | 0 % |
| telas | `tela.sandboxes.p50` (ms) | 6,2 | 6,1 | 6,6 | 8,8 % |
| telas | `tela.sandboxes.js` (KB gzip) | 199,8 | 199,8 | 199,8 | 0 % |
| telas | `tela.drift.p50` (ms) | 6,8 | 6,4 | 7,5 | 16,7 % |
| telas | `tela.drift.js` (KB gzip) | 184,1 | 184,1 | 184,1 | 0 % |
| telas | `tela.safety.p50` (ms) | 7,0 | 6,8 | 7,5 | 10,7 % |
| telas | `tela.safety.js` (KB gzip) | 200,2 | 200,2 | 200,2 | 0 % |
| telas | `tela.gateway.p50` (ms) | 9,5 | 9,1 | 10,3 | 12,8 % |
| telas | `tela.gateway.js` (KB gzip) | 205,6 | 205,6 | 205,6 | 0 % |
| telas | `tela.annotations.p50` (ms) | 13,7 | 13,5 | 15,5 | 14,6 % |
| telas | `tela.annotations.js` (KB gzip) | 190,0 | 190,0 | 190,0 | 0 % |
| telas | `tela.alerts.p50` (ms) | 7,1 | 7,0 | 9,0 | 28,3 % |
| telas | `tela.alerts.js` (KB gzip) | 180,7 | 180,7 | 180,7 | 0 % |
| telas | `tela.settings.p50` (ms) | 7,8 | 7,7 | 8,9 | 14,8 % |
| telas | `tela.settings.js` (KB gzip) | 184,9 | 184,9 | 184,9 | 0 % |
| navegador | `navegador.overview.fcp` (ms) | 44,0 | 36,0 | 48,0 | 27,3 % |
| navegador | `navegador.overview.lcp` (ms) | 336,0 | 336,0 | 340,0 | 1,2 % |
| navegador | `navegador.overview.script` (ms) | 5,1 | 3,9 | 5,4 | 28,4 % |
| navegador | `navegador.overview.layout` (ms) | 2,3 | 1,2 | 3,4 | 93,8 % |
| navegador | `navegador.overview.cls` (índice) | 0 | 0 | 0 | 0 % |
| navegador | `navegador.overview.dom` (nós) | 151,0 | 151,0 | 151,0 | 0 % |
| navegador | `navegador.traces.fcp` (ms) | 44,0 | 40,0 | 48,0 | 18,2 % |
| navegador | `navegador.traces.lcp` (ms) | 352,0 | 352,0 | 352,0 | 0 % |
| navegador | `navegador.traces.script` (ms) | 9,9 | 0,5 | 10,2 | 98,1 % |
| navegador | `navegador.traces.layout` (ms) | 7,1 | 4,4 | 10,9 | 92,0 % |
| navegador | `navegador.traces.cls` (índice) | 0 | 0 | 0 | 0 % |
| navegador | `navegador.traces.dom` (nós) | 1 271 | 1 271 | 1 271 | 0 % |
| navegador | `navegador.trace.fcp` (ms) | 56,0 | 52,0 | 56,0 | 7,1 % |
| navegador | `navegador.trace.lcp` (ms) | 56,0 | 52,0 | 56,0 | 7,1 % |
| navegador | `navegador.trace.script` (ms) | 5,3 | 4,2 | 5,3 | 21,3 % |
| navegador | `navegador.trace.layout` (ms) | 2,1 | 0,837 | 2,6 | 86,0 % |
| navegador | `navegador.trace.cls` (índice) | 0 | 0 | 0 | 0 % |
| navegador | `navegador.trace.dom` (nós) | 271,0 | 271,0 | 271,0 | 0 % |
| navegador | `navegador.experiments.fcp` (ms) | 44,0 | 32,0 | 48,0 | 36,4 % |
| navegador | `navegador.experiments.lcp` (ms) | 44,0 | 32,0 | 48,0 | 36,4 % |
| navegador | `navegador.experiments.script` (ms) | 3,2 | 0,081 | 4,0 | 120,9 % |
| navegador | `navegador.experiments.layout` (ms) | 0,345 | 0,267 | 0,595 | 95,1 % |
| navegador | `navegador.experiments.cls` (índice) | 0 | 0 | 0 | 0 % |
| navegador | `navegador.experiments.dom` (nós) | 84,0 | 84,0 | 84,0 | 0 % |
| navegador | `navegador.dataset.fcp` (ms) | 72,0 | 68,0 | 76,0 | 11,1 % |
| navegador | `navegador.dataset.lcp` (ms) | 72,0 | 68,0 | 76,0 | 11,1 % |
| navegador | `navegador.dataset.script` (ms) | 5,9 | 5,8 | 6,1 | 4,4 % |
| navegador | `navegador.dataset.layout` (ms) | 8,5 | 5,0 | 8,8 | 45,1 % |
| navegador | `navegador.dataset.cls` (índice) | 0 | 0 | 0 | 0 % |
| navegador | `navegador.dataset.dom` (nós) | 2 182 | 2 182 | 2 182 | 0 % |
| navegador | `navegador.run.fcp` (ms) | 56,0 | 48,0 | 60,0 | 21,4 % |
| navegador | `navegador.run.lcp` (ms) | 56,0 | 48,0 | 60,0 | 21,4 % |
| navegador | `navegador.run.script` (ms) | 4,7 | 0,146 | 4,9 | 99,9 % |
| navegador | `navegador.run.layout` (ms) | 1,4 | 0,58 | 2,0 | 98,8 % |
| navegador | `navegador.run.cls` (índice) | 0 | 0 | 0 | 0 % |
| navegador | `navegador.run.dom` (nós) | 169,0 | 169,0 | 169,0 | 0 % |
| navegador | `navegador.training.fcp` (ms) | 128,0 | 120,0 | 140,0 | 15,6 % |
| navegador | `navegador.training.lcp` (ms) | 128,0 | 120,0 | 140,0 | 15,6 % |
| navegador | `navegador.training.script` (ms) | 4,9 | 4,7 | 5,0 | 4,8 % |
| navegador | `navegador.training.layout` (ms) | 3,7 | 3,6 | 4,2 | 15,9 % |
| navegador | `navegador.training.cls` (índice) | 0 | 0 | 0 | 0 % |
| navegador | `navegador.training.dom` (nós) | 870,0 | 870,0 | 870,0 | 0 % |
| navegador | `navegador.models.fcp` (ms) | 44,0 | 36,0 | 48,0 | 27,3 % |
| navegador | `navegador.models.lcp` (ms) | 44,0 | 36,0 | 48,0 | 27,3 % |
| navegador | `navegador.models.script` (ms) | 4,3 | 0,125 | 4,6 | 104,2 % |
| navegador | `navegador.models.layout` (ms) | 0,621 | 0,434 | 1,9 | 233,8 % |
| navegador | `navegador.models.cls` (índice) | 0 | 0 | 0 | 0 % |
| navegador | `navegador.models.dom` (nós) | 130,0 | 130,0 | 130,0 | 0 % |
| navegador | `navegador.gateway.fcp` (ms) | 52,0 | 48,0 | 56,0 | 15,4 % |
| navegador | `navegador.gateway.lcp` (ms) | 52,0 | 48,0 | 56,0 | 15,4 % |
| navegador | `navegador.gateway.script` (ms) | 6,1 | 0,107 | 6,4 | 102,5 % |
| navegador | `navegador.gateway.layout` (ms) | 1,9 | 0,216 | 3,6 | 174,6 % |
| navegador | `navegador.gateway.cls` (índice) | 0 | 0 | 0 | 0 % |
| navegador | `navegador.gateway.dom` (nós) | 600,0 | 600,0 | 600,0 | 0 % |
| navegador | `navegador.lineage.fcp` (ms) | 36,0 | 28,0 | 40,0 | 33,3 % |
| navegador | `navegador.lineage.lcp` (ms) | 36,0 | 28,0 | 40,0 | 33,3 % |
| navegador | `navegador.lineage.script` (ms) | 4,5 | 3,5 | 4,7 | 25,7 % |
| navegador | `navegador.lineage.layout` (ms) | 0,483 | 0,109 | 1,3 | 254,7 % |
| navegador | `navegador.lineage.cls` (índice) | 0 | 0 | 0 | 0 % |
| navegador | `navegador.lineage.dom` (nós) | 107,0 | 107,0 | 107,0 | 0 % |
| memória | `memoria.web_mb` (MB) | 276,0 | 196,6 | 277,5 | 29,3 % |
| worker | `worker.drift.ms` (ms) | 25,0 | 24,0 | 26,5 | 9,8 % |
| worker | `worker.experimento.ms` (ms) | 10,5 | 10,3 | 11,6 | 12,5 % |
| worker | `worker.fila.s` (s) | 0,188 | 0,184 | 0,189 | 2,8 % |
| worker | `worker.espera_para_comecar.media` (ms) | 473,2 | 463,8 | 479,7 | 3,4 % |
| memória | `memoria.worker_mb` (MB) | 150,9 | 150,8 | 151,0 | 0,1 % |
| SDK | `sdk.python.span_llm_us` (µs) | 13,1 | 12,4 | 13,4 | 7,0 % |
| SDK | `sdk.python.span_vazio_us` (µs) | 9,0 | 8,9 | 9,5 | 6,0 % |
| SDK | `sdk.python.metrica_us` (µs) | 0,307 | 0,305 | 0,327 | 7,3 % |
| SDK | `sdk.typescript.span_llm_us` (µs) | 1,4 | 1,3 | 1,4 | 6,9 % |
| carga | `carga.chat-miss.c1.rps` (req/s) | 212,7 | 193,7 | 224,5 | 14,5 % |
| carga | `carga.chat-miss.c1.p50` (ms) | 4,4 | 4,2 | 4,9 | 14,0 % |
| carga | `carga.chat-miss.c1.p99` (ms) | 10,3 | 10,0 | 10,7 | 6,6 % |
| carga | `carga.chat-miss.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-miss.c16.rps` (req/s) | 456,5 | 442,8 | 458,9 | 3,5 % |
| carga | `carga.chat-miss.c16.p50` (ms) | 31,4 | 31,0 | 32,2 | 4,1 % |
| carga | `carga.chat-miss.c16.p99` (ms) | 90,5 | 85,8 | 94,9 | 10,1 % |
| carga | `carga.chat-miss.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-miss.c64.rps` (req/s) | 441,8 | 179,2 | 445,0 | 60,2 % |
| carga | `carga.chat-miss.c64.p50` (ms) | 141,4 | 139,6 | 210,8 | 50,3 % |
| carga | `carga.chat-miss.c64.p99` (ms) | 240,5 | 233,2 | 1 862 | 677,0 % |
| carga | `carga.chat-miss.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c1.rps` (req/s) | 210,5 | 201,0 | 223,3 | 10,6 % |
| carga | `carga.chat-hit.c1.p50` (ms) | 4,5 | 4,3 | 4,8 | 10,4 % |
| carga | `carga.chat-hit.c1.p99` (ms) | 10,0 | 9,6 | 10,2 | 6,5 % |
| carga | `carga.chat-hit.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c16.rps` (req/s) | 464,0 | 455,2 | 474,7 | 4,2 % |
| carga | `carga.chat-hit.c16.p50` (ms) | 30,5 | 30,1 | 31,3 | 4,1 % |
| carga | `carga.chat-hit.c16.p99` (ms) | 94,4 | 84,6 | 95,2 | 11,2 % |
| carga | `carga.chat-hit.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.chat-hit.c64.rps` (req/s) | 448,1 | 435,0 | 452,0 | 3,8 % |
| carga | `carga.chat-hit.c64.p50` (ms) | 140,0 | 136,6 | 143,6 | 5,0 % |
| carga | `carga.chat-hit.c64.p99` (ms) | 236,4 | 226,6 | 252,7 | 11,1 % |
| carga | `carga.chat-hit.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c1.rps` (req/s) | 214,0 | 187,8 | 219,5 | 14,8 % |
| carga | `carga.stream.c1.p50` (ms) | 4,5 | 4,3 | 5,0 | 13,9 % |
| carga | `carga.stream.c1.p99` (ms) | 10,8 | 10,6 | 12,0 | 12,8 % |
| carga | `carga.stream.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c16.rps` (req/s) | 426,7 | 410,0 | 431,3 | 5,0 % |
| carga | `carga.stream.c16.p50` (ms) | 33,5 | 33,2 | 34,7 | 4,5 % |
| carga | `carga.stream.c16.p99` (ms) | 94,6 | 92,1 | 99,7 | 7,9 % |
| carga | `carga.stream.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.stream.c64.rps` (req/s) | 288,5 | 199,7 | 392,0 | 66,7 % |
| carga | `carga.stream.c64.p50` (ms) | 162,0 | 158,1 | 174,2 | 10,0 % |
| carga | `carga.stream.c64.p99` (ms) | 1 154 | 265,5 | 1 546 | 110,9 % |
| carga | `carga.stream.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c1.rps` (req/s) | 15,0 | 14,8 | 15,0 | 1,3 % |
| carga | `carga.otlp.c1.p50` (ms) | 65,7 | 64,3 | 66,6 | 3,5 % |
| carga | `carga.otlp.c1.p99` (ms) | 75,0 | 73,8 | 79,4 | 7,5 % |
| carga | `carga.otlp.c1.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c16.rps` (req/s) | 73,2 | 72,5 | 75,2 | 3,7 % |
| carga | `carga.otlp.c16.p50` (ms) | 219,1 | 214,6 | 219,6 | 2,3 % |
| carga | `carga.otlp.c16.p99` (ms) | 268,8 | 260,6 | 272,8 | 4,5 % |
| carga | `carga.otlp.c16.erros` (erros) | 0 | 0 | 0 | 0 % |
| carga | `carga.otlp.c64.rps` (req/s) | 167,5 | 166,8 | 173,4 | 3,9 % |
| carga | `carga.otlp.c64.p50` (ms) | 431,2 | 428,8 | 433,9 | 1,2 % |
| carga | `carga.otlp.c64.p99` (ms) | 510,6 | 508,2 | 514,9 | 1,3 % |
| carga | `carga.otlp.c64.erros` (erros) | 0 | 0 | 0 | 0 % |
| memória | `memoria.api_mb` (MB) | 273,0 | 254,0 | 275,6 | 7,9 % |

## O que cada tela pede à API (passada de perfil)

| Tela | Chamadas | Tempo somado na API (ms) | Comandos SQL | HTML (KB) |
|---|---:|---:|---:|---:|
| training | 21,0 | 550,9 | 54,0 | 382,6 |
| annotations | 7,0 | 59,2 | 14,0 | 27,9 |
| gateway | 5,0 | 23,9 | 8,0 | 68,6 |
| dataset | 4,0 | 25,7 | 12,0 | 320,9 |
| run | 4,0 | 29,3 | 9,0 | 34,8 |
| benchmarks | 4,0 | 23,3 | 6,0 | 28,9 |
| alerts | 4,0 | 16,7 | 8,0 | 16,9 |
| playground | 3,0 | 12,8 | 6,0 | 21,4 |
| experiments | 3,0 | 11,1 | 6,0 | 17,6 |
| blind | 3,0 | 11,2 | 6,0 | 19,3 |
| judge | 3,0 | 12,2 | 6,0 | 19,1 |
| models | 3,0 | 12,1 | 6,0 | 21,2 |
| drift | 3,0 | 12,9 | 7,0 | 17,7 |
| safety | 3,0 | 11,0 | 6,0 | 23,4 |
| overview | 2,0 | 31,5 | 3,0 | 31,1 |
| traces | 2,0 | 32,0 | 4,0 | 290,0 |
| trace | 2,0 | 10,7 | 4,0 | 56,7 |
| sessions | 2,0 | 22,3 | 3,0 | 154,6 |
| session | 2,0 | 49,1 | 4,0 | 118,3 |
| prompts | 2,0 | 7,1 | 5,0 | 19,7 |
| datasets | 2,0 | 6,5 | 4,0 | 22,7 |
| data-sets | 2,0 | 7,5 | 5,0 | 17,4 |
| runs | 2,0 | 16,1 | 4,0 | 120,0 |
| sweeps | 2,0 | 7,1 | 4,0 | 18,9 |
| sandboxes | 2,0 | 7,7 | 4,0 | 20,8 |
| settings | 2,0 | 5,3 | 4,0 | 27,2 |
| lineage | 1,0 | 3,0 | 2,0 | 19,1 |

## Banco por rota (passada de perfil)

| Rota | Tempo (ms) | SQL | SQL (ms) | ClickHouse | ClickHouse (ms) | Resposta (KB) |
|---|---:|---:|---:|---:|---:|---:|
| sessao | 46,4 | 2,0 | 1,4 | 2,0 | 41,3 | 20,8 |
| visao-geral | 38,0 | 1,0 | 0,79 | 2,0 | 34,9 | 0,358 |
| traces | 30,1 | 2,0 | 1,5 | 1,0 | 24,3 | 49,2 |
| traces-24h | 28,3 | 2,0 | 1,5 | 1,0 | 22,7 | 49,2 |
| sessoes | 19,4 | 1,0 | 0,8 | 1,0 | 16,1 | 8,6 |
| runs | 14,2 | 2,0 | 1,3 | 1,0 | 7,8 | 19,4 |
| run-metricas | 12,2 | 2,0 | 1,1 | 1,0 | 6,7 | 52,3 |
| run | 7,1 | 2,0 | 1,1 | 1,0 | 3,0 | 0,479 |
| trace | 6,9 | 2,0 | 1,1 | 1,0 | 3,2 | 15,8 |
| dataset | 4,2 | 4,0 | 1,7 | 0 | 0 | 61,4 |
| drift | 2,7 | 3,0 | 1,1 | 0 | 0 | 0,043 |
| modelos | 2,7 | 2,0 | 0,95 | 0 | 0 | 0,0303 |
| prompts | 2,6 | 3,0 | 1,1 | 0 | 0 | 0,102 |
| gateway-provedores | 2,5 | 2,0 | 0,93 | 0 | 0 | 2,1 |
| auth-me | 2,4 | 2,0 | 0,96 | 0 | 0 | 0,273 |
| datasets | 2,4 | 2,0 | 0,97 | 0 | 0 | 0,297 |
| experimentos | 2,2 | 2,0 | 0,88 | 0 | 0 | 0,0117 |
| gateway-logs | 2,2 | 2,0 | 0,92 | 0 | 0 | 0,0205 |
| anotacoes | 2,1 | 2,0 | 0,93 | 0 | 0 | 0,0303 |
| alertas | 2,1 | 2,0 | 0,91 | 0 | 0 | 0,0303 |
| gateway-stats | 1,7 | 1,1 | 0,5 | 0 | 0 | 1,6 |

## Comandos que mais pesam (passada de perfil)

| Fase | Banco | Vezes | Total (ms) | Maior (ms) | Comando |
|---|---|---:|---:|---:|---|
| carga-otlp | clickhouse | 1 871 | 316 520 | 281,3 | `INSERT 'matrix_perf'.'spans'` |
| carga-chat-miss | sql | 6 949 | 91 659 | 198,7 | `INSERT INTO gateway_rate_windows (project_id, scope, window_start, request_count, token_count) VALUES (…) ON CONFLICT (project_id, scope, window_start) DO UPDATE SET request_count ` |
| carga-chat-hit | sql | 6 669 | 87 899 | 171,5 | `INSERT INTO gateway_rate_windows (project_id, scope, window_start, request_count, token_count) VALUES (…) ON CONFLICT (project_id, scope, window_start) DO UPDATE SET request_count ` |
| carga-stream | sql | 5 938 | 82 839 | 190,8 | `INSERT INTO gateway_rate_windows (project_id, scope, window_start, request_count, token_count) VALUES (…) ON CONFLICT (project_id, scope, window_start) DO UPDATE SET request_count ` |
| carga-chat-miss | sql | 6 949 | 58 340 | 124,9 | `UPDATE gateway_rate_windows SET token_count=CASE WHEN (gateway_rate_windows.token_count + %(token_count_1)s::BIGINT < %(param_1)s::BIGINT) THEN %(param_2)s::INTEGER ELSE gateway_ra` |
| carga-chat-hit | sql | 6 669 | 57 557 | 118,2 | `UPDATE gateway_rate_windows SET token_count=CASE WHEN (gateway_rate_windows.token_count + %(token_count_1)s::BIGINT < %(param_1)s::BIGINT) THEN %(param_2)s::INTEGER ELSE gateway_ra` |
| carga-stream | sql | 5 938 | 51 452 | 109,3 | `UPDATE gateway_rate_windows SET token_count=CASE WHEN (gateway_rate_windows.token_count + %(token_count_1)s::BIGINT < %(param_1)s::BIGINT) THEN %(param_2)s::INTEGER ELSE gateway_ra` |
| carga-chat-miss | sql | 6 949 | 14 696 | 62,1 | `SELECT api_keys.id, api_keys.project_id, api_keys.prefix, api_keys.key_hash, api_keys.created_at, api_keys.last_used_at, api_keys.revoked_at, api_keys.name, api_keys.scopes, api_ke` |
| carga-stream | sql | 5 938 | 14 418 | 65,7 | `SELECT api_keys.id, api_keys.project_id, api_keys.prefix, api_keys.key_hash, api_keys.created_at, api_keys.last_used_at, api_keys.revoked_at, api_keys.name, api_keys.scopes, api_ke` |
| carga-chat-hit | sql | 6 669 | 14 311 | 59,8 | `SELECT api_keys.id, api_keys.project_id, api_keys.prefix, api_keys.key_hash, api_keys.created_at, api_keys.last_used_at, api_keys.revoked_at, api_keys.name, api_keys.scopes, api_ke` |
| carga-stream | sql | 5 938 | 14 079 | 67,5 | `INSERT INTO gateway_requests (id, project_id, ts, route, model, provider, status, latency_ms, input_tokens, output_tokens, cost_usd, cache_hit, simulated, error_sanitized, ttft_ms,` |
| carga-chat-hit | sql | 6 669 | 13 963 | 60,0 | `INSERT INTO gateway_requests (id, project_id, ts, route, model, provider, status, latency_ms, input_tokens, output_tokens, cost_usd, cache_hit, simulated, error_sanitized, ttft_ms,` |
| carga-chat-miss | sql | 6 949 | 13 886 | 49,1 | `INSERT INTO gateway_requests (id, project_id, ts, route, model, provider, status, latency_ms, input_tokens, output_tokens, cost_usd, cache_hit, simulated, error_sanitized, ttft_ms,` |
| carga-otlp | sql | 1 871 | 12 684 | 25,1 | `SELECT rules.id, rules.project_id, rules.name, rules.enabled, rules.condition, rules.actions, rules.dataset_id, rules.webhook, rules.created_at FROM rules WHERE rules.project_id = ` |
| carga-otlp | sql | 1 870 | 10 699 | 61,9 | `SELECT api_keys.id, api_keys.project_id, api_keys.prefix, api_keys.key_hash, api_keys.created_at, api_keys.last_used_at, api_keys.revoked_at, api_keys.name, api_keys.scopes, api_ke` |
| gravacao | clickhouse | 160,0 | 9 925 | 71,7 | `INSERT 'matrix_perf'.'run_metrics'` |
| gravacao | clickhouse | 40,0 | 3 884 | 213,2 | `INSERT 'matrix_perf'.'spans'` |
| leituras | clickhouse | 96,0 | 2 318 | 29,1 | `SELECT trace_id, toUnixTimestamp64Micro(min(start_time)) AS ts, toUnixTimestamp64Micro(max(end_time)) AS te, count() AS span_count, sumIf(input_tokens, kind IN ('EMBEDDING', 'LLM')` |
| leituras | clickhouse | 64,0 | 1 022 | 18,9 | `SELECT sid, argMinIf(uid, tuple(ts, trace_id), uid != '') AS user_id, count() AS trace_count, min(ts) AS first_seen, max(te) AS last_seen, sum(cost) AS total_cost FROM ( SELECT tra` |
| carga-chat-miss | clickhouse | 75,0 | 731,5 | 61,7 | `INSERT 'matrix_perf'.'spans'` |
| carga-stream | clickhouse | 74,0 | 712,9 | 21,3 | `INSERT 'matrix_perf'.'spans'` |
| telas | sql | 469,0 | 712,9 | 6,9 | `SELECT web_sessions.id, web_sessions.user_id, web_sessions.created_at, web_sessions.last_seen_at, web_sessions.expires_at, web_sessions.revoked_at, web_sessions.user_agent, web_ses` |
| carga-chat-hit | clickhouse | 75,0 | 690,5 | 17,9 | `INSERT 'matrix_perf'.'spans'` |
| leituras | clickhouse | 32,0 | 630,7 | 23,5 | `SELECT model, count() AS calls, sum(cost_usd) AS model_cost FROM ( SELECT project_id, trace_id, span_id, parent_span_id, name, kind, start_time, end_time, status, model, input_toke` |
| navegador | sql | 195,0 | 559,7 | 10,2 | `SELECT web_sessions.id, web_sessions.user_id, web_sessions.created_at, web_sessions.last_seen_at, web_sessions.expires_at, web_sessions.revoked_at, web_sessions.user_agent, web_ses` |

## Funções no topo: API · gravação

| Função | No topo | Em qualquer ponto |
|---|---:|---:|
| `socket.py:SocketIO.readinto` | 79,0 % | 79,0 % |
| `psycopg/connection.py:Connection.wait` | 6,2 % | 8,3 % |
| `psycopg/_connection_base.py:BaseConnection._exec_command` | 1,4 % | 1,4 % |
| `http/client.py:HTTPConnection.send` | 1,0 % | 1,0 % |
| `json/encoder.py:JSONEncoder.iterencode` | 0,57 % | 0,57 % |
| `pydantic/main.py:BaseModel.__init__` | 0,51 % | 0,57 % |
| `psycopg/_cursor_base.py:BaseCursor._send_query_prepared` | 0,42 % | 0,42 % |
| `urllib3/util/wait.py:poll_wait_for_socket.do_poll` | 0,42 % | 0,42 % |
| `<frozen importlib._bootstrap_external>:FileLoader.get_data` | 0,39 % | 0,39 % |
| `matrix_server/domain/spans.py:_iso_utc` | 0,33 % | 0,39 % |
| `json/encoder.py:JSONEncoder.__init__` | 0,33 % | 0,33 % |
| `matrix_server/ingest/otlp.py:_proto_value` | 0,33 % | 0,33 % |

## Funções no topo: API · leituras

| Função | No topo | Em qualquer ponto |
|---|---:|---:|
| `socket.py:SocketIO.readinto` | 71,4 % | 71,4 % |
| `psycopg/connection.py:Connection.wait` | 13,8 % | 17,2 % |
| `psycopg/_connection_base.py:BaseConnection._exec_command` | 2,5 % | 2,5 % |
| `http/client.py:HTTPConnection.send` | 1,5 % | 1,5 % |
| `clickhouse_connect/driver/httputil.py:ResponseSource.__init__.zstd_decompress` | 0,69 % | 0,69 % |
| `uuid.py:uuid4` | 0,61 % | 0,61 % |
| `psycopg/_cursor_base.py:BaseCursor._execute_send` | 0,54 % | 0,54 % |
| `urllib3/util/wait.py:poll_wait_for_socket.do_poll` | 0,46 % | 0,46 % |
| `matrix_server/runs/store.py:ClickHouseMetricStore.read_series` | 0,31 % | 3,8 % |
| `psycopg/_cursor_base.py:BaseCursor._maybe_prepare_gen` | 0,31 % | 0,84 % |
| `matrix_server/api/runs.py:_iso` | 0,31 % | 0,31 % |
| `clickhouse_connect/driver/_backend/httpcommon.py:is_columns_only_query` | 0,23 % | 0,23 % |

## Funções no topo: API · telas da web

| Função | No topo | Em qualquer ponto |
|---|---:|---:|
| `psycopg/connection.py:Connection.wait` | 29,5 % | 44,8 % |
| `socket.py:SocketIO.readinto` | 19,5 % | 19,5 % |
| `psycopg/_connection_base.py:BaseConnection._connect_gen` | 16,1 % | 16,7 % |
| `psycopg/_connection_base.py:BaseConnection._exec_command` | 10,4 % | 10,4 % |
| `selectors.py:KqueueSelector.select` | 5,3 % | 5,3 % |
| `psycopg/_cursor_base.py:BaseCursor._maybe_prepare_gen` | 3,4 % | 5,5 % |
| `psycopg/_cursor_base.py:BaseCursor._execute_send` | 2,1 % | 2,1 % |
| `selectors.py:KqueueSelector.unregister` | 0,98 % | 0,98 % |
| `selectors.py:KqueueSelector.register` | 0,89 % | 0,89 % |
| `matrix_server/api/runs.py:_iso` | 0,62 % | 0,8 % |
| `http/client.py:HTTPConnection.send` | 0,62 % | 0,62 % |
| `clickhouse_connect/driver/httputil.py:ResponseSource.__init__.zstd_decompress` | 0,53 % | 0,53 % |

## Funções no topo: API · com o worker

| Função | No topo | Em qualquer ponto |
|---|---:|---:|
| `psycopg/connection.py:Connection.wait` | 64,1 % | 81,2 % |
| `psycopg/_connection_base.py:BaseConnection._exec_command` | 12,5 % | 12,5 % |
| `fastapi/routing.py:_get_fastapi_scope` | 3,1 % | 3,1 % |
| `uuid.py:uuid4` | 3,1 % | 3,1 % |
| `sqlalchemy/engine/base.py:Connection._execute_clauseelement` | 1,6 % | 68,8 % |
| `psycopg/_cursor_base.py:BaseCursor._maybe_prepare_gen` | 1,6 % | 4,7 % |
| `fastapi/routing.py:_EffectiveRouteContext.matches` | 1,6 % | 1,6 % |
| `matrix_server/evals/runner.py:with_provenance` | 1,6 % | 1,6 % |
| `psycopg/_cursor_base.py:BaseCursor._execute_send` | 1,6 % | 1,6 % |
| `psycopg/_cursor_base.py:BaseCursor._send_query_prepared` | 1,6 % | 1,6 % |
| `sqlalchemy/engine/base.py:Connection._invoke_before_exec_event` | 1,6 % | 1,6 % |
| `sqlalchemy/orm/context.py:QueryContext.__init__` | 1,6 % | 1,6 % |

## Funções no topo: API · gateway sem cache

| Função | No topo | Em qualquer ponto |
|---|---:|---:|
| `threading.py:Condition.wait` | 42,5 % | 42,5 % |
| `psycopg/connection.py:Connection.wait` | 42,0 % | 50,7 % |
| `psycopg/_connection_base.py:BaseConnection._exec_command` | 6,6 % | 6,6 % |
| `psycopg/_cursor_base.py:BaseCursor._maybe_prepare_gen` | 3,1 % | 4,5 % |
| `psycopg/_cursor_base.py:BaseCursor._send_query_prepared` | 0,94 % | 0,94 % |
| `psycopg/_cursor_base.py:BaseCursor._execute_send` | 0,43 % | 0,43 % |
| `psycopg/_connection_base.py:BaseConnection._connect_gen` | 0,31 % | 0,33 % |
| `random.py:SystemRandom.randbytes` | 0,26 % | 0,26 % |
| `uuid.py:uuid4` | 0,23 % | 0,23 % |
| `selectors.py:KqueueSelector.select` | 0,19 % | 0,19 % |
| `fastapi/routing.py:_get_fastapi_scope` | 0,09 % | 0,09 % |
| `socket.py:SocketIO.readinto` | 0,09 % | 0,09 % |

## Funções no topo: API · gateway com cache

| Função | No topo | Em qualquer ponto |
|---|---:|---:|
| `threading.py:Condition.wait` | 42,7 % | 42,7 % |
| `psycopg/connection.py:Connection.wait` | 41,5 % | 49,3 % |
| `psycopg/_connection_base.py:BaseConnection._exec_command` | 6,3 % | 6,3 % |
| `psycopg/_cursor_base.py:BaseCursor._maybe_prepare_gen` | 3,1 % | 4,5 % |
| `psycopg/_cursor_base.py:BaseCursor._send_query_prepared` | 0,85 % | 0,85 % |
| `psycopg/_connection_base.py:BaseConnection._connect_gen` | 0,57 % | 0,6 % |
| `psycopg/_cursor_base.py:BaseCursor._execute_send` | 0,45 % | 0,45 % |
| `random.py:SystemRandom.randbytes` | 0,37 % | 0,37 % |
| `selectors.py:KqueueSelector.select` | 0,28 % | 0,28 % |
| `uuid.py:uuid4` | 0,24 % | 0,24 % |
| `fastapi/routing.py:_get_fastapi_scope` | 0,12 % | 0,12 % |
| `fastapi/routing.py:_restore_fastapi_scope_key` | 0,08 % | 0,08 % |

## Funções no topo: API · gateway em stream

| Função | No topo | Em qualquer ponto |
|---|---:|---:|
| `threading.py:Condition.wait` | 41,0 % | 41,0 % |
| `psycopg/connection.py:Connection.wait` | 40,0 % | 48,8 % |
| `psycopg/_connection_base.py:BaseConnection._exec_command` | 7,0 % | 7,0 % |
| `psycopg/_cursor_base.py:BaseCursor._maybe_prepare_gen` | 3,5 % | 5,0 % |
| `psycopg/_connection_base.py:BaseConnection._connect_gen` | 0,8 % | 0,83 % |
| `psycopg/_cursor_base.py:BaseCursor._send_query_prepared` | 0,8 % | 0,8 % |
| `psycopg/_cursor_base.py:BaseCursor._execute_send` | 0,69 % | 0,69 % |
| `selectors.py:KqueueSelector.select` | 0,45 % | 0,45 % |
| `uuid.py:uuid4` | 0,42 % | 0,42 % |
| `random.py:SystemRandom.randbytes` | 0,32 % | 0,32 % |
| `uvicorn/protocols/http/httptools_impl.py:RequestResponseCycle.send` | 0,14 % | 0,15 % |
| `fastapi/routing.py:_get_fastapi_scope` | 0,14 % | 0,14 % |

## Funções no topo: API · ingestão OTLP

| Função | No topo | Em qualquer ponto |
|---|---:|---:|
| `socket.py:SocketIO.readinto` | 74,2 % | 74,2 % |
| `psycopg/_connection_base.py:BaseConnection._exec_command` | 3,8 % | 3,8 % |
| `threading.py:Condition.wait` | 3,3 % | 3,3 % |
| `psycopg/_connection_base.py:BaseConnection._connect_gen` | 2,6 % | 2,7 % |
| `psycopg/connection.py:Connection.wait` | 2,3 % | 6,2 % |
| `http/client.py:HTTPConnection.send` | 1,9 % | 2,7 % |
| `threading.py:Condition.__enter__` | 1,8 % | 1,8 % |
| `psycopg/_cursor_base.py:BaseCursor._maybe_prepare_gen` | 1,5 % | 2,0 % |
| `queue.py:Queue.qsize` | 0,86 % | 0,86 % |
| `selectors.py:KqueueSelector.select` | 0,78 % | 0,78 % |
| `urllib3/util/connection.py:create_connection` | 0,54 % | 0,83 % |
| `psycopg/_cursor_base.py:BaseCursor._execute_send` | 0,52 % | 0,52 % |

## Funções no topo: Worker

| Função | No topo | Em qualquer ponto |
|---|---:|---:|
| `psycopg/connection.py:Connection.wait` | 19,9 % | 30,2 % |
| `<frozen importlib._bootstrap_external>:FileLoader.get_data` | 9,1 % | 9,1 % |
| `<frozen importlib._bootstrap>:_call_with_frames_removed` | 6,7 % | 38,1 % |
| `<frozen importlib._bootstrap_external>:_path_stat` | 6,2 % | 6,2 % |
| `psycopg/_connection_base.py:BaseConnection._exec_command` | 5,6 % | 5,6 % |
| `matrix_server/drift/stats.py:_ks_exact` | 3,2 % | 3,2 % |
| `matrix_server/drift/text.py:words` | 2,0 % | 2,0 % |
| `<string>:<module>` | 1,8 % | 1,8 % |
| `psycopg/_cursor_base.py:BaseCursor._execute_send` | 1,5 % | 1,5 % |
| `numpy/lib/_function_base_impl.py:_quantile` | 1,2 % | 1,8 % |
| `psycopg/_connection_base.py:BaseConnection._connect_gen` | 1,2 % | 1,2 % |
| `psycopg/_cursor_base.py:BaseCursor._maybe_prepare_gen` | 0,88 % | 2,4 % |

## Funções no topo: Web (Next.js no servidor)

| Função | No topo | Em qualquer ponto |
|---|---:|---:|
| `(garbage collector)` | 5,1 % | 5,1 % |
| `(program)` | 4,6 % | 4,6 % |
| `node:fs:readFileSync` | 3,1 % | 3,1 % |
| `…xt/dist/compiled/next-server/app-page-turbo.runtime.prod.js:(anônima)` | 3,0 % | 21,7 % |
| `node:internal/process/task_queues:processTicksAndRejections` | 2,6 % | 46,4 % |
| `…/server/chunks/ssr/[root-of-the-server]__16f1n-44h_53_._.js:(anônima)` | 2,0 % | 6,2 % |
| `next/dist/server/base-server.js:handleRequestImpl` | 1,6 % | 5,3 % |
| `node:internal/modules/cjs/loader:wrapSafe` | 1,6 % | 1,6 % |
| `node:internal/stream_base_commons:writevGeneric` | 1,5 % | 1,6 % |
| `…xt/dist/compiled/next-server/app-page-turbo.runtime.prod.js:e` | 1,5 % | 4,5 % |
| `node:internal/worker/js_transferable:structuredClone` | 1,4 % | 1,4 % |
| `next/dist/server/lib/router-utils/resolve-routes.js:handleRoute` | 1,2 % | 3,4 % |

## Funções no topo: Web (navegador)

| Função | No topo | Em qualquer ponto |
|---|---:|---:|
| `(program)` | 72,7 % | 72,7 % |
| `fetch` | 4,0 % | 4,0 % |
| `(garbage collector)` | 3,0 % | 3,0 % |
| `/_next/static/chunks/2-oqhxvqwfls1.js:a` | 1,4 % | 1,8 % |
| `/_next/static/chunks/2-oqhxvqwfls1.js:(anônima)` | 0,98 % | 4,5 % |
| `/_next/static/chunks/2-oqhxvqwfls1.js:push.Object.defineProperty.value` | 0,87 % | 0,98 % |
| `/_next/static/chunks/2-oqhxvqwfls1.js:ao` | 0,82 % | 3,2 % |
| `/_next/static/chunks/1w998bag4a2ul.js:(anônima)` | 0,79 % | 8,8 % |
| `URL` | 0,67 % | 0,67 % |
| `/_next/static/chunks/2mq-pu4_mzyzw.js:(anônima)` | 0,6 % | 0,6 % |
| `/_next/static/chunks/2-oqhxvqwfls1.js:x` | 0,57 % | 1,6 % |
| `(anônima)` | 0,55 % | 0,84 % |
