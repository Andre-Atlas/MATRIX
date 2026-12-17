# Contrato L2: gateway local, SSE e chaves virtuais (para o web, A3)

Tarefa C4 (AND-48). Decisões: [ADR-011](../../../adr/011-gateway.md) (gateway, chaves virtuais) e [ADR-016](../../../adr/016-tudo-local-ollama.md) (Ollama local). Servidor: `server/src/matrix_server/gateway/` e `api/gateway.py`. Migração: fragmento `server/migrations/fragments/l2_gateway.py` (tabela `gateway_virtual_keys`), montado na 0010 pelo C8.

Prefixo de todas as rotas: `/api/v1/gateway`. Erros seguem o padrão da API: `{"detail": ...}`, onde `detail` é texto ou `{"code", "message", ...}`.

## Autenticação

| Rota | Quem pode |
|---|---|
| `POST /chat/completions`, `POST /embeddings` | sessão com papel **member+** (`X-Matrix-Project`), chave de API com `write`, ou **chave virtual** `mxv_…` do projeto |
| `GET /stats`, `/providers`, `/rules`, `/logs` | viewer+ (chave virtual **não** entra: 401) |
| `GET/POST /keys`, `DELETE /keys/{id}` | **admin+**, só sessão de usuário (chave de API nunca é admin: 403) |

Chave virtual: `Authorization: Bearer mxv_<8 hex>_<segredo>`. O projeto vem da chave; `X-Matrix-Project` é opcional e, se vier diferente, dá 404. Chave revogada, expirada ou inválida: 401. Em qualquer rota fora das duas de inferência ela dá 401 (não acessa a API de dados).

## Selo real/simulado

- Resposta JSON: `x_matrix.simulated` (`false` = modelo de verdade; `true` = provedor `mock`). Cabeçalho `x-matrix-simulated: true|false`.
- Respostas do Ollama local são **sempre** `simulated: false`. Só o provedor `mock`, pedido explicitamente (`provider: "mock"`), é `true`. Nunca há mock silencioso: sem provedor configurado a resposta é 503 `provider_not_configured`.
- Mostre o selo com texto ("modelo real" / "simulado"), não só cor.

## `POST /chat/completions`

Corpo (compatível com OpenAI; campos extras desconhecidos são descartados e listados em `x-matrix-warnings`):

```json
{
  "model": "local",
  "messages": [{"role": "user", "content": "Olá"}],
  "temperature": 0.7,
  "max_tokens": 256,
  "stream": false,
  "provider": null
}
```

Escolha do provedor:

| `model` / `provider` | Vai para |
|---|---|
| `"local"` ou `"ollama/local"` | Ollama, modelo de chat do operador (`MATRIX_LOCAL_CHAT_MODEL`, padrão `qwen2.5:0.5b`) |
| `"ollama/<nome>"` ou um nome local permitido (ex. `"qwen2.5:0.5b"`) | Ollama, esse modelo |
| `provider: "ollama"\|"openai"\|"anthropic"\|"mock"` | esse provedor (com `ollama`, o `model` tem de ser local) |
| qualquer outro nome | cascata `openai` → `anthropic` |

Modelos locais permitidos: os de `MATRIX_LOCAL_CHAT_MODEL`, `MATRIX_LOCAL_EMBED_MODEL`, `MATRIX_LOCAL_VISION_MODEL` e `MATRIX_GATEWAY_LOCAL_MODELS` (lista do operador). Modelos `*-cloud` do Ollama são sempre recusados. A lista atual aparece em `GET /providers` (`providers[name="ollama"].models`); use-a no seletor do playground.

Resposta sem streaming (200): objeto `chat.completion` do OpenAI mais

```json
"usage": {"prompt_tokens": 31, "completion_tokens": 10, "total_tokens": 41},
"x_matrix": {"simulated": false, "provider": "ollama", "cache": "MISS", "usage_estimated": false, "warnings": ["dropped_param:foo"]}
```

`usage_estimated: true` (só aparece quando é verdade) indica que o provedor não devolveu `usage` e o gateway estimou (≈ 4 caracteres ASCII por token, 1 por caractere não ASCII). Cabeçalhos: `x-matrix-cache` (`HIT`/`MISS`), `x-matrix-provider`, `x-matrix-simulated`, `x-matrix-warnings` (opcional).

