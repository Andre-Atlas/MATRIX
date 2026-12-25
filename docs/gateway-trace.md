# Trace automático do gateway

X1 do Ciclo 10 (AND-125). Cada chamada de chat ao gateway (`POST /api/v1/gateway/chat/completions`, normal ou
`stream: true`) vira um span LLM no projeto de quem chamou, ao lado dos traces que chegam por `POST /v1/traces`.
Um app pessoal que só fala com o gateway aparece no inspector sem instrumentar nada.

## O que o span guarda

| Campo | De onde vem |
|---|---|
| `name` | `gateway.chat_completions` |
| `kind` | `LLM` (atributos OpenInference, normalizados pelo mesmo código da ingestão OTLP) |
| `model`, `provider` | o modelo e o provedor que responderam (`cache` num hit do cache exato) |
| `matrix.gateway.requested_model` | o modelo pedido; numa referência `matrix/<modelo>@<alias>` (G1 do Ciclo 9) também `matrix.gateway.served.*` com a versão, o alias e a tag local |
| `matrix.gateway.route_name`, `matrix.gateway.route_arm` | a rota A/B e o braço, numa chamada a `route/<nome>` (`docs/gateway-routes.md`) |
| `input_tokens`, `output_tokens` | os do log do gateway (os do provedor, ou a estimativa quando ele não informa) |
| `ttft_ms` | só no streaming: tempo até o primeiro chunk (também um evento `first_token`) |
| `duration_ms`, `matrix.gateway.latency_ms` | duração da chamada |
| `cost_usd` | o custo que o gateway cobrou; zero para modelo local (`ollama`), simulado (`mock`) e hit do cache |
| `status`, `status_message` | `error` com a mensagem já higienizada do gateway; `http.status_code` quando a chamada foi recusada (403, 429, 503...) |
| `matrix.gateway.status` | `DIRECT`, `FALLBACK`, `CACHE_HIT`, `ERROR` ou `CANCELLED`, como no log |
| eventos `gateway.attempt_error` | cada provedor que falhou antes do fallback responder |
| `input_messages`, `output` | o conteúdo, com a redação abaixo (só no modo `full`) |
| `invocation_parameters` | parâmetros numéricos (`temperature`, `max_tokens`, `top_p`, `seed`...); os outros (`tools`, `stop`, `user`...) só pelo nome, em `other_params` |
| `matrix.gateway.virtual_key_id`, `..._prefix` | a chave virtual da chamada, quando houver |

## Trace de quem chama

Com um cabeçalho W3C `traceparent` válido no pedido, o span entra no trace do app como filho do span indicado.
Sem ele, ou com um inválido (versão `ff`, ids zerados, tamanho errado), começa um trace novo. A resposta traz
`x-matrix-trace-id` e `x-matrix-span-id` (e `x_matrix.trace` no corpo e no último chunk do stream) para o app achar
o span.

```
curl -s http://localhost:8000/api/v1/gateway/chat/completions \
  -H "Authorization: Bearer $MATRIX_VIRTUAL_KEY" \
  -H "traceparent: 00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01" \
  -H "Content-Type: application/json" \
  -d '{"model": "local", "messages": [{"role": "user", "content": "Oi"}]}'
```

## Conteúdo e redação

O conteúdo das mensagens passa pela mesma redação dos textos de modelo que o MATRIX grava
(`safety.evaluator.redact_sensitive`): CPF (com ou sem pontos), número de cartão, chaves de API e do MATRIX, chaves da AWS, tokens do
GitHub, JWT e senhas viram `[redacted:...]`, também no nome do modelo pedido e no das ferramentas. Partes que não são texto (imagem, áudio) não são copiadas, só contadas em
`matrix.gateway.media_parts_not_copied`.

Cada chave virtual escolhe o `trace_mode`:

| Modo | O que grava |
|---|---|
| `full` (padrão) | o span com o conteúdo redigido |
| `metadata` | o span sem conteúdo nenhum: nem mensagens, nem resposta, nem o texto de um erro do provedor, que pode citar o pedido (o status HTTP fica) |
| `off` | nada |

```
POST  /api/v1/gateway/keys          {"name": "app", "trace_mode": "metadata"}
PATCH /api/v1/gateway/keys/{id}     {"trace_mode": "off"}    # admin do projeto; fica no log de auditoria
```

O log de chamadas do gateway é outra tabela: ele não guarda mensagens, mas guarda o texto do erro em qualquer modo.

Chamadas com sessão ou chave de projeto (sem chave virtual) usam `full`.

## Fora do caminho da resposta

A chamada só põe um registro pequeno numa fila em memória. Uma thread em segundo plano monta o span (a redação
também roda lá), grava em lote no armazenamento de spans e roda os ganchos de ingestão (regras e avaliação online),
como a ingestão OTLP. Falha ao gravar tenta mais uma vez e depois descarta; fila cheia
(`MATRIX_GATEWAY_TRACE_MAX_PENDING`, padrão 10 000 spans) descarta o span novo. Nenhum dos dois chega a quem chamou.
Os descartes aparecem em `matrix_gateway_trace_spans_total{outcome="dropped"}` (`docs/metrics.md`). Numa parada
normal, a API grava o que está na fila por até `MATRIX_OTLP_QUEUE_DRAIN_SECONDS`.

`MATRIX_GATEWAY_TRACE=false` desliga o recurso inteiro.

## Fora do escopo

- Embeddings (`POST /embeddings`) não geram span.
- A retenção é a do armazenamento de spans; o volume extra no ClickHouse é um span por chamada de chat.
