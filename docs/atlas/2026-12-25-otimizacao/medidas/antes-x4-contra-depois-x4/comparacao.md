# Antes e depois: `antes-x4` contra `depois-x4`

Resumo: 27 dentro do ruído, 19 melhorou.

Ganho positivo é sempre melhora. Só conta quando as faixas das rodadas não se tocam e a mediana muda 5 % ou mais.

| Fluxo | Métrica | Antes | Depois | Ganho | Ruído antes / depois | Veredito |
|---|---|---:|---:|---:|---:|---|
| gravação | `gravacao.metricas.pontos_por_s` (pontos/s) | 3 669 | 14 684 | +300,2 % | 37,1 % / 2,3 % | melhorou |
| gravação | `gravacao.otlp.spans_por_s` (spans/s) | 8 338 | 21 169 | +153,9 % | 0,7 % / 1,0 % | melhorou |
| leituras | `leitura.alertas.p50` (ms) | 2,4 | 2,0 | +15,3 % | 8,4 % / 13,5 % | melhorou |
| leituras | `leitura.anotacoes.p50` (ms) | 2,5 | 2,1 | +16,0 % | 2,5 % / 5,9 % | melhorou |
| leituras | `leitura.dataset.p50` (ms) | 8,0 | 7,5 | +6,9 % | 2,8 % / 2,8 % | melhorou |
| leituras | `leitura.datasets.p50` (ms) | 2,9 | 2,2 | +25,6 % | 20,9 % / 19,9 % | melhorou |
| leituras | `leitura.drift.p50` (ms) | 3,0 | 2,5 | +16,6 % | 11,7 % / 16,1 % | melhorou |
| leituras | `leitura.experimentos.p50` (ms) | 2,5 | 2,1 | +16,3 % | 10,5 % / 5,1 % | melhorou |
| leituras | `leitura.gateway-logs.p50` (ms) | 2,6 | 2,1 | +19,1 % | 14,2 % / 11,6 % | melhorou |
| leituras | `leitura.gateway-logs.p95` (ms) | 2,8 | 2,2 | +21,9 % | 35,7 % / 5,6 % | melhorou |
| leituras | `leitura.gateway-provedores.p50` (ms) | 2,9 | 2,4 | +17,0 % | 10,1 % / 4,1 % | melhorou |
| leituras | `leitura.gateway-provedores.p95` (ms) | 3,0 | 2,5 | +16,8 % | 31,9 % / 10,1 % | melhorou |
| leituras | `leitura.gateway-stats.p50` (ms) | 1,7 | 1,1 | +32,9 % | 5,5 % / 15,1 % | melhorou |
| leituras | `leitura.modelos.p50` (ms) | 2,5 | 2,2 | +13,8 % | 10,8 % / 6,4 % | melhorou |
| leituras | `leitura.prompts.p50` (ms) | 2,9 | 2,5 | +15,5 % | 11,7 % / 10,3 % | melhorou |
| leituras | `leitura.sessao.p50` (ms) | 86,7 | 32,4 | +62,7 % | 0,8 % / 1,7 % | melhorou |
| leituras | `leitura.sessao.p95` (ms) | 90,3 | 34,4 | +61,9 % | 3,6 % / 3,7 % | melhorou |
| leituras | `leitura.visao-geral.p50` (ms) | 81,1 | 54,5 | +32,9 % | 2,2 % / 2,0 % | melhorou |
| leituras | `leitura.visao-geral.p95` (ms) | 83,7 | 57,6 | +31,2 % | 2,6 % / 7,1 % | melhorou |
| gravação | `gravacao.dataset.ms_por_item` (ms) | 4,8 | 4,5 | +7,5 % | 30,3 % / 9,2 % | dentro do ruído |
| leituras | `leitura.alertas.p95` (ms) | 2,5 | 2,3 | +8,7 % | 31,5 % / 40,7 % | dentro do ruído |
| leituras | `leitura.anotacoes.p95` (ms) | 2,6 | 2,2 | +13,1 % | 35,0 % / 62,3 % | dentro do ruído |
| leituras | `leitura.auth-me.p50` (ms) | 3,5 | 3,7 | -7,5 % | 38,2 % / 12,7 % | dentro do ruído |
| leituras | `leitura.auth-me.p95` (ms) | 3,8 | 4,2 | -10,6 % | 45,4 % / 30,5 % | dentro do ruído |
| leituras | `leitura.dataset.p95` (ms) | 9,4 | 8,8 | +5,8 % | 16,9 % / 9,4 % | dentro do ruído |
| leituras | `leitura.datasets.p95` (ms) | 3,6 | 2,8 | +22,7 % | 23,9 % / 42,9 % | dentro do ruído |
| leituras | `leitura.drift.p95` (ms) | 3,1 | 2,7 | +12,0 % | 63,5 % / 15,6 % | dentro do ruído |
| leituras | `leitura.experimentos.p95` (ms) | 2,7 | 2,4 | +11,5 % | 27,1 % / 151,7 % | dentro do ruído |
| leituras | `leitura.gateway-stats.p95` (ms) | 1,8 | 1,3 | +30,3 % | 27,3 % / 51,2 % | dentro do ruído |
| leituras | `leitura.modelos.p95` (ms) | 2,7 | 2,4 | +12,5 % | 10,0 % / 12,5 % | dentro do ruído |
| leituras | `leitura.prompts.p95` (ms) | 3,0 | 2,6 | +13,7 % | 16,2 % / 6,7 % | dentro do ruído |
| leituras | `leitura.run-metricas.p50` (ms) | 12,5 | 11,1 | +10,8 % | 13,8 % / 14,6 % | dentro do ruído |
| leituras | `leitura.run-metricas.p95` (ms) | 13,6 | 13,3 | +2,3 % | 8,0 % / 10,4 % | dentro do ruído |
| leituras | `leitura.run.p50` (ms) | 6,8 | 6,6 | +3,8 % | 18,9 % / 23,8 % | dentro do ruído |
| leituras | `leitura.run.p95` (ms) | 8,5 | 8,0 | +6,4 % | 11,5 % / 19,9 % | dentro do ruído |
| leituras | `leitura.runs.p50` (ms) | 19,1 | 18,9 | +0,7 % | 3,9 % / 5,1 % | dentro do ruído |
| leituras | `leitura.runs.p95` (ms) | 20,9 | 20,2 | +3,5 % | 3,1 % / 3,6 % | dentro do ruído |
| leituras | `leitura.sessoes.p50` (ms) | 40,5 | 39,9 | +1,4 % | 2,3 % / 2,7 % | dentro do ruído |
| leituras | `leitura.sessoes.p95` (ms) | 42,5 | 42,6 | -0,3 % | 3,9 % / 12,2 % | dentro do ruído |
| leituras | `leitura.trace.p50` (ms) | 8,1 | 7,8 | +3,5 % | 11,6 % / 15,0 % | dentro do ruído |
| leituras | `leitura.trace.p95` (ms) | 9,6 | 9,1 | +5,1 % | 6,3 % / 4,4 % | dentro do ruído |
| leituras | `leitura.traces-24h.p50` (ms) | 36,3 | 36,5 | -0,5 % | 1,1 % / 2,1 % | dentro do ruído |
| leituras | `leitura.traces-24h.p95` (ms) | 38,3 | 37,3 | +2,6 % | 2,5 % / 3,2 % | dentro do ruído |
| leituras | `leitura.traces.p50` (ms) | 44,6 | 44,3 | +0,6 % | 2,2 % / 1,6 % | dentro do ruído |
| leituras | `leitura.traces.p95` (ms) | 48,0 | 48,1 | -0,2 % | 11,1 % / 8,0 % | dentro do ruído |
| memória | `api.partida.s` (s) | 1,2 | 1,0 | +14,0 % | 17,6 % / 19,0 % | dentro do ruído |
