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


---

# Medidas do depois (AND-156)

> A queda com 16 e 64 clientes desta seção era do gerador de carga. Vale a carga repetida no fim deste arquivo. As outras métricas desta seção valem; o que saiu como pior está explicado no [catálogo](../catalogo-de-achados.md#o-que-saiu-como-pior).

Medição de 2026-12-26 (tarde), mesmo Mac, mesmas versões, mesmo Chromium (revisão 1255, via `MATRIX_CHROMIUM`), escala 1, 5 rodadas por medição. **Commit medido: `dd42f8a06d4fbce51ff74d20108efa799037ce25`** (`main` com os PRs 144 a 165). O `antes` é o `10239cafb853c27315fe047dc29f3018bc0246ff`.

## Pastas

- `depois/`: medição completa com perfil. `antes-contra-depois/`: comparação completa e os flame graphs da diferença (vermelho pesa mais depois, azul pesa menos).
- `antes-c64-N/`, `depois-c64-N/` (N = 1 a 3) e `antes-c64-N-contra-depois-c64-N/`: só a carga, 5 rodadas cada, alternando `10239caf` e `main` no mesmo clone (antes, depois, antes, depois…). No `10239caf` apliquei as duas edições da ferramenta (`MATRIX_CHROMIUM`) para a ferramenta ser a mesma nos dois lados, e as desfiz ao voltar ao `main`.
- `antes-x4/`, `depois-x4/`, `antes-x4-contra-depois-x4/`: leituras com 4 vezes mais dados (`--scale 4`).
- `ui-map-depois.md`: saída do `make ui-map`.

## Condições e o que atrapalhou

- Na tomada (100 %), `ollama ps` vazio, web, api e worker do compose parados, Spotlight calmo. Carga inicial da medição completa: 1,15. Não fechei nada.
- Os blocos de carga começaram com carga 2 a 3 nos "antes" e 4,7 a 5,8 nos "depois" (o aviso "máquina já está ocupada" saiu nos três "depois"). Esse número é a média de 1 minuto e inclui o fim da rodada anterior, mas a diferença é sistemática e pode ter pesado nos "depois" de 64 clientes. Não dá para separar isso do efeito do código só com estas medições.
- Nenhuma medição falhou, nenhum erro de carga (`*.erros` = 0). O único problema foi do `make ui-map`: o `python3` do sistema é o 3.9.6 e o script usa `zip(strict=...)`, então rodei o mesmo script com o Python do projeto (`uv run --project server python scripts/perf/ui_map.py`). O Makefile não foi mexido.
- A comparação completa usa o `antes` já medido (PR #153); por isso a carga foi medida de novo, alternando os códigos, nos blocos de carga.

## Resultado da comparação completa (`antes` contra `depois`)

153 dentro do ruído, **49 melhorou, 17 piorou**. Maiores ganhos: gravação OTLP 7 889 → 17 872 spans/s (+127 %), métricas 3 514 → 13 962 pontos/s (+297 %), OTLP com 1 cliente 15 → 60 req/s e com 16 clientes 73 → 234 req/s, sessão (leitura) 51 → 28 ms p95, visão geral 40 → 25 ms p95, tela da sessão 50 → 29 ms, treino 75 → 46 ms, espera do worker para começar 473 → 24 ms, JS das telas lineage, models e trace -20 % a -22 %. Chat e stream com 1 e 16 clientes: +15 % a +57 % req/s.

## Tudo o que piorou

| Métrica | Antes | Depois | Ganho | Ruído antes / depois |
|---|---:|---:|---:|---:|
| `carga.chat-hit.c16.p99` (ms) | 94,4 | 148,3 | -57,1 % | 11,2 % / 5,6 % |
| `carga.chat-hit.c64.p99` (ms) | 236,4 | 1 559 | -559,3 % | 11,1 % / 21,3 % |
| `carga.chat-hit.c64.rps` (req/s) | 448,1 | 196,6 | -56,1 % | 3,8 % / 59,1 % |
| `carga.chat-miss.c1.p99` (ms) | 10,3 | 10,9 | -6,3 % | 6,6 % / 4,5 % |
| `carga.chat-miss.c16.p99` (ms) | 90,5 | 145,2 | -60,6 % | 10,1 % / 9,7 % |
| `carga.chat-miss.c64.p50` (ms) | 141,4 | 261,2 | -84,7 % | 50,3 % / 16,8 % |
| `carga.otlp.c64.p99` (ms) | 510,6 | 2 040 | -299,5 % | 1,3 % / 15,7 % |
| `carga.otlp.c64.rps` (req/s) | 167,5 | 134,1 | -19,9 % | 3,9 % / 3,4 % |
| `carga.stream.c16.p99` (ms) | 94,6 | 141,4 | -49,5 % | 7,9 % / 6,5 % |
| `carga.stream.c64.p50` (ms) | 162,0 | 233,1 | -43,9 % | 10,0 % / 11,1 % |
| `carga.stream.c64.rps` (req/s) | 288,5 | 173,1 | -40,0 % | 66,7 % / 14,7 % |
| `navegador.experiments.dom` (nós) | 84,0 | 94,0 | -11,9 % | 0 % / 0 % |
| `navegador.lineage.fcp` (ms) | 36,0 | 44,0 | -22,2 % | 33,3 % / 9,1 % |
| `navegador.lineage.lcp` (ms) | 36,0 | 44,0 | -22,2 % | 33,3 % / 9,1 % |
| `navegador.overview.fcp` (ms) | 44,0 | 60,0 | -36,4 % | 27,3 % / 26,7 % |
| `navegador.traces.fcp` (ms) | 44,0 | 100,0 | -127,3 % | 18,2 % / 8,0 % |
| `tela.run.p50` (ms) | 12,9 | 13,7 | -6,5 % | 1,1 % / 3,4 % |

### O que se repete e o que não

- **Carga com 64 clientes piorou de forma repetida.** Nos 3 blocos alternados, o gateway (chat-hit, chat-miss, stream) caiu de cerca de 450 para cerca de 170 req/s e o p99 passou de ~220 ms para ~1 700 ms; o OTLP caiu de ~170 para ~135 req/s e o p99 de ~510 para ~2 050 ms. Os "antes" têm ruído de 1 % a 5 % nessas métricas, então o "antes" é estável e o "depois" é o que oscila (ruído de 10 % a 60 %). É um recuo real a investigar, não um acaso; a ressalva acima sobre a carga inicial maior nos "depois" vale, mas não explica 60 %.

| Métrica | bloco 1 (antes → depois, ganho) | bloco 2 | bloco 3 |
|---|---|---|---|
| `carga.chat-hit.c16.p99` | 88,2 → 147,0 (-66,6 %) | 84,5 → 142,0 (-68,0 %) | 84,0 → 147,2 (-75,4 %) |
| `carga.chat-hit.c64.rps` | 465,2 → 179,7 (-61,4 %) | 463,9 → 176,5 (-62,0 %) | 461,7 → 162,9 (-64,7 %) |
| `carga.chat-hit.c64.p99` | 221,1 → 1 750 (-691,8 %) | 221,5 → 1 638 (-639,6 %) | 221,6 → 1 727 (-679,2 %) |
| `carga.chat-miss.c64.rps` | 449,4 → 176,2 (-60,8 %) | 397,7 → 171,6 (-56,9 %) | 442,6 → 167,9 (-62,1 %) |
| `carga.otlp.c64.rps` | 170,0 → 133,3 (-21,6 %) | 170,2 → 134,6 (-20,9 %) | 168,8 → 137,5 (-18,5 %) |
| `carga.otlp.c64.p99` | 511,4 → 2 064 (-303,5 %) | 509,3 → 1 997 (-292,2 %) | 508,1 → 2 113 (-315,9 %) |
| `carga.stream.c64.rps` | 419,3 → 172,3 (-58,9 %) | 422,0 → 165,2 (-60,9 %) | 422,2 → 176,3 (-58,2 %) |
| `carga.stream.c64.p50` | 148,5 → 246,1 (-65,7 %) | 147,6 → 266,1 (-80,3 %) | 147,8 → 231,9 (-56,9 %) |
| `carga.chat-hit.c1.rps` | 217,8 → 325,2 (+49,3 %) | 218,3 → 325,9 (+49,3 %) | 208,1 → 329,7 (+58,4 %) |
| `carga.chat-hit.c16.rps` | 475,9 → 563,4 (+18,4 %) | 478,0 → 579,6 (+21,3 %) | 481,0 → 557,1 (+15,8 %) |
| `carga.otlp.c1.rps` | 15,2 → 59,8 (+293,4 %) | 15,0 → 59,9 (+299,3 %) | 15,0 → 59,8 (+298,7 %) |
| `carga.otlp.c16.rps` | 74,0 → 233,6 (+215,7 %) | 74,9 → 232,7 (+210,7 %) | 74,8 → 233,9 (+212,7 %) |

- **p99 com 16 clientes subiu** (chat-hit, chat-miss, stream: ~88 → ~145 ms), repetido nos 3 blocos, embora p50 e req/s com 16 clientes tenham melhorado. Mesma família do item anterior: a cauda piorou.
- **Navegador:** `navegador.traces.fcp` 44 → 100 ms, `navegador.overview.fcp` 44 → 60 ms, `navegador.lineage.fcp/lcp` 36 → 44 ms e `navegador.experiments.dom` +10 nós. Os tempos do navegador vêm em degraus de 4 ms e tinham ruído de 20 % a 35 % já no `antes`; com 5 rodadas, não tratar como prova. O LCP de `traces` e `overview` melhorou muito (352 → 100 e 336 → 60 ms).
- `tela.run.p50` 12,9 → 13,7 ms (+6 %, dentro do ruído por qualquer outra conta): provavelmente nada.
- **Leituras com 4 vezes mais dados:** nenhuma piorou, 19 melhoraram, 27 dentro do ruído. Sessão 90 → 34 ms p95, visão geral 84 → 58 ms p95; gravação OTLP 8 338 → 21 169 spans/s e métricas 3 669 → 14 684 pontos/s.

## Menus e ligações (`make ui-map`)

Itens no menu principal: **19**, em 4 grupos (antes: 23 numa lista só). Telas: 55. Ligações entre áreas diferentes: **59** (antes 37; subiu, porque as áreas passaram a se ligar mais). Áreas sem saída para outra área: **0** (antes 6). Áreas a que só se chega pelo menu: **0** (antes 5). A tabela completa está em `ui-map-depois.md`. Não medi as ligações desligadas na tela de uma run nem os 8 percursos (o `ui-map` não os imprime).


---

# Carga de novo, com o gerador corrigido (AND-156)

Medição de 2026-12-26 (noite), mesmo Mac, só o fluxo `carga` (1, 16 e 64 clientes), 5 rodadas por medição, sem perfil, 3 blocos alternados (antes, depois, antes, depois…). Substitui a leitura da carga com 64 clientes da seção anterior: aquela queda vinha do gerador de carga (os clientes dividiam um pool do httpx), não do MATRIX.

## Códigos medidos

- **Antes:** `10239cafb853c27315fe047dc29f3018bc0246ff`, num worktree separado, com `scripts/perf/` e `scripts/load_gateway_otlp.py` copiados da branch `claude/carga-sem-travar` (PR #167, ainda não mesclado), ou seja, a mesma ferramenta do depois (`TOOL_VERSION` 2). O código do MATRIX do worktree é o do commit; o ambiente Python foi o mesmo, com `PYTHONPATH` apontando para o `server/src` do worktree (conferido: o módulo importado era o do worktree).
- **Depois:** `b41c02c1` (`claude/carga-sem-travar`). Essa branch só muda a ferramenta; o código do MATRIX (`server`, `apps`, `sdk`) é o do `main` `e13182e`. Medições marcadas "sem mudanças locais" (`dirty: false`) nos dois lados.

## Condições

Na tomada, sem modo de pouca energia, `ollama ps` vazio, web, api e worker do compose parados (PostgreSQL, ClickHouse e apoio ligados), fila OTLP desligada. Não fechei nada.

| Bloco | Carga inicial antes | Carga inicial depois |
|---|---:|---:|
| 1 | 1,06 | 4,35 |
| 2 | 2,89 | 4,34 |
| 3 | 4,51 | 3,95 |

A carga inicial passou de 4 em três medições (depois-1: 4,35; depois-2: 4,34; antes-3: 4,51). É a média de 1 minuto e inclui o fim da rodada anterior; o script avisou "máquina já está ocupada" nessas. Mesmo assim os dois lados ficaram parecidos entre si, e o efeito medido é grande.

## Resultado por bloco (mediana das 5 rodadas)

| Bloco | Cenário | Clientes | req/s antes → depois | p50 ms antes → depois | p99 ms antes → depois | erros a/d | rodadas com p99>1 s a/d |
|---|---|---|---|---|---|---|---|
| 1 | chat-hit | 16 | 472,7 → 912,3 | 30,1 → 16,1 | 89,5 → 35,2 | 0/0 | 0/5 · 0/5 |
| 1 | chat-hit | 64 | 462,2 → 779,5 | 134,6 → 79,8 | 221,2 → 126,5 | 0/0 | 0/5 · 0/5 |
| 1 | chat-miss | 16 | 463,7 → 866,8 | 30,9 → 16,9 | 87,0 → 39,4 | 0/0 | 0/5 · 0/5 |
| 1 | chat-miss | 64 | 452,3 → 750,3 | 138,2 → 82,4 | 227,9 → 144,1 | 0/0 | 0/5 · 0/5 |
| 1 | stream | 16 | 434,5 → 803,5 | 32,9 → 18,2 | 92,2 → 41,5 | 0/0 | 0/5 · 0/5 |
| 1 | stream | 64 | 422,8 → 700,5 | 148,4 → 88,3 | 244,2 → 140,9 | 0/0 | 0/5 · 0/5 |
| 1 | otlp | 16 | 73,3 → 236,8 | 220,9 → 66,4 | 267,0 → 118,8 | 0/0 | 0/5 · 0/5 |
| 1 | otlp | 64 | 170,0 → 442,9 | 434,6 → 139,1 | 501,7 → 228,4 | 0/0 | 0/5 · 0/5 |
| 2 | chat-hit | 16 | 470,9 → 908,9 | 30,1 → 16,2 | 88,5 → 35,5 | 0/0 | 0/5 · 0/5 |
| 2 | chat-hit | 64 | 459,8 → 779,7 | 135,1 → 80,1 | 226,4 → 124,8 | 0/0 | 0/5 · 0/5 |
| 2 | chat-miss | 16 | 465,0 → 866,3 | 31,1 → 16,9 | 85,5 → 39,1 | 0/0 | 0/5 · 0/5 |
| 2 | chat-miss | 64 | 449,2 → 752,6 | 138,7 → 82,0 | 233,6 → 142,6 | 0/0 | 0/5 · 0/5 |
| 2 | stream | 16 | 434,2 → 810,3 | 32,8 → 18,1 | 92,6 → 41,8 | 0/0 | 0/5 · 0/5 |
| 2 | stream | 64 | 422,3 → 702,6 | 147,8 → 87,4 | 249,7 → 149,0 | 0/0 | 0/5 · 0/5 |
| 2 | otlp | 16 | 74,4 → 233,7 | 217,9 → 67,7 | 269,3 → 94,3 | 0/0 | 0/5 · 0/5 |
| 2 | otlp | 64 | 171,7 → 451,0 | 433,7 → 136,0 | 495,9 → 218,1 | 0/0 | 0/5 · 0/5 |
| 3 | chat-hit | 16 | 473,3 → 910,1 | 30,0 → 16,1 | 87,0 → 36,3 | 0/0 | 0/5 · 0/5 |
| 3 | chat-hit | 64 | 460,0 → 782,2 | 135,8 → 79,5 | 229,0 → 121,6 | 0/0 | 0/5 · 0/5 |
| 3 | chat-miss | 16 | 462,2 → 866,9 | 31,2 → 16,8 | 87,9 → 39,3 | 0/0 | 0/5 · 0/5 |
| 3 | chat-miss | 64 | 449,8 → 755,9 | 138,9 → 81,3 | 232,4 → 141,0 | 0/0 | 0/5 · 0/5 |
| 3 | stream | 16 | 435,5 → 806,4 | 32,8 → 18,2 | 92,2 → 41,9 | 0/0 | 0/5 · 0/5 |
| 3 | stream | 64 | 424,0 → 699,1 | 147,6 → 87,7 | 245,2 → 150,7 | 0/0 | 0/5 · 0/5 |
| 3 | otlp | 16 | 75,0 → 236,7 | 217,5 → 66,4 | 268,8 → 110,3 | 0/0 | 0/5 · 0/5 |
| 3 | otlp | 64 | 168,4 → 447,9 | 435,2 → 137,5 | 497,9 → 233,9 | 0/0 | 0/5 · 0/5 |

- **Erros:** zero em todas as cargas, nos dois lados e nos 3 blocos.
- **Regime lento (p99 acima de 1 s):** nenhuma das 5 rodadas de nenhuma medição, antes ou depois, com 16 ou 64 clientes. O regime lento de 1 a 2 s com 64 clientes, visto na medição anterior, não apareceu mais com o gerador corrigido.
- **Comparações** (`antes-carga2-N-contra-depois-carga2-N/comparacao.md`): bloco 1: 17 dentro do ruído, 35 melhorou, 1 piorou; blocos 2 e 3: 18 dentro do ruído, 35 melhorou, 0 piorou. A única "piora" (bloco 1) é `carga.chat-miss.c1.p99`, 10,3 → 11,1 ms (-7 %), que não se repetiu nos outros blocos.

## Leitura

Com o gerador corrigido, não há queda com 64 clientes: o gateway sobe de cerca de 450 para 700 a 780 req/s (+55 % a +70 %) e o OTLP de 170 para 445 req/s, com p50 e p99 menores nos dois lados do 16 e do 64. Os números se repetem nos 3 blocos com diferença de poucos por cento. Os números absolutos do "antes" com 64 clientes quase não mudaram em relação à medição anterior (a ferramenta velha ainda media bem lá); o que mudou foi o "depois", que estava subestimado pelo gerador.
