# Contrato: `GET /api/v1/gateway/stats`

Estatísticas do gateway de IA do projeto da sessão, calculadas sobre os registros reais de
`gateway_requests`. Papel mínimo: viewer. Implementação: `server/src/matrix_server/gateway/stats.py`.

## Parâmetros

| Parâmetro | Tipo | Padrão | Limites | Significado |
|---|---|---|---|---|
| `window_hours` | int | 24 | 1 a 720 (422 fora disso) | Janela das métricas, contada para trás a partir de agora. Também é limitada por `retention_days` do gateway (30 dias); a resposta devolve a janela efetiva. |

O resultado é guardado em memória por **(gateway, projeto, janela efetiva)** por `MATRIX_GATEWAY_STATS_TTL_S`
segundos (padrão 5; `0` desliga), no máximo 8 janelas por projeto e 256 no total (um projeto não expulsa
as entradas dos outros). Só expira por tempo; os dados podem ter até esse atraso. `generated_at`
diz quando o agregado foi calculado. A saúde dos provedores (`circuit_breaker`, `healthy_providers`) é
sempre atual.

## Campos que já existiam (inalterados na forma)

`total_requests`, `cache_hits`, `cache_hit_rate`, `tokens_saved`, `cost_saved_usd`, `saved_cost_usd`,
`total_cost_usd`, `avg_latency_ms`, `latency_p50_ms`, `latency_p99_ms`, `active_providers`,
`healthy_providers`, `fallback_events_24h`. Mudança de escopo: antes cobriam toda a retenção; agora cobrem
`window_hours` (R-7). Aqui `0.0` com janela vazia é mantido por compatibilidade; para dados que não podem
ser inventados use os campos novos, que devolvem `null`. `latency_p50_ms`/`latency_p99_ms` são sobre todas as
linhas de pedido (erros e cache incluídos), até as 5000 mais recentes. As linhas `ATTEMPT_ERROR` (tentativas de
cascata que falharam, ver `providers[].errors`) não são pedidos: ficam fora de todos esses campos, do bloco
`cache`, de `simulated_requests`, de `GET /gateway/logs` e de `total_requests` em `GET /gateway/providers`.

## Campos novos (somente acréscimos)

| Campo | Tipo | Significado |
|---|---|---|
| `window_hours` | int | Janela efetivamente usada (após os limites). |
| `window_start`, `generated_at` | string ISO-8601 UTC | Início da janela e instante do cálculo. |
| `simulated_requests` | int | Chamadas da janela registradas com `simulated=true` (provedor `mock`/simulado). |
| `unattributed_errors` | int | Pedidos que terminaram em erro sem provedor (`provider="none"`: nenhum provedor configurado, ou todos os provedores da cascata falharam). Não entram em `providers`; as tentativas que falharam nessa cascata entram, cada uma no seu provedor (ver `providers[].errors`). |
| `provider_errors_scope` | string | Sempre `"all_attempts"`: `providers[].errors` conta toda tentativa que falhou, inclusive as que o fallback recuperou. (Até a revisão do ciclo 4 era `"final_attempt"`, que só contava a tentativa que encerrou o pedido.) |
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
| `simulated` | bool \| null | `true` se algum acerto de cache repetiu uma resposta simulada (`mock`); `false` se todos eram reais; `null` sem acertos. |
| `simulated_requests` | int | Quantos acertos de cache foram simulados. |

Acertos de cache são gravados com o provedor `cache`; por isso a taxa de acerto por provedor não existe: o
cache vale para o projeto.

### `providers[]`

| Campo | Tipo | Significado |
|---|---|---|
| `name` | string | Nome do provedor. |
| `requests` | int | Chamadas ao provedor na janela (sem acertos de cache), incluindo canceladas e as tentativas de cascata que falharam (`ATTEMPT_ERROR`). Por isso a soma de `providers[].requests` pode passar de `total_requests`, que conta pedidos. |
| `successes` | int | Chamadas com status `DIRECT` ou `FALLBACK`. |
| `errors` | int | Chamadas com status `ERROR` mais as tentativas de cascata que falharam (`ATTEMPT_ERROR`). Numa cascata sem `provider` explícito o roteador grava uma linha `ATTEMPT_ERROR` para cada provedor que falhou (erro do provedor ou exceção; não para "não configurado" nem para disjuntor aberto, que não chegam a chamar), também quando um provedor seguinte respondeu. Com `provider` explícito a própria linha `ERROR` do pedido já leva o provedor, então nada é gravado a mais. `CANCELLED` não é sucesso nem erro. |
| `error_rate` | float \| null | `errors / (successes + errors)`. `null` se não houve nenhuma das duas. |
| `availability` | float \| null | `successes / (successes + errors)` (= `1 - error_rate`). `null` nos mesmos casos. |
| `latency_p50_ms`, `latency_p99_ms` | float \| null | Percentis (interpolação linear) da latência das chamadas **diretas bem-sucedidas** (`DIRECT`). Erros falham rápido e distorceriam a mediana; a latência gravada num `FALLBACK` inclui o tempo dos primários que falharam antes, então não é a latência deste provedor. `null` sem nenhuma chamada `DIRECT`. |
| `latency_samples` | int | Latências usadas. |
| `latency_sampled` | bool | `true` se houve mais chamadas `DIRECT` que o limite (5000) e só as mais recentes entraram. |
| `simulated` | bool \| null | `true` se **alguma** chamada da janela foi registrada como simulada; `false` se todas foram reais; `null` sem chamadas. Derivado dos registros, não do tipo do provedor. A interface deve mostrar o selo "simulado" quando for `true`. |
| `simulated_requests` | int | Quantas chamadas simuladas (quando >0 e <`requests`, as métricas misturam real e simulado). |
| `circuit_breaker` | string \| null | Estado atual do disjuntor do projeto (`CLOSED`, `OPEN`, `HALF_OPEN`); `null` se ainda não foi criado. |

Regra geral: **sem dados, `null`; nunca `0` inventado.** `0` só aparece como contagem real.

## Cálculo e portabilidade

Contagens e somas saem de um único `GROUP BY provider` no banco. Os percentis são calculados em Python
sobre as latências mais recentes (até 5000 por série), então o resultado é idêntico em SQLite e PostgreSQL.

# Contrato: `GET /api/v1/gateway/providers`

Lista os provedores registrados com a saúde e os campos que já existiam (`name`, `circuit_breaker`,
`failure_count`, `failure_threshold`, `avg_latency_ms`, `total_requests`, `models`, `simulated`,
`supports_stream`, `supports_embeddings`), inalterados: cobrem toda a retenção, `simulated` vem do tipo do
provedor e `avg_latency_ms` continua `0.0` sem chamadas, por compatibilidade. Papel mínimo: viewer.

Acréscimos (M1):

| Campo | Tipo | Significado |
|---|---|---|
| parâmetro `window_hours` | int | Igual ao de `/gateway/stats` (padrão 24, 1 a 720, 422 fora). |
| `window_hours`, `window_start`, `generated_at` | int, string, string | Janela efetiva das métricas. |
| `providers[].metrics` | objeto \| null | O item de `providers[]` de `/gateway/stats` para esse provedor, na mesma janela e com o mesmo cache: `requests`, `successes`, `errors`, `error_rate`, `availability`, `latency_p50_ms`, `latency_p99_ms`, `latency_samples`, `latency_sampled`, `simulated` (derivado dos registros), `simulated_requests`, `circuit_breaker`. Mesma regra: sem dados, `null`. |
