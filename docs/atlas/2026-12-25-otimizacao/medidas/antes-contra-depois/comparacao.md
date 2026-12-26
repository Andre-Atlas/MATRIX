# Antes e depois: `antes` contra `depois`

Resumo: 153 dentro do ruído, 49 melhorou, 17 piorou.

Ganho positivo é sempre melhora. Só conta quando as faixas das rodadas não se tocam e a mediana muda 5 % ou mais.

| Fluxo | Métrica | Antes | Depois | Ganho | Ruído antes / depois | Veredito |
|---|---|---:|---:|---:|---:|---|
| carga | `carga.chat-hit.c16.p99` (ms) | 94,4 | 148,3 | -57,1 % | 11,2 % / 5,6 % | piorou |
| carga | `carga.chat-hit.c64.p99` (ms) | 236,4 | 1 559 | -559,3 % | 11,1 % / 21,3 % | piorou |
| carga | `carga.chat-hit.c64.rps` (req/s) | 448,1 | 196,6 | -56,1 % | 3,8 % / 59,1 % | piorou |
| carga | `carga.chat-miss.c1.p99` (ms) | 10,3 | 10,9 | -6,3 % | 6,6 % / 4,5 % | piorou |
| carga | `carga.chat-miss.c16.p99` (ms) | 90,5 | 145,2 | -60,6 % | 10,1 % / 9,7 % | piorou |
| carga | `carga.chat-miss.c64.p50` (ms) | 141,4 | 261,2 | -84,7 % | 50,3 % / 16,8 % | piorou |
| carga | `carga.otlp.c64.p99` (ms) | 510,6 | 2 040 | -299,5 % | 1,3 % / 15,7 % | piorou |
| carga | `carga.otlp.c64.rps` (req/s) | 167,5 | 134,1 | -19,9 % | 3,9 % / 3,4 % | piorou |
| carga | `carga.stream.c16.p99` (ms) | 94,6 | 141,4 | -49,5 % | 7,9 % / 6,5 % | piorou |
| carga | `carga.stream.c64.p50` (ms) | 162,0 | 233,1 | -43,9 % | 10,0 % / 11,1 % | piorou |
| carga | `carga.stream.c64.rps` (req/s) | 288,5 | 173,1 | -40,0 % | 66,7 % / 14,7 % | piorou |
| navegador | `navegador.experiments.dom` (nós) | 84,0 | 94,0 | -11,9 % | 0 % / 0 % | piorou |
| navegador | `navegador.lineage.fcp` (ms) | 36,0 | 44,0 | -22,2 % | 33,3 % / 9,1 % | piorou |
| navegador | `navegador.lineage.lcp` (ms) | 36,0 | 44,0 | -22,2 % | 33,3 % / 9,1 % | piorou |
| navegador | `navegador.overview.fcp` (ms) | 44,0 | 60,0 | -36,4 % | 27,3 % / 26,7 % | piorou |
| navegador | `navegador.traces.fcp` (ms) | 44,0 | 100,0 | -127,3 % | 18,2 % / 8,0 % | piorou |
| telas | `tela.run.p50` (ms) | 12,9 | 13,7 | -6,5 % | 1,1 % / 3,4 % | piorou |
| SDK | `sdk.python.span_llm_us` (µs) | 13,1 | 12,2 | +7,2 % | 7,0 % / 1,5 % | melhorou |
| carga | `carga.chat-hit.c1.p50` (ms) | 4,5 | 2,9 | +35,6 % | 10,4 % / 2,8 % | melhorou |
| carga | `carga.chat-hit.c1.rps` (req/s) | 210,5 | 316,7 | +50,5 % | 10,6 % / 3,9 % | melhorou |
| carga | `carga.chat-hit.c16.p50` (ms) | 30,5 | 14,1 | +53,9 % | 4,1 % / 7,0 % | melhorou |
| carga | `carga.chat-hit.c16.rps` (req/s) | 464,0 | 557,4 | +20,1 % | 4,2 % / 5,6 % | melhorou |
| carga | `carga.chat-miss.c1.p50` (ms) | 4,4 | 2,8 | +35,7 % | 14,0 % / 2,1 % | melhorou |
| carga | `carga.chat-miss.c1.rps` (req/s) | 212,7 | 328,7 | +54,5 % | 14,5 % / 2,9 % | melhorou |
| carga | `carga.chat-miss.c16.p50` (ms) | 31,4 | 14,2 | +54,8 % | 4,1 % / 15,4 % | melhorou |
| carga | `carga.chat-miss.c16.rps` (req/s) | 456,5 | 553,7 | +21,3 % | 3,5 % / 7,8 % | melhorou |
| carga | `carga.otlp.c1.p50` (ms) | 65,7 | 16,2 | +75,4 % | 3,5 % / 1,5 % | melhorou |
| carga | `carga.otlp.c1.p99` (ms) | 75,0 | 20,2 | +73,1 % | 7,5 % / 15,5 % | melhorou |
| carga | `carga.otlp.c1.rps` (req/s) | 15,0 | 60,0 | +300,0 % | 1,3 % / 1,7 % | melhorou |
| carga | `carga.otlp.c16.p50` (ms) | 219,1 | 67,9 | +69,0 % | 2,3 % / 2,9 % | melhorou |
| carga | `carga.otlp.c16.p99` (ms) | 268,8 | 87,8 | +67,3 % | 4,5 % / 47,1 % | melhorou |
| carga | `carga.otlp.c16.rps` (req/s) | 73,2 | 234,2 | +219,9 % | 3,7 % / 2,3 % | melhorou |
| carga | `carga.otlp.c64.p50` (ms) | 431,2 | 331,8 | +23,0 % | 1,2 % / 7,3 % | melhorou |
| carga | `carga.stream.c1.p50` (ms) | 4,5 | 2,8 | +36,6 % | 13,9 % / 1,8 % | melhorou |
| carga | `carga.stream.c1.rps` (req/s) | 214,0 | 335,2 | +56,6 % | 14,8 % / 1,4 % | melhorou |
| carga | `carga.stream.c16.p50` (ms) | 33,5 | 17,2 | +48,8 % | 4,5 % / 2,9 % | melhorou |
| carga | `carga.stream.c16.rps` (req/s) | 426,7 | 555,0 | +30,1 % | 5,0 % / 3,9 % | melhorou |
| gravação | `gravacao.metricas.pontos_por_s` (pontos/s) | 3 514 | 13 962 | +297,3 % | 3,5 % / 3,7 % | melhorou |
| gravação | `gravacao.otlp.spans_por_s` (spans/s) | 7 889 | 17 872 | +126,5 % | 24,3 % / 8,7 % | melhorou |
| leituras | `leitura.gateway-stats.p50` (ms) | 1,6 | 1,2 | +26,8 % | 15,2 % / 11,4 % | melhorou |
| leituras | `leitura.run.p50` (ms) | 7,0 | 6,0 | +13,7 % | 4,9 % / 10,1 % | melhorou |
| leituras | `leitura.run.p95` (ms) | 8,0 | 7,2 | +9,9 % | 13,2 % / 12,9 % | melhorou |
| leituras | `leitura.sessao.p50` (ms) | 45,8 | 25,9 | +43,4 % | 4,5 % / 1,5 % | melhorou |
| leituras | `leitura.sessao.p95` (ms) | 51,1 | 27,6 | +46,0 % | 8,0 % / 9,0 % | melhorou |
| leituras | `leitura.sessoes.p50` (ms) | 19,5 | 18,1 | +7,0 % | 5,1 % / 2,9 % | melhorou |
| leituras | `leitura.traces-24h.p95` (ms) | 31,9 | 28,0 | +12,3 % | 11,8 % / 7,0 % | melhorou |
| leituras | `leitura.traces.p95` (ms) | 32,0 | 29,0 | +9,6 % | 8,2 % / 5,3 % | melhorou |
| leituras | `leitura.visao-geral.p50` (ms) | 37,5 | 22,9 | +38,9 % | 7,2 % / 5,9 % | melhorou |
| leituras | `leitura.visao-geral.p95` (ms) | 40,3 | 24,5 | +39,3 % | 24,7 % / 8,0 % | melhorou |
| navegador | `navegador.gateway.dom` (nós) | 600,0 | 561,0 | +6,5 % | 0 % / 0 % | melhorou |
| navegador | `navegador.overview.lcp` (ms) | 336,0 | 60,0 | +82,1 % | 1,2 % / 26,7 % | melhorou |
| navegador | `navegador.overview.script` (ms) | 5,1 | 0,774 | +84,9 % | 28,4 % / 407,2 % | melhorou |
| navegador | `navegador.traces.lcp` (ms) | 352,0 | 100,0 | +71,6 % | 0 % / 8,0 % | melhorou |
| telas | `tela.annotations.p50` (ms) | 13,7 | 5,9 | +57,1 % | 14,6 % / 2,5 % | melhorou |
| telas | `tela.dataset.p50` (ms) | 13,1 | 12,1 | +7,3 % | 13,1 % / 4,1 % | melhorou |
| telas | `tela.lineage.js` (KB gzip) | 247,4 | 192,4 | +22,2 % | 0 % / 0 % | melhorou |
| telas | `tela.models.js` (KB gzip) | 265,4 | 212,0 | +20,1 % | 0 % / 0 % | melhorou |
| telas | `tela.overview.p50` (ms) | 29,9 | 21,0 | +29,7 % | 5,8 % / 2,9 % | melhorou |
| telas | `tela.playground.p50` (ms) | 7,6 | 7,0 | +8,7 % | 9,4 % / 3,8 % | melhorou |
| telas | `tela.runs.p50` (ms) | 17,0 | 16,0 | +5,7 % | 3,4 % / 3,1 % | melhorou |
| telas | `tela.safety.p50` (ms) | 7,0 | 6,5 | +5,8 % | 10,7 % / 4,2 % | melhorou |
| telas | `tela.session.p50` (ms) | 50,5 | 28,9 | +42,8 % | 10,1 % / 2,2 % | melhorou |
| telas | `tela.trace.js` (KB gzip) | 251,3 | 198,9 | +20,9 % | 0 % / 0 % | melhorou |
| telas | `tela.trace.p50` (ms) | 12,5 | 10,9 | +12,3 % | 7,4 % / 4,7 % | melhorou |
| telas | `tela.training.p50` (ms) | 75,0 | 46,0 | +38,6 % | 4,5 % / 1,4 % | melhorou |
| worker | `worker.espera_para_comecar.media` (ms) | 473,2 | 23,9 | +95,0 % | 3,4 % / 32,2 % | melhorou |
| SDK | `sdk.python.metrica_us` (µs) | 0,307 | 0,308 | -0,3 % | 7,3 % / 3,8 % | dentro do ruído |
| SDK | `sdk.python.span_vazio_us` (µs) | 9,0 | 8,9 | +1,7 % | 6,0 % / 2,1 % | dentro do ruído |
| SDK | `sdk.typescript.span_llm_us` (µs) | 1,4 | 1,3 | +5,2 % | 6,9 % / 2,7 % | dentro do ruído |
| carga | `carga.chat-hit.c1.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-hit.c1.p99` (ms) | 10,0 | 10,0 | -0,2 % | 6,5 % / 8,6 % | dentro do ruído |
| carga | `carga.chat-hit.c16.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-hit.c64.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-hit.c64.p50` (ms) | 140,0 | 195,9 | -39,9 % | 5,0 % / 67,2 % | dentro do ruído |
| carga | `carga.chat-miss.c1.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-miss.c16.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-miss.c64.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.chat-miss.c64.p99` (ms) | 240,5 | 1 691 | -603,1 % | 677,0 % / 9,4 % | dentro do ruído |
| carga | `carga.chat-miss.c64.rps` (req/s) | 441,8 | 177,1 | -59,9 % | 60,2 % / 19,1 % | dentro do ruído |
| carga | `carga.otlp.c1.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.otlp.c16.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.otlp.c64.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.stream.c1.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.stream.c1.p99` (ms) | 10,8 | 11,4 | -5,7 % | 12,8 % / 8,4 % | dentro do ruído |
| carga | `carga.stream.c16.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.stream.c64.erros` (erros) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| carga | `carga.stream.c64.p99` (ms) | 1 154 | 1 787 | -54,8 % | 110,9 % / 23,0 % | dentro do ruído |
| gravação | `gravacao.dataset.ms_por_item` (ms) | 5,0 | 4,4 | +11,0 % | 46,1 % / 22,6 % | dentro do ruído |
| leituras | `leitura.alertas.p50` (ms) | 2,2 | 3,1 | -41,0 % | 11,5 % / 63,7 % | dentro do ruído |
| leituras | `leitura.alertas.p95` (ms) | 2,4 | 3,7 | -53,4 % | 12,1 % / 57,9 % | dentro do ruído |
| leituras | `leitura.anotacoes.p50` (ms) | 2,2 | 2,9 | -30,0 % | 16,3 % / 43,3 % | dentro do ruído |
| leituras | `leitura.anotacoes.p95` (ms) | 2,6 | 3,5 | -35,4 % | 17,6 % / 59,0 % | dentro do ruído |
| leituras | `leitura.auth-me.p50` (ms) | 3,7 | 3,3 | +11,4 % | 39,1 % / 52,7 % | dentro do ruído |
| leituras | `leitura.auth-me.p95` (ms) | 4,2 | 3,5 | +16,4 % | 105,7 % / 65,1 % | dentro do ruído |
| leituras | `leitura.dataset.p50` (ms) | 4,3 | 4,1 | +4,8 % | 10,9 % / 46,0 % | dentro do ruído |
| leituras | `leitura.dataset.p95` (ms) | 6,6 | 5,6 | +14,1 % | 64,2 % / 40,7 % | dentro do ruído |
| leituras | `leitura.datasets.p50` (ms) | 2,4 | 2,1 | +14,1 % | 15,9 % / 34,2 % | dentro do ruído |
| leituras | `leitura.datasets.p95` (ms) | 3,2 | 2,6 | +19,0 % | 22,5 % / 31,4 % | dentro do ruído |
| leituras | `leitura.drift.p50` (ms) | 2,8 | 3,9 | -41,9 % | 35,2 % / 38,5 % | dentro do ruído |
| leituras | `leitura.drift.p95` (ms) | 3,0 | 4,6 | -56,0 % | 47,9 % / 58,0 % | dentro do ruído |
| leituras | `leitura.experimentos.p50` (ms) | 2,3 | 2,2 | +7,2 % | 14,1 % / 41,2 % | dentro do ruído |
| leituras | `leitura.experimentos.p95` (ms) | 2,7 | 2,4 | +8,8 % | 46,2 % / 48,7 % | dentro do ruído |
| leituras | `leitura.gateway-logs.p50` (ms) | 2,3 | 2,2 | +6,5 % | 14,4 % / 26,3 % | dentro do ruído |
| leituras | `leitura.gateway-logs.p95` (ms) | 2,6 | 2,9 | -12,0 % | 42,8 % / 39,4 % | dentro do ruído |
| leituras | `leitura.gateway-provedores.p50` (ms) | 2,7 | 2,8 | -3,6 % | 11,1 % / 35,7 % | dentro do ruído |
| leituras | `leitura.gateway-provedores.p95` (ms) | 3,0 | 3,6 | -20,8 % | 31,4 % / 39,7 % | dentro do ruído |
| leituras | `leitura.gateway-stats.p95` (ms) | 1,9 | 1,4 | +24,2 % | 35,5 % / 45,9 % | dentro do ruído |
| leituras | `leitura.modelos.p50` (ms) | 2,4 | 2,4 | -1,5 % | 17,7 % / 11,5 % | dentro do ruído |
| leituras | `leitura.modelos.p95` (ms) | 2,6 | 2,7 | -4,1 % | 13,4 % / 11,6 % | dentro do ruído |
| leituras | `leitura.prompts.p50` (ms) | 2,7 | 2,6 | +1,3 % | 14,3 % / 45,0 % | dentro do ruído |
| leituras | `leitura.prompts.p95` (ms) | 3,4 | 3,3 | +3,1 % | 44,9 % / 39,0 % | dentro do ruído |
| leituras | `leitura.run-metricas.p50` (ms) | 12,3 | 11,8 | +4,3 % | 12,7 % / 4,0 % | dentro do ruído |
| leituras | `leitura.run-metricas.p95` (ms) | 15,1 | 14,2 | +5,7 % | 15,7 % / 28,9 % | dentro do ruído |
| leituras | `leitura.runs.p50` (ms) | 13,5 | 13,1 | +2,9 % | 5,8 % / 6,7 % | dentro do ruído |
| leituras | `leitura.runs.p95` (ms) | 14,7 | 15,1 | -3,1 % | 20,9 % / 3,8 % | dentro do ruído |
| leituras | `leitura.sessoes.p95` (ms) | 21,0 | 19,3 | +8,2 % | 6,8 % / 11,5 % | dentro do ruído |
| leituras | `leitura.trace.p50` (ms) | 7,7 | 7,8 | -0,5 % | 12,3 % / 24,1 % | dentro do ruído |
| leituras | `leitura.trace.p95` (ms) | 8,8 | 8,5 | +3,7 % | 31,2 % / 4,3 % | dentro do ruído |
| leituras | `leitura.traces-24h.p50` (ms) | 27,4 | 26,4 | +3,6 % | 5,0 % / 1,9 % | dentro do ruído |
| leituras | `leitura.traces.p50` (ms) | 28,2 | 27,2 | +3,8 % | 7,0 % / 6,5 % | dentro do ruído |
| memória | `api.partida.s` (s) | 1,3 | 1,1 | +16,6 % | 16,6 % / 14,1 % | dentro do ruído |
| memória | `memoria.api_mb` (MB) | 273,0 | 266,6 | +2,3 % | 7,9 % / 1,3 % | dentro do ruído |
| memória | `memoria.web_mb` (MB) | 276,0 | 275,5 | +0,2 % | 29,3 % / 28,9 % | dentro do ruído |
| memória | `memoria.worker_mb` (MB) | 150,9 | 151,8 | -0,6 % | 0,1 % / 1,8 % | dentro do ruído |
| navegador | `navegador.dataset.cls` (índice) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| navegador | `navegador.dataset.dom` (nós) | 2 182 | 2 187 | -0,2 % | 0 % / 0 % | dentro do ruído |
| navegador | `navegador.dataset.fcp` (ms) | 72,0 | 68,0 | +5,6 % | 11,1 % / 17,6 % | dentro do ruído |
| navegador | `navegador.dataset.layout` (ms) | 8,5 | 4,7 | +44,2 % | 45,1 % / 172,4 % | dentro do ruído |
| navegador | `navegador.dataset.lcp` (ms) | 72,0 | 68,0 | +5,6 % | 11,1 % / 17,6 % | dentro do ruído |
| navegador | `navegador.dataset.script` (ms) | 5,9 | 5,7 | +3,5 % | 4,4 % / 8,8 % | dentro do ruído |
| navegador | `navegador.experiments.cls` (índice) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| navegador | `navegador.experiments.fcp` (ms) | 44,0 | 44,0 | +0,0 % | 36,4 % / 18,2 % | dentro do ruído |
| navegador | `navegador.experiments.layout` (ms) | 0,345 | 1,2 | -242,0 % | 95,1 % / 90,4 % | dentro do ruído |
| navegador | `navegador.experiments.lcp` (ms) | 44,0 | 44,0 | +0,0 % | 36,4 % / 18,2 % | dentro do ruído |
| navegador | `navegador.experiments.script` (ms) | 3,2 | 3,8 | -17,6 % | 120,9 % / 99,4 % | dentro do ruído |
| navegador | `navegador.gateway.cls` (índice) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| navegador | `navegador.gateway.fcp` (ms) | 52,0 | 52,0 | +0,0 % | 15,4 % / 7,7 % | dentro do ruído |
| navegador | `navegador.gateway.layout` (ms) | 1,9 | 4,3 | -120,0 % | 174,6 % / 70,7 % | dentro do ruído |
| navegador | `navegador.gateway.lcp` (ms) | 52,0 | 52,0 | +0,0 % | 15,4 % / 7,7 % | dentro do ruído |
| navegador | `navegador.gateway.script` (ms) | 6,1 | 6,1 | +0,9 % | 102,5 % / 6,1 % | dentro do ruído |
| navegador | `navegador.lineage.cls` (índice) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| navegador | `navegador.lineage.dom` (nós) | 107,0 | 110,0 | -2,8 % | 0 % / 0 % | dentro do ruído |
| navegador | `navegador.lineage.layout` (ms) | 0,483 | 0,494 | -2,3 % | 254,7 % / 321,7 % | dentro do ruído |
| navegador | `navegador.lineage.script` (ms) | 4,5 | 4,0 | +10,8 % | 25,7 % / 102,9 % | dentro do ruído |
| navegador | `navegador.models.cls` (índice) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| navegador | `navegador.models.dom` (nós) | 130,0 | 134,0 | -3,1 % | 0 % / 0 % | dentro do ruído |
| navegador | `navegador.models.fcp` (ms) | 44,0 | 48,0 | -9,1 % | 27,3 % / 25,0 % | dentro do ruído |
| navegador | `navegador.models.layout` (ms) | 0,621 | 0,534 | +14,0 % | 233,8 % / 239,5 % | dentro do ruído |
| navegador | `navegador.models.lcp` (ms) | 44,0 | 48,0 | -9,1 % | 27,3 % / 25,0 % | dentro do ruído |
| navegador | `navegador.models.script` (ms) | 4,3 | 4,0 | +5,7 % | 104,2 % / 23,7 % | dentro do ruído |
| navegador | `navegador.overview.cls` (índice) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| navegador | `navegador.overview.dom` (nós) | 151,0 | 154,0 | -2,0 % | 0 % / 0 % | dentro do ruído |
| navegador | `navegador.overview.layout` (ms) | 2,3 | 0,59 | +74,8 % | 93,8 % / 221,2 % | dentro do ruído |
| navegador | `navegador.run.cls` (índice) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| navegador | `navegador.run.dom` (nós) | 169,0 | 175,0 | -3,6 % | 0 % / 0 % | dentro do ruído |
| navegador | `navegador.run.fcp` (ms) | 56,0 | 56,0 | +0,0 % | 21,4 % / 14,3 % | dentro do ruído |
| navegador | `navegador.run.layout` (ms) | 1,4 | 0,515 | +64,3 % | 98,8 % / 330,1 % | dentro do ruído |
| navegador | `navegador.run.lcp` (ms) | 56,0 | 56,0 | +0,0 % | 21,4 % / 14,3 % | dentro do ruído |
| navegador | `navegador.run.script` (ms) | 4,7 | 0,185 | +96,1 % | 99,9 % / 2 271 % | dentro do ruído |
| navegador | `navegador.trace.cls` (índice) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| navegador | `navegador.trace.dom` (nós) | 271,0 | 274,0 | -1,1 % | 0 % / 0 % | dentro do ruído |
| navegador | `navegador.trace.fcp` (ms) | 56,0 | 56,0 | +0,0 % | 7,1 % / 7,1 % | dentro do ruído |
| navegador | `navegador.trace.layout` (ms) | 2,1 | 2,1 | -2,1 % | 86,0 % / 124,5 % | dentro do ruído |
| navegador | `navegador.trace.lcp` (ms) | 56,0 | 56,0 | +0,0 % | 7,1 % / 7,1 % | dentro do ruído |
| navegador | `navegador.trace.script` (ms) | 5,3 | 5,1 | +3,6 % | 21,3 % / 20,0 % | dentro do ruído |
| navegador | `navegador.traces.cls` (índice) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| navegador | `navegador.traces.dom` (nós) | 1 271 | 1 285 | -1,1 % | 0 % / 0 % | dentro do ruído |
| navegador | `navegador.traces.layout` (ms) | 7,1 | 6,2 | +12,4 % | 92,0 % / 28,2 % | dentro do ruído |
| navegador | `navegador.traces.script` (ms) | 9,9 | 0,502 | +94,9 % | 98,1 % / 1 422 % | dentro do ruído |
| navegador | `navegador.training.cls` (índice) | 0 | 0 | +0,0 % | 0 % / 0 % | dentro do ruído |
| navegador | `navegador.training.dom` (nós) | 870,0 | 877,0 | -0,8 % | 0 % / 0 % | dentro do ruído |
| navegador | `navegador.training.fcp` (ms) | 128,0 | 112,0 | +12,5 % | 15,6 % / 14,3 % | dentro do ruído |
| navegador | `navegador.training.layout` (ms) | 3,7 | 4,3 | -17,0 % | 15,9 % / 36,1 % | dentro do ruído |
| navegador | `navegador.training.lcp` (ms) | 128,0 | 112,0 | +12,5 % | 15,6 % / 14,3 % | dentro do ruído |
| navegador | `navegador.training.script` (ms) | 4,9 | 0,208 | +95,7 % | 4,8 % / 2 714 % | dentro do ruído |
| telas | `tela.alerts.js` (KB gzip) | 180,7 | 180,7 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.alerts.p50` (ms) | 7,1 | 6,9 | +2,1 % | 28,3 % / 4,3 % | dentro do ruído |
| telas | `tela.annotations.js` (KB gzip) | 190,0 | 180,7 | +4,9 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.benchmarks.js` (KB gzip) | 200,4 | 201,1 | -0,3 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.benchmarks.p50` (ms) | 9,0 | 8,8 | +1,7 % | 12,2 % / 5,9 % | dentro do ruído |
| telas | `tela.blind.js` (KB gzip) | 185,4 | 185,5 | -0,1 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.blind.p50` (ms) | 6,6 | 6,4 | +2,3 % | 6,4 % / 5,4 % | dentro do ruído |
| telas | `tela.data-sets.js` (KB gzip) | 191,1 | 191,2 | -0,1 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.data-sets.p50` (ms) | 6,3 | 6,1 | +3,6 % | 5,8 % / 3,6 % | dentro do ruído |
| telas | `tela.dataset.js` (KB gzip) | 204,9 | 205,1 | -0,1 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.datasets.js` (KB gzip) | 184,3 | 184,5 | -0,1 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.datasets.p50` (ms) | 6,3 | 6,3 | +0,2 % | 5,8 % / 3,5 % | dentro do ruído |
| telas | `tela.drift.js` (KB gzip) | 184,1 | 184,3 | -0,1 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.drift.p50` (ms) | 6,8 | 6,6 | +2,7 % | 16,7 % / 1,9 % | dentro do ruído |
| telas | `tela.experiments.js` (KB gzip) | 181,3 | 181,3 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.experiments.p50` (ms) | 6,6 | 6,6 | -0,1 % | 5,7 % / 3,1 % | dentro do ruído |
| telas | `tela.gateway.js` (KB gzip) | 205,6 | 203,9 | +0,8 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.gateway.p50` (ms) | 9,5 | 8,7 | +8,4 % | 12,8 % / 24,3 % | dentro do ruído |
| telas | `tela.judge.js` (KB gzip) | 184,9 | 185,1 | -0,1 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.judge.p50` (ms) | 6,7 | 6,6 | +1,2 % | 24,2 % / 3,1 % | dentro do ruído |
| telas | `tela.lineage.p50` (ms) | 5,7 | 5,7 | +0,4 % | 5,2 % / 5,8 % | dentro do ruído |
| telas | `tela.models.p50` (ms) | 6,9 | 6,7 | +3,1 % | 7,0 % / 4,4 % | dentro do ruído |
| telas | `tela.overview.js` (KB gzip) | 180,1 | 180,1 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.playground.js` (KB gzip) | 189,8 | 190,0 | -0,1 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.prompts.js` (KB gzip) | 180,7 | 180,7 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.prompts.p50` (ms) | 6,5 | 6,6 | -2,5 % | 4,9 % / 4,3 % | dentro do ruído |
| telas | `tela.run.js` (KB gzip) | 196,4 | 196,6 | -0,1 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.runs.js` (KB gzip) | 187,8 | 188,0 | -0,1 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.safety.js` (KB gzip) | 200,2 | 200,4 | -0,1 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.sandboxes.js` (KB gzip) | 199,8 | 200,0 | -0,1 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.sandboxes.p50` (ms) | 6,2 | 6,0 | +2,0 % | 8,8 % / 2,2 % | dentro do ruído |
| telas | `tela.session.js` (KB gzip) | 181,3 | 181,3 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.sessions.js` (KB gzip) | 180,7 | 180,7 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.sessions.p50` (ms) | 24,0 | 23,1 | +4,0 % | 7,3 % / 2,1 % | dentro do ruído |
| telas | `tela.settings.js` (KB gzip) | 184,9 | 185,1 | -0,1 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.settings.p50` (ms) | 7,8 | 8,2 | -5,6 % | 14,8 % / 5,1 % | dentro do ruído |
| telas | `tela.sweeps.js` (KB gzip) | 192,3 | 197,3 | -2,6 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.sweeps.p50` (ms) | 6,0 | 6,1 | -2,4 % | 11,7 % / 4,0 % | dentro do ruído |
| telas | `tela.traces.js` (KB gzip) | 180,7 | 180,7 | +0,0 % | 0 % / 0 % | dentro do ruído |
| telas | `tela.traces.p50` (ms) | 35,4 | 34,6 | +2,2 % | 4,1 % / 3,5 % | dentro do ruído |
| telas | `tela.training.js` (KB gzip) | 208,2 | 200,9 | +3,5 % | 0 % / 0 % | dentro do ruído |
| worker | `worker.drift.ms` (ms) | 25,0 | 23,5 | +5,8 % | 9,8 % / 16,8 % | dentro do ruído |
| worker | `worker.experimento.ms` (ms) | 10,5 | 10,7 | -1,7 % | 12,5 % / 47,8 % | dentro do ruído |
| worker | `worker.fila.s` (s) | 0,188 | 0,183 | +2,7 % | 2,8 % / 5,4 % | dentro do ruído |
