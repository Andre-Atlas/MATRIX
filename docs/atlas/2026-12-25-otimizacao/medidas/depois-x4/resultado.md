# Medição `depois-x4`

Apple M5 Pro, 15 CPUs, 24 GB, Python 3.14.9, Node v22.24.0. Bancos: compose. Escala 4. 5 rodada(s). Commit `dd42f8a`. Carga da máquina no começo: 3,9.

Ruído é a faixa entre a menor e a maior rodada, em relação à mediana.

| Fluxo | Métrica | Mediana | Menor | Maior | Ruído |
|---|---|---:|---:|---:|---:|
| memória | `api.partida.s` (s) | 1,0 | 0,991 | 1,2 | 19,0 % |
| gravação | `gravacao.otlp.spans_por_s` (spans/s) | 21 169 | 21 086 | 21 287 | 1,0 % |
| gravação | `gravacao.metricas.pontos_por_s` (pontos/s) | 14 684 | 14 487 | 14 819 | 2,3 % |
| gravação | `gravacao.dataset.ms_por_item` (ms) | 4,5 | 4,3 | 4,8 | 9,2 % |
| leituras | `leitura.auth-me.p50` (ms) | 3,7 | 3,7 | 4,1 | 12,7 % |
| leituras | `leitura.auth-me.p95` (ms) | 4,2 | 3,9 | 5,2 | 30,5 % |
| leituras | `leitura.visao-geral.p50` (ms) | 54,5 | 54,1 | 55,2 | 2,0 % |
| leituras | `leitura.visao-geral.p95` (ms) | 57,6 | 56,4 | 60,5 | 7,1 % |
| leituras | `leitura.traces.p50` (ms) | 44,3 | 43,9 | 44,5 | 1,6 % |
| leituras | `leitura.traces.p95` (ms) | 48,1 | 45,2 | 49,1 | 8,0 % |
| leituras | `leitura.traces-24h.p50` (ms) | 36,5 | 35,8 | 36,6 | 2,1 % |
| leituras | `leitura.traces-24h.p95` (ms) | 37,3 | 37,1 | 38,3 | 3,2 % |
| leituras | `leitura.trace.p50` (ms) | 7,8 | 7,5 | 8,7 | 15,0 % |
| leituras | `leitura.trace.p95` (ms) | 9,1 | 8,9 | 9,3 | 4,4 % |
| leituras | `leitura.sessoes.p50` (ms) | 39,9 | 39,4 | 40,5 | 2,7 % |
| leituras | `leitura.sessoes.p95` (ms) | 42,6 | 41,3 | 46,5 | 12,2 % |
| leituras | `leitura.sessao.p50` (ms) | 32,4 | 32,2 | 32,7 | 1,7 % |
| leituras | `leitura.sessao.p95` (ms) | 34,4 | 33,4 | 34,6 | 3,7 % |
| leituras | `leitura.runs.p50` (ms) | 18,9 | 18,3 | 19,3 | 5,1 % |
| leituras | `leitura.runs.p95` (ms) | 20,2 | 20,1 | 20,8 | 3,6 % |
| leituras | `leitura.run.p50` (ms) | 6,6 | 5,6 | 7,2 | 23,8 % |
| leituras | `leitura.run.p95` (ms) | 8,0 | 6,7 | 8,3 | 19,9 % |
| leituras | `leitura.run-metricas.p50` (ms) | 11,1 | 10,2 | 11,9 | 14,6 % |
| leituras | `leitura.run-metricas.p95` (ms) | 13,3 | 12,7 | 14,1 | 10,4 % |
| leituras | `leitura.datasets.p50` (ms) | 2,2 | 2,1 | 2,5 | 19,9 % |
| leituras | `leitura.datasets.p95` (ms) | 2,8 | 2,4 | 3,6 | 42,9 % |
| leituras | `leitura.dataset.p50` (ms) | 7,5 | 7,3 | 7,5 | 2,8 % |
| leituras | `leitura.dataset.p95` (ms) | 8,8 | 8,6 | 9,5 | 9,4 % |
| leituras | `leitura.experimentos.p50` (ms) | 2,1 | 2,1 | 2,2 | 5,1 % |
| leituras | `leitura.experimentos.p95` (ms) | 2,4 | 2,3 | 6,0 | 151,7 % |
| leituras | `leitura.prompts.p50` (ms) | 2,5 | 2,3 | 2,5 | 10,3 % |
| leituras | `leitura.prompts.p95` (ms) | 2,6 | 2,6 | 2,8 | 6,7 % |
| leituras | `leitura.gateway-stats.p50` (ms) | 1,1 | 0,981 | 1,2 | 15,1 % |
| leituras | `leitura.gateway-stats.p95` (ms) | 1,3 | 1,2 | 1,8 | 51,2 % |
| leituras | `leitura.gateway-logs.p50` (ms) | 2,1 | 1,9 | 2,1 | 11,6 % |
| leituras | `leitura.gateway-logs.p95` (ms) | 2,2 | 2,1 | 2,2 | 5,6 % |
| leituras | `leitura.gateway-provedores.p50` (ms) | 2,4 | 2,3 | 2,4 | 4,1 % |
| leituras | `leitura.gateway-provedores.p95` (ms) | 2,5 | 2,4 | 2,6 | 10,1 % |
| leituras | `leitura.anotacoes.p50` (ms) | 2,1 | 2,0 | 2,2 | 5,9 % |
| leituras | `leitura.anotacoes.p95` (ms) | 2,2 | 2,2 | 3,5 | 62,3 % |
| leituras | `leitura.alertas.p50` (ms) | 2,0 | 1,9 | 2,2 | 13,5 % |
| leituras | `leitura.alertas.p95` (ms) | 2,3 | 2,1 | 3,0 | 40,7 % |
| leituras | `leitura.drift.p50` (ms) | 2,5 | 2,2 | 2,6 | 16,1 % |
| leituras | `leitura.drift.p95` (ms) | 2,7 | 2,5 | 3,0 | 15,6 % |
| leituras | `leitura.modelos.p50` (ms) | 2,2 | 2,1 | 2,2 | 6,4 % |
| leituras | `leitura.modelos.p95` (ms) | 2,4 | 2,2 | 2,5 | 12,5 % |
