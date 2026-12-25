# Rotas A/B do gateway

G1 do Ciclo 11 (AND-137). Uma rota divide as chamadas de chat de um projeto entre modelos locais, para comparar dois
modelos com o uso de verdade. O app não muda: chama `model: "route/<nome>"` e o MATRIX escolhe o braço.

## Criar e chamar

```
POST /api/v1/gateway/routes          # admin do projeto; fica no log de auditoria
{"name": "chat", "arms": [
  {"name": "base",  "model": "ollama/qwen2.5:0.5b",     "weight": 3},
  {"name": "tuned", "model": "matrix/assistente@champion", "weight": 1}
]}
```

```
curl -s http://localhost:8000/api/v1/gateway/chat/completions \
  -H "Authorization: Bearer $MATRIX_VIRTUAL_KEY" \
  -H "x-matrix-session-id: conversa-42" \
  -H "Content-Type: application/json" \
  -d '{"model": "route/chat", "messages": [{"role": "user", "content": "Oi"}]}'
```

A resposta diz o braço em `x-matrix-route` e `x-matrix-route-arm` (e em `x_matrix.route`, também no fim do stream).

- **Braços:** de 1 a 8. O modelo é local (`ollama/<nome>`, `local` ou um nome de `MATRIX_GATEWAY_LOCAL_MODELS`) ou uma
  referência servida `matrix/<modelo>@<alias>` (`docs/serving.md`), que acompanha a promoção do alias. Provedor pago é
  recusado ao gravar, e na chamada o braço vai sempre para o provedor local.
- **Pesos:** relativos (3 e 1 dão 75% e 25%). Peso 0 pausa o braço.
- **`GET /routes`, `GET /routes/{nome}`** (leitura), **`PATCH /routes/{nome}`** (`arms` troca a lista inteira) e
  **`DELETE /routes/{nome}`**. O nome não muda, porque é a chave dos resultados.
- Na web: **AI Gateway → Rotas A/B** cria e edita a rota e mostra os braços lado a lado.
- No SDK Python: `client.routes.create/list/get/update/delete/results`.

## Quem vai para qual braço

O sorteio é um hash com pesos do nome da rota, do braço e da sessão, sem estado guardado:

1. com `x-matrix-session-id`, a mesma sessão fica sempre no mesmo braço;
2. sem ele, vale o trace do `traceparent`;
3. sem nenhum dos dois, vale o trace que o gateway abriu. O app que devolver esse trace na chamada seguinte continua no
   mesmo braço.

Mudar o peso de um braço só move sessões de ou para ele. O valor do cabeçalho não é gravado.

## Falhas

**O braço nunca é trocado em silêncio.** Se o modelo dele falha, a chamada falha e conta como erro dele. Cada braço
tem o seu disjuntor, separado do das chamadas sem rota: um modelo quebrado não bloqueia o outro. Um braço que deixou de
resolver (alias apagado, modelo fora da lista do operador) também é erro dele.

## Chave virtual

A lista `allowed_models` vale para **cada braço que pode ser sorteado**, pelo nome do modelo dele. Se um só não é
permitido, a chamada recebe 403, qualquer que seja a sessão. Pôr `route/<nome>` na lista não libera nada: quem edita a
rota poderia trocar os braços.

## Resultados

`GET /api/v1/gateway/routes/{nome}/results?window_hours=` (padrão: tudo o que o log guarda, 30 dias). Por braço:

| Campo | O que conta |
|---|---|
| `requests`, `successes`, `cache_hits`, `cancelled` | volume; só `successes` são respostas do modelo |
| `errors`, `error_rate` | falhas do braço sobre respostas mais falhas; `errors_not_called` são as que não chegaram ao modelo (disjuntor aberto, fila local cheia, referência que não resolve) |
| `latency_p50_ms`, `latency_p95_ms`, `latency_samples` | respostas do modelo, sem cache nem erros (as 5 000 mais recentes) |
| `ttft_p50_ms`, `ttft_p95_ms`, `ttft_samples` | só chamadas com `stream: true` |
| `input_tokens`, `output_tokens` | soma das respostas do modelo |
| `models` | modelos que o braço chamou (um alias promovido no meio do teste aparece aqui) |
| `scores` | média e número de amostras de cada nota dos traces, separada por juiz (ADR-021) |
| `simulated_scores` | notas da heurística offline: contadas, fora da média |
| `recent_traces` | os 5 traces mais recentes das chamadas do braço (`trace_id`, `ts`), para abrir no inspetor |

Sem dado o campo é `null`, nunca zero. Um braço conta desde `since`: quando entrou na rota ou trocou de modelo (uma chamada que
estava em curso na troca conta para o modelo novo, e aparece em `models` com o nome do antigo). Um trace
que passou por mais de um braço não entra em nenhuma média e aparece em `mixed_traces`. Chave com `trace_mode: off` não
gera trace, então as chamadas dela não têm notas.

O span leva `matrix.gateway.route_name` e `matrix.gateway.route_arm`; o log do gateway, `route_name` e `route_arm`
(`route` continua a ser o caminho HTTP).

## Fora do escopo

Embeddings (vetores de modelos diferentes não se comparam), provedor pago dentro de rota e teste de significância.
