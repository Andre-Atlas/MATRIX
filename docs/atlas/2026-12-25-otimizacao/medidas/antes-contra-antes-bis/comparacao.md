# Antes e depois: `antes` contra `antes-bis`

Resumo: 216 dentro do ruído, 3 melhorou.

Ganho positivo é sempre melhora. Só conta quando as faixas das rodadas não se tocam e a mediana muda 5 % ou mais.

| Fluxo | Métrica | Antes | Depois | Ganho | Ruído antes / depois | Veredito |
|---|---|---:|---:|---:|---:|---|
| carga | `carga.stream.c64.p50` (ms) | 162,0 | 149,5 | +7,7 % | 10,0 % / 2,3 % | melhorou |
| carga | `carga.stream.c64.p99` (ms) | 1 154 | 246,8 | +78,6 % | 110,9 % / 3,7 % | melhorou |
| carga | `carga.stream.c64.rps` (req/s) | 288,5 | 418,5 | +45,1 % | 66,7 % / 2,1 % | melhorou |
| SDK | `sdk.python.metrica_us` (µs) | 0,307 | 0,306 | +0,5 % | 7,3 % / 6,0 % | dentro do ruído |
| SDK | `sdk.python.span_llm_us` (µs) | 13,1 | 12,8 | +2,4 % | 7,0 % / 4,4 % | dentro do ruído |
| SDK | `sdk.python.span_vazio_us` (µs) | 9,0 | 9,3 | -2,8 % | 6,0 % / 5,1 % | dentro do ruído |
| SDK | `sdk.typescript.span_llm_us` (µs) | 1,4 | 1,4 | +0,6 % | 6,9 % / 4,6 % | dentro do ruído |
| carga | `carga.chat-hit.c1.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-hit.c1.p50` (ms) | 4,5 | 4,5 | +0,4 % | 10,4 % / 8,9 % | dentro do ruído |
| carga | `carga.chat-hit.c1.p99` (ms) | 10,0 | 9,5 | +4,7 % | 6,5 % / 14,5 % | dentro do ruído |
| carga | `carga.chat-hit.c1.rps` (req/s) | 210,5 | 207,2 | -1,6 % | 10,6 % / 11,4 % | dentro do ruído |
| carga | `carga.chat-hit.c16.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-hit.c16.p50` (ms) | 30,5 | 30,1 | +1,2 % | 4,1 % / 1,6 % | dentro do ruído |
| carga | `carga.chat-hit.c16.p99` (ms) | 94,4 | 91,2 | +3,4 % | 11,2 % / 11,8 % | dentro do ruído |
| carga | `carga.chat-hit.c16.rps` (req/s) | 464,0 | 470,8 | +1,5 % | 4,2 % / 1,6 % | dentro do ruído |
| carga | `carga.chat-hit.c64.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-hit.c64.p50` (ms) | 140,0 | 138,4 | +1,2 % | 5,0 % / 35,9 % | dentro do ruído |
| carga | `carga.chat-hit.c64.p99` (ms) | 236,4 | 234,9 | +0,7 % | 11,1 % / 152,0 % | dentro do ruído |
| carga | `carga.chat-hit.c64.rps` (req/s) | 448,1 | 453,4 | +1,2 % | 3,8 % / 41,3 % | dentro do ruído |
| carga | `carga.chat-miss.c1.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-miss.c1.p50` (ms) | 4,4 | 4,5 | -0,9 % | 14,0 % / 10,1 % | dentro do ruído |
| carga | `carga.chat-miss.c1.p99` (ms) | 10,3 | 10,1 | +2,4 % | 6,6 % / 6,8 % | dentro do ruído |
| carga | `carga.chat-miss.c1.rps` (req/s) | 212,7 | 215,5 | +1,3 % | 14,5 % / 11,0 % | dentro do ruído |
| carga | `carga.chat-miss.c16.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-miss.c16.p50` (ms) | 31,4 | 31,0 | +1,1 % | 4,1 % / 3,3 % | dentro do ruído |
| carga | `carga.chat-miss.c16.p99` (ms) | 90,5 | 88,3 | +2,4 % | 10,1 % / 4,3 % | dentro do ruído |
| carga | `carga.chat-miss.c16.rps` (req/s) | 456,5 | 460,3 | +0,8 % | 3,5 % / 1,4 % | dentro do ruído |
| carga | `carga.chat-miss.c64.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-miss.c64.p50` (ms) | 141,4 | 139,6 | +1,3 % | 50,3 % / 2,2 % | dentro do ruído |
| carga | `carga.chat-miss.c64.p99` (ms) | 240,5 | 232,2 | +3,5 % | 677,0 % / 3,1 % | dentro do ruído |
| carga | `carga.chat-miss.c64.rps` (req/s) | 441,8 | 450,2 | +1,9 % | 60,2 % / 1,6 % | dentro do ruído |
| carga | `carga.otlp.c1.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.otlp.c1.p50` (ms) | 65,7 | 65,8 | -0,2 % | 3,5 % / 1,2 % | dentro do ruído |
| carga | `carga.otlp.c1.p99` (ms) | 75,0 | 76,1 | -1,4 % | 7,5 % / 4,4 % | dentro do ruído |
| carga | `carga.otlp.c1.rps` (req/s) | 15,0 | 15,0 | +0,0 % | 1,3 % / 1,3 % | dentro do ruído |
| carga | `carga.otlp.c16.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.otlp.c16.p50` (ms) | 219,1 | 216,4 | +1,2 % | 2,3 % / 3,1 % | dentro do ruído |
| carga | `carga.otlp.c16.p99` (ms) | 268,8 | 268,6 | +0,1 % | 4,5 % / 1,7 % | dentro do ruído |
| carga | `carga.otlp.c16.rps` (req/s) | 73,2 | 75,2 | +2,7 % | 3,7 % / 3,2 % | dentro do ruído |
| carga | `carga.otlp.c64.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.otlp.c64.p50` (ms) | 431,2 | 430,3 | +0,2 % | 1,2 % / 1,4 % | dentro do ruído |
| carga | `carga.otlp.c64.p99` (ms) | 510,6 | 511,5 | -0,2 % | 1,3 % / 2,2 % | dentro do ruído |
| carga | `carga.otlp.c64.rps` (req/s) | 167,5 | 171,8 | +2,6 % | 3,9 % / 3,5 % | dentro do ruído |
| carga | `carga.stream.c1.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.stream.c1.p50` (ms) | 4,5 | 4,6 | -3,6 % | 13,9 % / 6,7 % | dentro do ruído |
| carga | `carga.stream.c1.p99` (ms) | 10,8 | 12,1 | -11,7 % | 12,8 % / 119,9 % | dentro do ruído |
| carga | `carga.stream.c1.rps` (req/s) | 214,0 | 199,5 | -6,8 % | 14,8 % / 40,5 % | dentro do ruído |
| carga | `carga.stream.c16.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.stream.c16.p50` (ms) | 33,5 | 33,3 | +0,7 % | 4,5 % / 1,5 % | dentro do ruído |
| carga | `carga.stream.c16.p99` (ms) | 94,6 | 95,4 | -0,8 % | 7,9 % / 11,5 % | dentro do ruído |
| carga | `carga.stream.c16.rps` (req/s) | 426,7 | 431,5 | +1,1 % | 5,0 % / 2,4 % | dentro do ruído |
| carga | `carga.stream.c64.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| gravação | `gravacao.dataset.ms_por_item` (ms) | 5,0 | 4,7 | +5,7 % | 46,1 % / 50,1 % | dentro do ruído |
| gravação | `gravacao.metricas.pontos_por_s` (pontos/s) | 3 514 | 3 513 | +0,0 % | 3,5 % / 40,2 % | dentro do ruído |
| gravação | `gravacao.otlp.spans_por_s` (spans/s) | 7 889 | 7 962 | +0,9 % | 24,3 % / 25,5 % | dentro do ruído |
| leituras | `leitura.alertas.p50` (ms) | 2,2 | 2,2 | +0,0 % | 11,5 % / 14,4 % | dentro do ruído |
| leituras | `leitura.alertas.p95` (ms) | 2,4 | 2,4 | +1,0 % | 12,1 % / 49,5 % | dentro do ruído |
| leituras | `leitura.anotacoes.p50` (ms) | 2,2 | 2,3 | -1,4 % | 16,3 % / 10,6 % | dentro do ruído |
| leituras | `leitura.anotacoes.p95` (ms) | 2,6 | 2,5 | +3,9 % | 17,6 % / 16,4 % | dentro do ruído |
| leituras | `leitura.auth-me.p50` (ms) | 3,7 | 3,3 | +10,9 % | 39,1 % / 32,7 % | dentro do ruído |
| leituras | `leitura.auth-me.p95` (ms) | 4,2 | 3,7 | +12,8 % | 105,7 % / 42,0 % | dentro do ruído |
| leituras | `leitura.dataset.p50` (ms) | 4,3 | 4,2 | +2,2 % | 10,9 % / 46,9 % | dentro do ruído |
| leituras | `leitura.dataset.p95` (ms) | 6,6 | 5,6 | +15,2 % | 64,2 % / 44,8 % | dentro do ruído |
| leituras | `leitura.datasets.p50` (ms) | 2,4 | 2,5 | -1,8 % | 15,9 % / 6,9 % | dentro do ruído |
| leituras | `leitura.datasets.p95` (ms) | 3,2 | 3,4 | -6,4 % | 22,5 % / 27,9 % | dentro do ruído |
| leituras | `leitura.drift.p50` (ms) | 2,8 | 2,7 | +2,5 % | 35,2 % / 37,9 % | dentro do ruído |
| leituras | `leitura.drift.p95` (ms) | 3,0 | 3,0 | -2,6 % | 47,9 % / 60,2 % | dentro do ruído |
| leituras | `leitura.experimentos.p50` (ms) | 2,3 | 2,4 | -0,5 % | 14,1 % / 31,3 % | dentro do ruído |
| leituras | `leitura.experimentos.p95` (ms) | 2,7 | 2,6 | +0,9 % | 46,2 % / 24,8 % | dentro do ruído |
| leituras | `leitura.gateway-logs.p50` (ms) | 2,3 | 2,3 | +2,5 % | 14,4 % / 18,7 % | dentro do ruído |
| leituras | `leitura.gateway-logs.p95` (ms) | 2,6 | 2,4 | +5,7 % | 42,8 % / 27,8 % | dentro do ruído |
| leituras | `leitura.gateway-provedores.p50` (ms) | 2,7 | 2,6 | +3,6 % | 11,1 % / 16,7 % | dentro do ruído |
| leituras | `leitura.gateway-provedores.p95` (ms) | 3,0 | 2,9 | +1,3 % | 31,4 % / 29,6 % | dentro do ruído |
| leituras | `leitura.gateway-stats.p50` (ms) | 1,6 | 1,7 | -7,3 % | 15,2 % / 17,3 % | dentro do ruído |
| leituras | `leitura.gateway-stats.p95` (ms) | 1,9 | 1,9 | +0,9 % | 35,5 % / 29,7 % | dentro do ruído |
| leituras | `leitura.modelos.p50` (ms) | 2,4 | 2,5 | -3,6 % | 17,7 % / 18,0 % | dentro do ruído |
| leituras | `leitura.modelos.p95` (ms) | 2,6 | 2,8 | -9,0 % | 13,4 % / 44,8 % | dentro do ruído |
| leituras | `leitura.prompts.p50` (ms) | 2,7 | 2,9 | -7,5 % | 14,3 % / 45,8 % | dentro do ruído |
| leituras | `leitura.prompts.p95` (ms) | 3,4 | 3,4 | +1,2 % | 44,9 % / 45,8 % | dentro do ruído |
| leituras | `leitura.run-metricas.p50` (ms) | 12,3 | 12,7 | -2,8 % | 12,7 % / 9,8 % | dentro do ruído |
| leituras | `leitura.run-metricas.p95` (ms) | 15,1 | 13,4 | +11,0 % | 15,7 % / 9,1 % | dentro do ruído |
| leituras | `leitura.run.p50` (ms) | 7,0 | 7,4 | -5,5 % | 4,9 % / 24,2 % | dentro do ruído |
| leituras | `leitura.run.p95` (ms) | 8,0 | 8,5 | -5,7 % | 13,2 % / 16,6 % | dentro do ruído |
| leituras | `leitura.runs.p50` (ms) | 13,5 | 14,2 | -4,9 % | 5,8 % / 9,5 % | dentro do ruído |
| leituras | `leitura.runs.p95` (ms) | 14,7 | 15,9 | -8,6 % | 20,9 % / 16,6 % | dentro do ruído |
| leituras | `leitura.sessao.p50` (ms) | 45,8 | 46,4 | -1,2 % | 4,5 % / 2,9 % | dentro do ruído |
| leituras | `leitura.sessao.p95` (ms) | 51,1 | 49,4 | +3,3 % | 8,0 % / 7,7 % | dentro do ruído |
| leituras | `leitura.sessoes.p50` (ms) | 19,5 | 19,1 | +1,9 % | 5,1 % / 4,7 % | dentro do ruído |
| leituras | `leitura.sessoes.p95` (ms) | 21,0 | 21,0 | +0,0 % | 6,8 % / 9,7 % | dentro do ruído |
| leituras | `leitura.trace.p50` (ms) | 7,7 | 7,9 | -2,1 % | 12,3 % / 11,5 % | dentro do ruído |
| leituras | `leitura.trace.p95` (ms) | 8,8 | 8,9 | -0,8 % | 31,2 % / 10,0 % | dentro do ruído |
| leituras | `leitura.traces-24h.p50` (ms) | 27,4 | 27,4 | +0,3 % | 5,0 % / 7,3 % | dentro do ruído |
| leituras | `leitura.traces-24h.p95` (ms) | 31,9 | 32,9 | -3,1 % | 11,8 % / 12,2 % | dentro do ruído |
| leituras | `leitura.traces.p50` (ms) | 28,2 | 28,8 | -2,0 % | 7,0 % / 1,7 % | dentro do ruído |
| leituras | `leitura.traces.p95` (ms) | 32,0 | 33,4 | -4,1 % | 8,2 % / 7,8 % | dentro do ruído |
| leituras | `leitura.visao-geral.p50` (ms) | 37,5 | 37,1 | +1,3 % | 7,2 % / 4,5 % | dentro do ruído |
| leituras | `leitura.visao-geral.p95` (ms) | 40,3 | 39,4 | +2,2 % | 24,7 % / 9,0 % | dentro do ruído |
| memória | `api.partida.s` (s) | 1,3 | 1,1 | +13,7 % | 16,6 % / 17,7 % | dentro do ruído |
| memória | `memoria.api_mb` (MB) | 273,0 | 274,3 | -0,5 % | 7,9 % / 9,7 % | dentro do ruído |
| memória | `memoria.web_mb` (MB) | 276,0 | 275,8 | +0,1 % | 29,3 % / 27,7 % | dentro do ruído |
| memória | `memoria.worker_mb` (MB) | 150,9 | 150,9 | +0,0 % | 0,1 % / 0,5 % | dentro do ruído |
| navegador | `navegador.dataset.cls` (índice) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| navegador | `navegador.dataset.dom` (nós) | 2 182 | 2 182 | +0,0 % | 0 % / 0 % | dentro do ruído |
| navegador | `navegador.dataset.fcp` (ms) | 72,0 | 68,0 | +5,6 % | 11,1 % / 17,6 % | dentro do ruído |
| navegador | `navegador.dataset.layout` (ms) | 8,5 | 8,6 | -1,7 % | 45,1 % / 12,9 % | dentro do ruído |
| navegador | `navegador.dataset.lcp` (ms) | 72,0 | 68,0 | +5,6 % | 11,1 % / 17,6 % | dentro do ruído |
| navegador | `navegador.dataset.script` (ms) | 5,9 | 5,7 | +3,3 % | 4,4 % / 5,3 % | dentro do ruído |
| navegador | `navegador.experiments.cls` (índice) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| navegador | `navegador.experiments.dom` (nós) | 84,0 | 84,0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| navegador | `navegador.experiments.fcp` (ms) | 44,0 | 40,0 | +9,1 % | 36,4 % / 20,0 % | dentro do ruído |
| navegador | `navegador.experiments.layout` (ms) | 0,345 | 0,952 | -175,9 % | 95,1 % / 102,7 % | dentro do ruído |
| navegador | `navegador.experiments.lcp` (ms) | 44,0 | 40,0 | +9,1 % | 36,4 % / 20,0 % | dentro do ruído |
| navegador | `navegador.experiments.script` (ms) | 3,2 | 3,7 | -12,5 % | 120,9 % / 108,6 % | dentro do ruído |
| navegador | `navegador.gateway.cls` (índice) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| navegador | `navegador.gateway.dom` (nós) | 600,0 | 600,0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| navegador | `navegador.gateway.fcp` (ms) | 52,0 | 52,0 | +0,0 % | 15,4 % / 23,1 % | dentro do ruído |
| navegador | `navegador.gateway.layout` (ms) | 1,9 | 4,1 | -112,5 % | 174,6 % / 81,5 % | dentro do ruído |
| navegador | `navegador.gateway.lcp` (ms) | 52,0 | 52,0 | +0,0 % | 15,4 % / 23,1 % | dentro do ruído |
| navegador | `navegador.gateway.script` (ms) | 6,1 | 6,0 | +1,5 % | 102,5 % / 16,0 % | dentro do ruído |
| navegador | `navegador.lineage.cls` (índice) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| navegador | `navegador.lineage.dom` (nós) | 107,0 | 107,0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| navegador | `navegador.lineage.fcp` (ms) | 36,0 | 36,0 | +0,0 % | 33,3 % / 22,2 % | dentro do ruído |
| navegador | `navegador.lineage.layout` (ms) | 0,483 | 0,574 | -18,8 % | 254,7 % / 208,9 % | dentro do ruído |
| navegador | `navegador.lineage.lcp` (ms) | 36,0 | 36,0 | +0,0 % | 33,3 % / 22,2 % | dentro do ruído |
| navegador | `navegador.lineage.script` (ms) | 4,5 | 0,602 | +86,6 % | 25,7 % / 741,9 % | dentro do ruído |
| navegador | `navegador.models.cls` (índice) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| navegador | `navegador.models.dom` (nós) | 130,0 | 130,0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| navegador | `navegador.models.fcp` (ms) | 44,0 | 40,0 | +9,1 % | 27,3 % / 40,0 % | dentro do ruído |
| navegador | `navegador.models.layout` (ms) | 0,621 | 0,486 | +21,7 % | 233,8 % / 199,6 % | dentro do ruído |
| navegador | `navegador.models.lcp` (ms) | 44,0 | 40,0 | +9,1 % | 27,3 % / 40,0 % | dentro do ruído |
| navegador | `navegador.models.script` (ms) | 4,3 | 4,4 | -2,2 % | 104,2 % / 89,8 % | dentro do ruído |
| navegador | `navegador.overview.cls` (índice) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| navegador | `navegador.overview.dom` (nós) | 151,0 | 151,0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| navegador | `navegador.overview.fcp` (ms) | 44,0 | 40,0 | +9,1 % | 27,3 % / 30,0 % | dentro do ruído |
| navegador | `navegador.overview.layout` (ms) | 2,3 | 2,2 | +4,5 % | 93,8 % / 103,6 % | dentro do ruído |
| navegador | `navegador.overview.lcp` (ms) | 336,0 | 336,0 | +0,0 % | 1,2 % / 2,4 % | dentro do ruído |
| navegador | `navegador.overview.script` (ms) | 5,1 | 4,9 | +5,4 % | 28,4 % / 24,3 % | dentro do ruído |
| navegador | `navegador.run.cls` (índice) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| navegador | `navegador.run.dom` (nós) | 169,0 | 169,0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| navegador | `navegador.run.fcp` (ms) | 56,0 | 52,0 | +7,1 % | 21,4 % / 30,8 % | dentro do ruído |
| navegador | `navegador.run.layout` (ms) | 1,4 | 1,4 | +1,2 % | 98,8 % / 100,4 % | dentro do ruído |
| navegador | `navegador.run.lcp` (ms) | 56,0 | 52,0 | +7,1 % | 21,4 % / 30,8 % | dentro do ruído |
| navegador | `navegador.run.script` (ms) | 4,7 | 4,5 | +4,7 % | 99,9 % / 20,3 % | dentro do ruído |
| navegador | `navegador.trace.cls` (índice) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| navegador | `navegador.trace.dom` (nós) | 271,0 | 271,0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| navegador | `navegador.trace.fcp` (ms) | 56,0 | 52,0 | +7,1 % | 7,1 % / 7,7 % | dentro do ruído |
| navegador | `navegador.trace.layout` (ms) | 2,1 | 2,0 | +2,4 % | 86,0 % / 81,8 % | dentro do ruído |
| navegador | `navegador.trace.lcp` (ms) | 56,0 | 52,0 | +7,1 % | 7,1 % / 7,7 % | dentro do ruído |
| navegador | `navegador.trace.script` (ms) | 5,3 | 4,2 | +21,5 % | 21,3 % / 129,6 % | dentro do ruído |
| navegador | `navegador.traces.cls` (índice) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| navegador | `navegador.traces.dom` (nós) | 1 271 | 1 271 | +0,0 % | 0 % / 0 % | dentro do ruído |
| navegador | `navegador.traces.fcp` (ms) | 44,0 | 44,0 | +0,0 % | 18,2 % / 18,2 % | dentro do ruído |
| navegador | `navegador.traces.layout` (ms) | 7,1 | 7,5 | -5,1 % | 92,0 % / 62,5 % | dentro do ruído |
| navegador | `navegador.traces.lcp` (ms) | 352,0 | 352,0 | +0,0 % | 0 % / 1,1 % | dentro do ruído |
| navegador | `navegador.traces.script` (ms) | 9,9 | 0,857 | +91,3 % | 98,1 % / 1 160 % | dentro do ruído |
| navegador | `navegador.training.cls` (índice) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| navegador | `navegador.training.dom` (nós) | 870,0 | 870,0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| navegador | `navegador.training.fcp` (ms) | 128,0 | 140,0 | -9,4 % | 15,6 % / 8,6 % | dentro do ruído |
| navegador | `navegador.training.layout` (ms) | 3,7 | 3,7 | -0,8 % | 15,9 % / 15,6 % | dentro do ruído |
| navegador | `navegador.training.lcp` (ms) | 128,0 | 140,0 | -9,4 % | 15,6 % / 8,6 % | dentro do ruído |
| navegador | `navegador.training.script` (ms) | 4,9 | 4,7 | +2,8 % | 4,8 % / 5,5 % | dentro do ruído |
| telas | `tela.alerts.js` (KB gzip) | 180,7 | 180,7 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.alerts.p50` (ms) | 7,1 | 6,9 | +2,8 % | 28,3 % / 5,0 % | dentro do ruído |
| telas | `tela.annotations.js` (KB gzip) | 190,0 | 190,0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.annotations.p50` (ms) | 13,7 | 13,5 | +1,4 % | 14,6 % / 6,4 % | dentro do ruído |
| telas | `tela.benchmarks.js` (KB gzip) | 200,4 | 200,4 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.benchmarks.p50` (ms) | 9,0 | 8,9 | +0,1 % | 12,2 % / 7,1 % | dentro do ruído |
| telas | `tela.blind.js` (KB gzip) | 185,4 | 185,4 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.blind.p50` (ms) | 6,6 | 6,5 | +0,8 % | 6,4 % / 3,3 % | dentro do ruído |
| telas | `tela.data-sets.js` (KB gzip) | 191,1 | 191,1 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.data-sets.p50` (ms) | 6,3 | 6,4 | -0,5 % | 5,8 % / 4,4 % | dentro do ruído |
| telas | `tela.dataset.js` (KB gzip) | 204,9 | 204,9 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.dataset.p50` (ms) | 13,1 | 13,0 | +0,5 % | 13,1 % / 15,4 % | dentro do ruído |
| telas | `tela.datasets.js` (KB gzip) | 184,3 | 184,3 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.datasets.p50` (ms) | 6,3 | 6,3 | +0,8 % | 5,8 % / 2,2 % | dentro do ruído |
| telas | `tela.drift.js` (KB gzip) | 184,1 | 184,1 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.drift.p50` (ms) | 6,8 | 6,7 | +0,6 % | 16,7 % / 3,1 % | dentro do ruído |
| telas | `tela.experiments.js` (KB gzip) | 181,3 | 181,3 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.experiments.p50` (ms) | 6,6 | 6,5 | +1,5 % | 5,7 % / 5,2 % | dentro do ruído |
| telas | `tela.gateway.js` (KB gzip) | 205,6 | 205,6 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.gateway.p50` (ms) | 9,5 | 9,2 | +3,2 % | 12,8 % / 3,7 % | dentro do ruído |
| telas | `tela.judge.js` (KB gzip) | 184,9 | 184,9 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.judge.p50` (ms) | 6,7 | 6,7 | -0,4 % | 24,2 % / 14,9 % | dentro do ruído |
| telas | `tela.lineage.js` (KB gzip) | 247,4 | 247,4 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.lineage.p50` (ms) | 5,7 | 5,5 | +3,8 % | 5,2 % / 4,1 % | dentro do ruído |
| telas | `tela.models.js` (KB gzip) | 265,4 | 265,4 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.models.p50` (ms) | 6,9 | 6,8 | +1,5 % | 7,0 % / 4,8 % | dentro do ruído |
| telas | `tela.overview.js` (KB gzip) | 180,1 | 180,1 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.overview.p50` (ms) | 29,9 | 29,8 | +0,2 % | 5,8 % / 5,1 % | dentro do ruído |
| telas | `tela.playground.js` (KB gzip) | 189,8 | 189,8 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.playground.p50` (ms) | 7,6 | 7,7 | -1,6 % | 9,4 % / 11,0 % | dentro do ruído |
| telas | `tela.prompts.js` (KB gzip) | 180,7 | 180,7 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.prompts.p50` (ms) | 6,5 | 6,4 | +1,5 % | 4,9 % / 5,5 % | dentro do ruído |
| telas | `tela.run.js` (KB gzip) | 196,4 | 196,4 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.run.p50` (ms) | 12,9 | 12,8 | +0,8 % | 1,1 % / 11,0 % | dentro do ruído |
| telas | `tela.runs.js` (KB gzip) | 187,8 | 187,8 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.runs.p50` (ms) | 17,0 | 17,0 | -0,2 % | 3,4 % / 6,7 % | dentro do ruído |
| telas | `tela.safety.js` (KB gzip) | 200,2 | 200,2 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.safety.p50` (ms) | 7,0 | 6,7 | +3,0 % | 10,7 % / 2,8 % | dentro do ruído |
| telas | `tela.sandboxes.js` (KB gzip) | 199,8 | 199,8 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.sandboxes.p50` (ms) | 6,2 | 6,2 | +0,0 % | 8,8 % / 5,8 % | dentro do ruído |
| telas | `tela.session.js` (KB gzip) | 181,3 | 181,3 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.session.p50` (ms) | 50,5 | 51,4 | -1,9 % | 10,1 % / 7,9 % | dentro do ruído |
| telas | `tela.sessions.js` (KB gzip) | 180,7 | 180,7 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.sessions.p50` (ms) | 24,0 | 23,6 | +1,9 % | 7,3 % / 5,1 % | dentro do ruído |
| telas | `tela.settings.js` (KB gzip) | 184,9 | 184,9 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.settings.p50` (ms) | 7,8 | 7,6 | +1,8 % | 14,8 % / 3,9 % | dentro do ruído |
| telas | `tela.sweeps.js` (KB gzip) | 192,3 | 192,3 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.sweeps.p50` (ms) | 6,0 | 5,9 | +1,6 % | 11,7 % / 3,2 % | dentro do ruído |
| telas | `tela.trace.js` (KB gzip) | 251,3 | 251,3 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.trace.p50` (ms) | 12,5 | 11,9 | +5,0 % | 7,4 % / 4,6 % | dentro do ruído |
| telas | `tela.traces.js` (KB gzip) | 180,7 | 180,7 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.traces.p50` (ms) | 35,4 | 35,2 | +0,4 % | 4,1 % / 6,6 % | dentro do ruído |
| telas | `tela.training.js` (KB gzip) | 208,2 | 208,2 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.training.p50` (ms) | 75,0 | 74,1 | +1,1 % | 4,5 % / 5,9 % | dentro do ruído |
| worker | `worker.drift.ms` (ms) | 25,0 | 25,9 | -3,6 % | 9,8 % / 38,1 % | dentro do ruído |
| worker | `worker.espera_para_comecar.media` (ms) | 473,2 | 469,3 | +0,8 % | 3,4 % / 0,7 % | dentro do ruído |
| worker | `worker.experimento.ms` (ms) | 10,5 | 10,7 | -1,7 % | 12,5 % / 21,3 % | dentro do ruído |
| worker | `worker.fila.s` (s) | 0,188 | 0,183 | +2,5 % | 2,8 % / 3,3 % | dentro do ruído |
