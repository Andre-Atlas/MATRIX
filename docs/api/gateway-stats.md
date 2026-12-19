# Contrato: `GET /api/v1/gateway/stats`

Estatísticas do gateway de IA do projeto da sessão, calculadas sobre os registros reais de
`gateway_requests`. Papel mínimo: viewer. Implementação: `server/src/matrix_server/gateway/stats.py`.

## Parâmetros

| Parâmetro | Tipo | Padrão | Limites | Significado |
|---|---|---|---|---|
| `window_hours` | int | 24 | 1 a 720 (422 fora disso) | Janela das métricas, contada para trás a partir de agora. Também é limitada por `retention_days` do gateway (30 dias). |

O resultado é guardado em memória por **(gateway, projeto, janela)** por `MATRIX_GATEWAY_STATS_TTL_S`
segundos (padrão 5; `0` desliga). Só expira por tempo; os dados podem ter até esse atraso. `generated_at`
diz quando o agregado foi calculado. A saúde dos provedores (`circuit_breaker`, `healthy_providers`) é
sempre atual.

## Campos que já existiam (inalterados na forma)

`total_requests`, `cache_hits`, `cache_hit_rate`, `tokens_saved`, `cost_saved_usd`, `saved_cost_usd`,
`total_cost_usd`, `avg_latency_ms`, `latency_p50_ms`, `latency_p99_ms`, `active_providers`,
`healthy_providers`, `fallback_events_24h`. Mudança de escopo: antes cobriam toda a retenção; agora cobrem
`window_hours` (R-7). Aqui `0.0` com janela vazia é mantido por compatibilidade; para dados que não podem
ser inventados use os campos novos, que devolvem `null`. `latency_p50_ms`/`latency_p99_ms` são sobre todas as
linhas (erros e cache incluídos), até as 5000 mais recentes.

## Campos novos (somente acréscimos)

| Campo | Tipo | Significado |
|---|---|---|
| `window_hours` | int | Janela efetivamente usada (após os limites). |
| `window_start`, `generated_at` | string ISO-8601 UTC | Início da janela e instante do cálculo. |
| `simulated_requests` | int | Chamadas da janela registradas com `simulated=true` (provedor `mock`/simulado). |
| `unattributed_errors` | int | Erros registrados sem provedor (`provider="none"`: nenhum provedor configurado ou todos falharam antes de escolher um). Não entram em `providers`. |
| `cache` | objeto | Ver abaixo. |
| `providers` | lista | Um item por provedor registrado **ou** que teve chamadas na janela. |

### `cache`

| Campo | Tipo | Significado |
|---|---|---|
| `hits` | int | Respostas servidas do cache. |
| `requests` | int | Todas as chamadas da janela (denominador da taxa). |
| `hit_rate` | float \| null | `hits / requests`, 4 casas. `null` sem chamadas. |
| `latency_p50_ms`, `latency_p99_ms` | float \| null | Latência das respostas do cache. `null` sem nenhum acerto. |
| `latency_samples` | int | Quantas latências entraram no cálculo. |
| `latency_sampled` | bool | `true` se havia mais que o limite (5000) e só as mais recentes foram usadas. |

Acertos de cache são gravados com o provedor `cache`; por isso a taxa de acerto por provedor não existe: o
cache vale para o projeto.

### `providers[]`

| Campo | Tipo | Significado |
|---|---|---|
| `name` | string | Nome do provedor. |
| `requests` | int | Chamadas ao provedor na janela (sem acertos de cache), incluindo canceladas. |
| `successes` | int | Chamadas com status `DIRECT` ou `FALLBACK`. |
| `errors` | int | Chamadas com status `ERROR`. `CANCELLED` não é sucesso nem erro. |
| `error_rate` | float \| null | `errors / (successes + errors)`. `null` se não houve nenhuma das duas. |
| `availability` | float \| null | `successes / (successes + errors)` (= `1 - error_rate`). `null` nos mesmos casos. |
| `latency_p50_ms`, `latency_p99_ms` | float \| null | Percentis (interpolação linear) da latência das chamadas **bem-sucedidas**; erros falham rápido e distorceriam a mediana. `null` sem nenhum sucesso. |
| `latency_samples` | int | Latências usadas. |
| `latency_sampled` | bool | `true` se houve mais sucessos que o limite (5000) e só os mais recentes entraram. |
| `simulated` | bool \| null | `true` se **alguma** chamada da janela foi registrada como simulada; `false` se todas foram reais; `null` sem chamadas. Derivado dos registros, não do tipo do provedor. A interface deve mostrar o selo "simulado" quando for `true`. |
| `simulated_requests` | int | Quantas chamadas simuladas (quando >0 e <`requests`, as métricas misturam real e simulado). |
| `circuit_breaker` | string \| null | Estado atual do disjuntor do projeto (`CLOSED`, `OPEN`, `HALF_OPEN`); `null` se ainda não foi criado. |

Regra geral: **sem dados, `null`; nunca `0` inventado.** `0` só aparece como contagem real.

## Cálculo e portabilidade

Contagens e somas saem de um único `GROUP BY provider` no banco. Os percentis são calculados em Python
sobre as latências mais recentes (até 5000 por série), então o resultado é idêntico em SQLite e PostgreSQL.