### Streaming (`"stream": true`)

Resposta `200` com `content-type: text/event-stream`, `cache-control: no-cache`, `x-accel-buffering: no` e os mesmos `x-matrix-*` (com `x-matrix-cache: BYPASS`: streaming não usa cache). Eventos, cada um `data: <json>\n\n`:

1. Chunks `chat.completion.chunk` do OpenAI, um por pedaço de texto: `choices[0].delta.content`.
2. Um chunk final com `"choices": []`, `usage` (do provedor ou estimado) e `x_matrix` (`simulated`, `provider`, `cache: "BYPASS"`, `usage_estimated`).
3. `data: [DONE]`.

Erro **depois** do primeiro byte: um evento `data: {"error": {"message": "...", "type": "provider_error", "code": "upstream_stream_error"}, "x_matrix": {...}}` e o stream termina **sem** `[DONE]`. Erro **antes** do primeiro byte (validação, limite, provedor fora): resposta JSON normal com o status de erro (abaixo). A troca de provedor (fallback) só acontece antes do primeiro byte.

No navegador use `fetch` + `response.body.getReader()` (o `EventSource` não faz POST). Para cancelar, `AbortController.abort()`: o gateway percebe a desconexão na hora, fecha a conexão com o Ollama (a geração para) e grava a requisição com `status: "CANCELLED"` (`status_code: 499`) e os tokens produzidos até ali. Streaming hoje: `ollama`, `openai`, `mock`; `anthropic` responde 422 `stream_not_supported`.

## `POST /embeddings`

```json
{"model": "local", "input": ["texto 1", "texto 2"], "provider": null, "dimensions": null}
```

`input`: texto ou lista de 1 a 256 textos (até 100 000 caracteres cada). `model: "local"` usa `MATRIX_LOCAL_EMBED_MODEL` (padrão `all-minilm`, 384 dimensões). Nome local → Ollama; outro nome → `openai`; `provider: "mock"` gera vetores determinísticos de 16 dimensões (`simulated: true`). Resposta (200), formato OpenAI:

```json
{"object": "list", "model": "all-minilm",
 "data": [{"object": "embedding", "index": 0, "embedding": [0.01, ...]}],
 "usage": {"prompt_tokens": 4, "total_tokens": 4},
 "x_matrix": {"simulated": false, "provider": "ollama", "cache": "BYPASS"}}
```

Sem cache e sem fallback entre provedores (vetores de modelos diferentes não se misturam). `anthropic` → 422 `embeddings_not_supported`.

## Chaves virtuais (`/keys`)

### `POST /keys` (admin) → 201

```json
{"name": "playground", "rpm_limit": 60, "tpm_limit": 20000, "budget_usd": 5.0, "budget_tokens": 1000000,
 "allowed_models": ["local", "qwen2.5:0.5b"], "expires_at": "2027-01-31T00:00:00Z"}
```

Só `name` (1 a 200 caracteres) é obrigatório; o resto é opcional (`null` = sem limite próprio; os limites do projeto sempre valem). `rpm_limit` 1..1 000 000, `tpm_limit` 1..10⁹, `budget_usd` ≥ 0, `budget_tokens` ≥ 1, `allowed_models` até 50 nomes (comparados com o `model` pedido, o modelo resolvido ou `provedor/modelo`), `expires_at` no futuro. Campo desconhecido → 422.

Resposta: `{"key": VirtualKey, "secret": "mxv_…"}`. **O `secret` aparece só nesta resposta**; o servidor guarda apenas o SHA-256. A tela deve mostrar o segredo uma vez, com botão de copiar e aviso de que não será mostrado de novo.

### `GET /keys` (admin) → 200 `{"items": [VirtualKey], "total": n}` (ordem de criação)

