# Medidas do antes (AND-146)

Medição feita em 2026-12-26 no MacBook Pro M5 Pro (15 CPUs, 24 GB), na tomada, Python 3.14.9, Node 22.24.0, bancos PostgreSQL e ClickHouse do compose (`matrix_perf`), escala 1, 5 rodadas por medição.

**Commit do main usado: `10239cafb853c27315fe047dc29f3018bc0246ff`** (merge do PR #152). A medição saiu marcada como "com mudanças locais" por causa de duas edições só da ferramenta de medição (variável `MATRIX_CHROMIUM` em `scripts/perf/bench.py` e `apps/web/e2e/perf-browser.cjs`, para usar o Chromium já instalado, revisão 1255, em vez de baixar outro); o código do MATRIX medido é o do commit. O depois deve usar o mesmo Chromium.

## Pastas

- `antes/`: medição completa com perfil (flame graphs em `antes/flame/`, `matrix.html` é a soma por componente).
- `antes-bis/`: a mesma medição repetida sem mudar nada, sem perfil.
- `antes-contra-antes-bis/comparacao.md`: o ruído da máquina. Resultado: 216 métricas dentro do ruído, 3 "melhoraram" sem nada ter mudado.

## Condições e o que atrapalhou

- Carga da máquina no começo: 3,5 (antes) e 8,05 (antes-bis); o script avisou "máquina já está ocupada". Não fechei aplicativos. Processos do sistema ativos: `spotlightknowledged`, `hybridsearchd` (indexação do Spotlight), `appinstalld`, `MediaAnalysis`, `BackgroundShortcutRunner`; a VM do Docker (`Virtualization`) também consumia CPU com os contêineres de apoio de pé.
- `ollama ps` vazio (descarreguei o `all-minilm` que ainda estava em memória). Web, api e worker do compose parados; ficaram PostgreSQL, ClickHouse e os demais contêineres de apoio (RustFS, Prometheus, backup-status).
- Nenhuma carga com erro: todas as métricas `*.erros` são 0 nas duas medições.
- Primeira tentativa abortou na conferência de pré-requisitos (Chromium do Playwright na revisão 1260 não instalado; o cache tem a 1255). Corrigi a ferramenta e rodei a medição inteira do zero.

## Métricas instáveis

### Mudaram entre duas medições iguais (não servem de prova)

- `carga.stream.c64.rps`: 288.5 → 418.5 req/s (ruído 66.7 % / 2.1 %)
- `carga.stream.c64.p50`: 162 → 149.5 ms (ruído 10.0 % / 2.3 %)
- `carga.stream.c64.p99`: 1154 → 246.8 ms (ruído 110.9 % / 3.7 %)

Todas do cenário `carga.stream.c64` (streaming com 64 clientes): a primeira medição teve rodadas muito lentas.

### Ruído de 25 % ou mais em alguma das duas medições (59 de 219 métricas)

**carga** (10):
- `carga.chat-miss.c64.rps`: 60.2 % / 1.6 %
- `carga.chat-miss.c64.p50`: 50.3 % / 2.2 %
- `carga.chat-miss.c64.p99`: 677.0 % / 3.1 %
- `carga.chat-hit.c64.rps`: 3.8 % / 41.3 %
- `carga.chat-hit.c64.p50`: 5.0 % / 35.9 %
- `carga.chat-hit.c64.p99`: 11.1 % / 152.0 %
- `carga.stream.c1.rps`: 14.8 % / 40.5 %
- `carga.stream.c1.p99`: 12.8 % / 119.9 %
- `carga.stream.c64.rps`: 66.7 % / 2.1 %
- `carga.stream.c64.p99`: 110.9 % / 3.7 %

**gravacao** (3):
- `gravacao.otlp.spans_por_s`: 24.3 % / 25.5 %
- `gravacao.metricas.pontos_por_s`: 3.5 % / 40.2 %
- `gravacao.dataset.ms_por_item`: 46.1 % / 50.1 %

**leitura** (17):
- `leitura.auth-me.p50`: 39.1 % / 32.7 %
- `leitura.auth-me.p95`: 105.7 % / 42.0 %
- `leitura.trace.p95`: 31.2 % / 10.0 %
- `leitura.datasets.p95`: 22.5 % / 27.9 %
- `leitura.dataset.p50`: 10.9 % / 46.9 %
- `leitura.dataset.p95`: 64.2 % / 44.8 %
- `leitura.experimentos.p50`: 14.1 % / 31.3 %
- `leitura.experimentos.p95`: 46.2 % / 24.8 %
- `leitura.prompts.p50`: 14.3 % / 45.8 %
- `leitura.prompts.p95`: 44.9 % / 45.8 %
- `leitura.gateway-stats.p95`: 35.5 % / 29.7 %
- `leitura.gateway-logs.p95`: 42.8 % / 27.8 %
- `leitura.gateway-provedores.p95`: 31.4 % / 29.6 %
- `leitura.alertas.p95`: 12.1 % / 49.5 %
- `leitura.drift.p50`: 35.2 % / 37.9 %
- `leitura.drift.p95`: 47.9 % / 60.2 %
- `leitura.modelos.p95`: 13.4 % / 44.8 %

**memoria** (1):
- `memoria.web_mb`: 29.3 % / 27.7 %

**navegador** (26):
- `navegador.overview.fcp`: 27.3 % / 30.0 %
- `navegador.overview.script`: 28.4 % / 24.3 %
- `navegador.overview.layout`: 93.8 % / 103.6 %
- `navegador.traces.script`: 98.1 % / 1159.7 %
- `navegador.traces.layout`: 92.0 % / 62.5 %
- `navegador.trace.script`: 21.3 % / 129.6 %
- `navegador.trace.layout`: 86.0 % / 81.8 %
- `navegador.experiments.fcp`: 36.4 % / 20.0 %
- `navegador.experiments.lcp`: 36.4 % / 20.0 %
- `navegador.experiments.script`: 120.9 % / 108.6 %
- `navegador.experiments.layout`: 95.1 % / 102.7 %
- `navegador.dataset.layout`: 45.1 % / 12.9 %
- `navegador.run.fcp`: 21.4 % / 30.8 %
- `navegador.run.lcp`: 21.4 % / 30.8 %
- `navegador.run.script`: 99.9 % / 20.3 %
- `navegador.run.layout`: 98.8 % / 100.4 %
- `navegador.models.fcp`: 27.3 % / 40.0 %
- `navegador.models.lcp`: 27.3 % / 40.0 %
- `navegador.models.script`: 104.2 % / 89.8 %
- `navegador.models.layout`: 233.8 % / 199.6 %
- `navegador.gateway.script`: 102.5 % / 16.0 %
- `navegador.gateway.layout`: 174.6 % / 81.5 %
- `navegador.lineage.fcp`: 33.3 % / 22.2 %
- `navegador.lineage.lcp`: 33.3 % / 22.2 %
- `navegador.lineage.script`: 25.7 % / 741.9 %
- `navegador.lineage.layout`: 254.7 % / 208.9 %

**tela** (1):
- `tela.alerts.p50`: 28.3 % / 5.0 %

**worker** (1):
- `worker.drift.ms`: 9.8 % / 38.1 %

Uso: uma melhora só conta com faixas separadas, mediana mudando 5 % ou mais **e** a métrica fora desta lista, ou com ganho muito maior que o ruído listado.
