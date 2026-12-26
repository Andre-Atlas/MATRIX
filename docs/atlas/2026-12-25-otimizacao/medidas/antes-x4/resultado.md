# Medição `antes-x4`

Apple M5 Pro, 15 CPUs, 24 GB, Python 3.14.9, Node v22.24.0. Bancos: compose. Escala 4. 5 rodada(s). Commit `10239ca` com mudanças locais. Carga da máquina no começo: 2,2.

Ruído é a faixa entre a menor e a maior rodada, em relação à mediana.

| Fluxo | Métrica | Mediana | Menor | Maior | Ruído |
|---|---|---:|---:|---:|---:|
| memória | `api.partida.s` (s) | 1,2 | 0,999 | 1,2 | 17,6 % |
| gravação | `gravacao.otlp.spans_por_s` (spans/s) | 8 338 | 8 332 | 8 393 | 0,7 % |
| gravação | `gravacao.metricas.pontos_por_s` (pontos/s) | 3 669 | 2 317 | 3 678 | 37,1 % |
| gravação | `gravacao.dataset.ms_por_item` (ms) | 4,8 | 3,9 | 5,3 | 30,3 % |
| leituras | `leitura.auth-me.p50` (ms) | 3,5 | 2,4 | 3,7 | 38,2 % |
| leituras | `leitura.auth-me.p95` (ms) | 3,8 | 2,7 | 4,4 | 45,4 % |
| leituras | `leitura.visao-geral.p50` (ms) | 81,1 | 80,2 | 82,0 | 2,2 % |
| leituras | `leitura.visao-geral.p95` (ms) | 83,7 | 83,3 | 85,5 | 2,6 % |
| leituras | `leitura.traces.p50` (ms) | 44,6 | 44,2 | 45,2 | 2,2 % |
| leituras | `leitura.traces.p95` (ms) | 48,0 | 45,8 | 51,1 | 11,1 % |
| leituras | `leitura.traces-24h.p50` (ms) | 36,3 | 36,2 | 36,6 | 1,1 % |
| leituras | `leitura.traces-24h.p95` (ms) | 38,3 | 38,1 | 39,1 | 2,5 % |
| leituras | `leitura.trace.p50` (ms) | 8,1 | 7,7 | 8,7 | 11,6 % |
| leituras | `leitura.trace.p95` (ms) | 9,6 | 9,1 | 9,7 | 6,3 % |
| leituras | `leitura.sessoes.p50` (ms) | 40,5 | 39,7 | 40,6 | 2,3 % |
| leituras | `leitura.sessoes.p95` (ms) | 42,5 | 41,9 | 43,5 | 3,9 % |
| leituras | `leitura.sessao.p50` (ms) | 86,7 | 86,3 | 86,9 | 0,8 % |
| leituras | `leitura.sessao.p95` (ms) | 90,3 | 88,7 | 91,9 | 3,6 % |
| leituras | `leitura.runs.p50` (ms) | 19,1 | 18,8 | 19,5 | 3,9 % |
| leituras | `leitura.runs.p95` (ms) | 20,9 | 20,6 | 21,2 | 3,1 % |
| leituras | `leitura.run.p50` (ms) | 6,8 | 6,2 | 7,5 | 18,9 % |
| leituras | `leitura.run.p95` (ms) | 8,5 | 7,8 | 8,8 | 11,5 % |
| leituras | `leitura.run-metricas.p50` (ms) | 12,5 | 11,1 | 12,8 | 13,8 % |
| leituras | `leitura.run-metricas.p95` (ms) | 13,6 | 13,1 | 14,2 | 8,0 % |
| leituras | `leitura.datasets.p50` (ms) | 2,9 | 2,7 | 3,3 | 20,9 % |
| leituras | `leitura.datasets.p95` (ms) | 3,6 | 3,3 | 4,2 | 23,9 % |
| leituras | `leitura.dataset.p50` (ms) | 8,0 | 7,9 | 8,1 | 2,8 % |
| leituras | `leitura.dataset.p95` (ms) | 9,4 | 8,7 | 10,3 | 16,9 % |
| leituras | `leitura.experimentos.p50` (ms) | 2,5 | 2,4 | 2,6 | 10,5 % |
| leituras | `leitura.experimentos.p95` (ms) | 2,7 | 2,6 | 3,4 | 27,1 % |
| leituras | `leitura.prompts.p50` (ms) | 2,9 | 2,6 | 3,0 | 11,7 % |
| leituras | `leitura.prompts.p95` (ms) | 3,0 | 2,7 | 3,2 | 16,2 % |
| leituras | `leitura.gateway-stats.p50` (ms) | 1,7 | 1,6 | 1,7 | 5,5 % |
| leituras | `leitura.gateway-stats.p95` (ms) | 1,8 | 1,8 | 2,3 | 27,3 % |
| leituras | `leitura.gateway-logs.p50` (ms) | 2,6 | 2,2 | 2,6 | 14,2 % |
| leituras | `leitura.gateway-logs.p95` (ms) | 2,8 | 2,4 | 3,4 | 35,7 % |
| leituras | `leitura.gateway-provedores.p50` (ms) | 2,9 | 2,6 | 2,9 | 10,1 % |
| leituras | `leitura.gateway-provedores.p95` (ms) | 3,0 | 2,8 | 3,8 | 31,9 % |
| leituras | `leitura.anotacoes.p50` (ms) | 2,5 | 2,4 | 2,5 | 2,5 % |
| leituras | `leitura.anotacoes.p95` (ms) | 2,6 | 2,5 | 3,4 | 35,0 % |
| leituras | `leitura.alertas.p50` (ms) | 2,4 | 2,2 | 2,4 | 8,4 % |
| leituras | `leitura.alertas.p95` (ms) | 2,5 | 2,5 | 3,3 | 31,5 % |
| leituras | `leitura.drift.p50` (ms) | 3,0 | 2,6 | 3,0 | 11,7 % |
| leituras | `leitura.drift.p95` (ms) | 3,1 | 2,8 | 4,8 | 63,5 % |
| leituras | `leitura.modelos.p50` (ms) | 2,5 | 2,3 | 2,6 | 10,8 % |
| leituras | `leitura.modelos.p95` (ms) | 2,7 | 2,4 | 2,7 | 10,0 % |