```json
{
  "id": "…", "name": "playground", "prefix": "1a2b3c4d", "display": "mxv_1a2b3c4d_…",
  "status": "active",
  "created_at": "2026-12-16T18:00:00Z", "created_by": "<user id>",
  "last_used_at": null, "revoked_at": null, "expires_at": null,
  "limits": {"rpm": 60, "tpm": 20000, "budget_usd": 5.0, "budget_tokens": 1000000},
  "usage": {"spent_usd": 0.0, "spent_tokens": 0, "requests": 0},
  "allowed_models": ["local", "qwen2.5:0.5b"]
}
```

`status`: `active` | `revoked` | `expired`. `last_used_at` tem resolução de 1 minuto. Modelos locais custam US$ 0 (`spent_usd` fica 0); use `budget_tokens` para limitar uso local.

### `DELETE /keys/{id}` (admin) → 204

Idempotente. Chave de outro projeto ou inexistente: 404. Criação e revogação geram linhas `gateway_key.create` / `gateway_key.revoke` no log de auditoria do projeto (sem segredo).

## Erros das rotas de inferência

| Status | `detail.code` | Quando |
|---|---|---|
| 400 | `model_not_allowed` | modelo local fora da lista do operador, ou `*-cloud` |
| 400 | `unknown_provider` | `provider` desconhecido |
| 401 | — | sem credencial, chave inválida/revogada/expirada |
| 403 | — (`"requires role member"`) | viewer ou chave só de leitura |
| 403 | `model_not_allowed_for_key` | modelo fora de `allowed_models` da chave virtual |
| 404 | — | `X-Matrix-Project` diferente do projeto da chave |
| 422 | `max_tokens_cap_exceeded`, `n_cap_exceeded` | acima dos tetos (8192 tokens, `n` até 4) |
| 422 | `model_unpriced_for_budget` | chave com `budget_usd` pedindo modelo remoto sem preço na tabela |
| 422 | `stream_not_supported`, `embeddings_not_supported`, `invalid_input` | ver acima |
| 429 | `budget_exceeded` (`budget: "usd"\|"tokens"`) | orçamento da chave virtual esgotado |
| 429 | `key_rate_limited` | RPM/TPM da chave virtual |
| 429 | texto `"RPM limit …"` / `"TPM limit …"` | limite do projeto |
| 503 | `provider_not_configured` (`missing_env_vars`) | nenhum provedor configurado (ex. `MATRIX_LOCAL_MODEL_ENDPOINTS` vazio) |
| 503 | texto `"All LLM providers unavailable: …"` | todos os provedores falharam (mensagem saneada) |

## Mudanças em rotas existentes

- `GET /providers`: cada item ganha `simulated`, `supports_stream`, `supports_embeddings`; há um provedor novo `ollama` (os `models` dele são os modelos locais permitidos).
- `GET /rules`: regra nova `rule-local-ollama` (`primary_provider: "ollama"`, `is_active` quando o provedor existe).
- `GET /logs`: `status` pode ser `CANCELLED` (`status_code: 499`); `route` pode ser `/api/v1/gateway/embeddings`.
- `GET /stats`: `active_providers`/`healthy_providers` contam o `ollama`.

## Configuração do operador (não vem de requisição)

`MATRIX_LOCAL_MODEL_ENDPOINTS`, `MATRIX_LOCAL_LLM_URL`, `MATRIX_LOCAL_{CHAT,EMBED,VISION}_MODEL` (ADR-016); `MATRIX_GATEWAY_LOCAL_MODELS` (modelos locais extras), `MATRIX_GATEWAY_LOCAL_TIMEOUT_SECONDS` (padrão 300), `MATRIX_GATEWAY_LOCAL_STREAM_IDLE_SECONDS` (padrão 120).

## Ajustes da revisão de segurança (C4)

- `n` precisa ser um inteiro JSON (`true`, `2.9`, `"2"`, `NaN` e `Infinity` dão 422).
- `model` (até 200 caracteres), `provider` (64) e `name` da chave (200) não aceitam caracteres de controle.
- `allowed_models` vale por par (provedor, modelo): nomes locais só autorizam o Ollama.
- Stream cortado no prazo do upstream (mais 5 s) é gravado como `CANCELLED`.
- Um stream já aberto sobrevive à revogação da chave até terminar; as requisições novas dão 401.
- Detalhes: `docs/atlas/2026-11-27-ciclo-local/reviews/C4-gateway.md`.
