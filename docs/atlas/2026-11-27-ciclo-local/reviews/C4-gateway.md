# C4: revisão de segurança adversarial do gateway (L2, AND-48)

Escopo: `gateway/{virtual_keys,router,ollama,local_catalog,local_stream,streaming,tokens,http_pool,rate_limiter}.py`,
`api/gateway.py`, contrato `l2-gateway.md`, ADR-011 e ADR-016 (exceção de egress local, revisada em
[C3](C3-egress-local.md)). Cada achado corrigido tem teste que falhava antes do conserto, em
`server/tests/test_gateway_c4_review.py` (25 testes vermelhos contra os fontes do commit `16aa792`, todos verdes agora, em
SQLite e em PostgreSQL).

**Resultado: nenhum CRITICAL aberto e nenhum HIGH aberto.** Um HIGH foi encontrado e corrigido (orçamento da chave
virtual contornável por requisições simultâneas). Ficam em aberto só itens LOW, listados no fim.

## CRITICAL
Nenhum.

## HIGH
1. **O orçamento da chave virtual era contornável por concorrência** (corrigido). O gateway conferia
   `spent < budget` com o valor lido na autenticação e só somava o gasto depois da chamada. N requisições
   simultâneas liam o mesmo `spent` e passavam todas (o ADR dizia "um pouco do teto"; na prática era N vezes o custo
   de uma chamada, limitado só pelo TPM do projeto). Uma chave com `budget_tokens=1000` aceitava 20 chamadas
   paralelas de 270 tokens reservados cada, em chat e em stream.
   Conserto: `virtual_keys.reserve_budget` faz um único `UPDATE ... WHERE spent < budget` (atômico em PostgreSQL e
   SQLite) que reserva a estimativa da chamada antes de ela rodar; `record_usage` troca a reserva pelo gasto real (delta,
   com piso em zero) ou a devolve quando a chamada falha, é cancelada ou vem do cache. Quando as reservas alcançam o
   orçamento, a próxima chamada recebe 429 `budget_exceeded`. O excesso máximo passa a ser o da única chamada que
   cruza a linha. Se a chave de limite RPM/TPM passa mas o projeto recusa (ou o orçamento recusa), os tokens reservados
   nas janelas são devolvidos (antes ficavam presos na janela da chave por um minuto).
   Testes: `test_concurrent_requests_cannot_overshoot_the_token_budget`, `..._streams_...`,
   `test_failed_and_cached_requests_give_the_reservation_back`.

## MEDIUM
2. **`budget_usd` não valia para modelo sem preço** (corrigido). `compute_cost` devolve 0 para nome que a tabela de preços
   não conhece, então uma chave com `budget_usd` rodava tráfego ilimitado num modelo remoto "novo". Pior: um fallback
   para o Anthropic roda Sonnet para qualquer nome que não seja Claude, mas era cobrado pelo preço do nome pedido (um
   `gpt-4o-mini` virava Sonnet cobrado como mini).
   Conserto: chave com `budget_usd` recusa modelo remoto sem preço (422 `model_unpriced_for_budget`; local e mock são
   grátis por definição) e todo custo passa por `billing_model`, que usa o modelo realmente cobrado (Sonnet no
   fallback). Uma chave com `budget_usd` também reserva o custo máximo estimado (`prompt + max_tokens`) na admissão.
   Teste: `test_usd_budget_does_not_trust_an_unpriced_remote_model`.
3. **`allowed_models` da chave não era checado por candidato** (corrigido). A lista era comparada com o nome pedido
   OU com qualquer candidato, e o nome pedido valia para qualquer provedor. Uma chave limitada a modelos locais
   (`["qwen2.5:0.5b"]`) mandava o prompt para a API paga com `provider: "openai"` e esse mesmo nome. E uma chave limitada
   a `gpt-4o-mini` caía no Sonnet pela cascata.
   Conserto: cada par `(provedor, modelo)` é conferido sozinho (nome realmente cobrado e `provedor/modelo`); o alias
   pedido (`local`, `ollama/x`) e nomes locais só autorizam o provedor local; a cascata nunca sai do conjunto permitido.
   Teste: `test_a_local_model_name_in_allowed_models_does_not_authorize_a_remote_provider`.
4. **Cliente que para de ler segurava o upstream** (corrigido). O prazo do upstream só é conferido quando chega um chunk,
   mas com o socket do cliente cheio o `send` bloqueia e ninguém lê o upstream: a geração do Ollama (e o slot do modelo)
   ficava presa enquanto o TCP do cliente continuasse aberto. Com o RPM padrão, 60 conexões assim por minuto param o
   modelo local para todos.
   Conserto: `GatewaySSEResponse` corta o stream no prazo do upstream mais 5 s (ou 1800 s se o provedor não tem prazo),
   fecha o upstream e grava `CANCELLED`. `UpstreamStream.deadline` é exposto por `HttpxSSEStream` e `LocalStream`.
   Teste: `test_a_client_that_stops_reading_cannot_hold_the_upstream_past_its_deadline`.
5. **`model`, `provider` e `name` sem teto nem filtro de controle viravam 500 depois da chamada** (corrigido).
   `gateway_requests.model` é `varchar(200)` e o PostgreSQL recusa NUL: um `model` longo ou com `\u0000` passava pelo
   provedor (e pela cobrança) e só então falhava ao gravar o log, em chat, stream, embeddings e na criação de chave.
   Conserto: `max_length` e padrão sem caracteres de controle (`\x00-\x1f`, `\x7f-\x9f`) em `model`, `provider`, `name` e
   `allowed_models`. Teste: `test_oversized_or_nul_model_and_provider_are_422_not_a_500_after_the_call` e os casos de
   `test_key_creation_rejects_hostile_values`.

## LOW
6. **`n` hostil** (corrigido): `{"n": Infinity}` (o `json` do Python aceita) estourava `int()` com `OverflowError` (500);
   `true`, `2.9` e `"2"` chegavam ao provedor sem mudança. Agora `n` tem de ser inteiro JSON (422 senão).
7. **`NaN`/`Infinity` em campo numérico viravam 500** (corrigido no gateway): o 422 que devolve o valor recebido não
   serializa `nan`. `temperature`, `max_tokens`, `dimensions`, `budget_usd`, `rpm_limit`, `tpm_limit` e `budget_tokens`
   agora transformam valor não finito em texto antes da validação. A causa raiz é do app inteiro (outros roteadores têm
   o mesmo defeito em campos float); ver "Em aberto".
8. **SSE: U+2028, U+2029 e U+0085 saíam crus** (corrigido). `json.dumps(ensure_ascii=False)` não os escapa, e quem lê SSE
   com `str.splitlines()` os trata como fim de linha: saída do modelo (injeção de prompt) forjaria eventos
   (`data: [DONE]`, `error`) para esse cliente. Agora são escritos como `\uXXXX`, que é JSON válido.
9. **Timeout ocioso do stream local era um `httpx.ReadTimeout` sem mensagem** (corrigido): o evento de erro ia com
   `message: ""`. `LocalStream.lines()` agora converte para `EgressError` (`timeout` / `connection_error`) com texto.

## Tentativas sem falha (cobertas por teste de regressão)
- **Chave `mxv_`:** só o SHA-256 vai ao banco e comparação é `hmac.compare_digest`; prefixo desconhecido custa o mesmo
  hash; revogada e expirada dão o mesmo 401 (e só depois da comparação); segredo não aparece em listagem, auditoria,
  log do `caplog` nem em `gateway_requests`. Revogação vale na próxima requisição (chat e embeddings).
- **Escopo:** em toda rota GET do app que exige credencial (`/openapi.json`), a chave virtual dá 401/403 em
  `Authorization` e em `X-Matrix-Api-Key`; `POST/DELETE /keys` com chave virtual dá 401. `X-Matrix-Project` de outro
  projeto dá 404 só depois de a chave ser válida. Outro projeto não revoga nem lista a chave (404 / lista vazia).
- **RBAC:** `/keys` é admin e só sessão (chave de API, member e viewer: 403).
- **Valores:** RPM/TPM/orçamento negativos, zero, enormes, `NaN`, `Infinity`, `1e400`, campo desconhecido, `revoked_at` e
  `spent_tokens` no corpo, nome vazio ou longo, expiração no passado: 422. TPM de payload sem espaços: 429.
- **Modelo:** `ollama/../api/pull`, `%2e%2e`, `//`, CR/LF, NUL, RLO (`\u202e`), zero-width, espaços, `-CLOUD` em
  qualquer caixa, `:cloud`, `hf.co/.../x-cloud`, URL no nome, 5000 caracteres e nome fora da lista: 400 em chat, stream e
  embeddings, e nenhuma requisição chega ao servidor local. O nome só vai no corpo JSON, nunca no caminho.
- **Cabeçalhos:** `x-matrix-warnings` só com ASCII imprimível, até 1000 caracteres, com chave de parâmetro contendo CRLF,
  NUL e U+2028; nenhum `Set-Cookie` injetado, em JSON e em SSE.
- **Vazamento:** erro do upstream no meio do stream com `Bearer sk-...`, URL interna e `x-api-key:` sai redigido para o
  cliente e para `error_sanitized`. Prompt e segredo da chave não aparecem em auditoria, log nem `gateway_requests`.
- **Stream:** upstream infinito (linha sem `\n` ou eventos sem fim) é cortado por teto de linha e de bytes; o cache
  (`copy.deepcopy`) não vaza entre projetos; nenhuma conexão de banco fica aberta durante o stream (teste existente);
  desconexão fecha o upstream e grava `CANCELLED` (testes existentes).
- **ADR-016, duplicação em `local_stream.py`:** a validação é a mesma função (`check_local_url` sobre a lista congelada do
  cliente, sem `settings=`): `/api/pull`, `%70ull`, `/v1/../api/pull`, `//api/pull`, outra porta, `169.254.169.254`,
  `::ffff:7f00:1`, userinfo, `https` e `localhost` fora da lista são recusados antes de qualquer byte (e auditados). A
  conexão fica presa ao IP validado (host diferente, outro IP e socket Unix levantam `ConnectError`), 3xx é recusado (mais
  estrito que o cliente com buffer), sem proxy (`trust_env=False`), `accept-encoding: identity` e leitura com
  `aiter_raw` (sem descompressão, logo sem bomba), teto de bytes, de linha, prazo total e prazo ocioso. Só diverge do cliente
  com buffer em ser mais restrito (sem redirecionamento). Não achei lacuna.

## Em aberto (todos LOW, sem exploração relevante)
- **Stream em andamento sobrevive à revogação** até o fim dele (no máximo `MATRIX_GATEWAY_LOCAL_TIMEOUT_SECONDS`, 300 s, ou
  600 s no OpenAI). Requisições novas já dão 401. Aceito: cortar exige consultar o banco a cada chunk.
- **Texto do upstream chega ao cliente e ao `/logs`** (até 200 caracteres do corpo de erro e a mensagem de erro de
  stream). URLs, `Bearer`, `sk-` e `x-api-key` são redigidos, caminhos de arquivo do servidor de modelo não. O texto ajuda
  o operador, e quem lê `/logs` é viewer+ do mesmo projeto.
- **O cache exato ignora `max_tokens`, `n`, `stop`, `tools`, `response_format` e `seed`** (a chave é projeto, modelo,
  mensagens e temperatura): dentro do mesmo projeto, uma resposta gerada com outras opções pode ser devolvida. É
  consistência, não vazamento entre projetos.
- **`n > 1` não entra na estimativa de TPM** (`n=4` usa até 4 vezes os tokens reservados; o excesso é reconciliado depois
  da chamada e conta na janela seguinte, e a reserva de orçamento da chave também só cobre uma geração).
- **`NaN`/`Infinity` fora do gateway:** o 422 com valor não finito vira 500 em qualquer rota com campo float. Conserto
  geral é um `exception_handler` de `RequestValidationError` em `app.py` (fora do meu escopo).
- **Requisição sem stream cancelada no meio** (queda do processo) deixa a reserva de orçamento da chave cobrada. O Starlette
  não cancela o handler na desconexão do cliente, então só ocorre no desligamento.
- **Documentação a atualizar por quem tem a posse** (fora dos caminhos que posso editar): ADR-011 ("chamadas simultâneas
  podem passar um pouco do teto" deixou de ser verdade; passa a valer a reserva atômica) e `l2-gateway.md` (novo erro 422
  `model_unpriced_for_budget`; `n` inteiro; `allowed_models` vale por provedor e a cascata fica dentro dele; stream cortado no
  prazo vira `CANCELLED`; `model`/`provider`/`name` sem caracteres de controle e até 200/64/200 caracteres).

## Verificação
`uv run pytest tests/test_gateway*.py tests/test_ai_gateway.py -q` (169 passed, com `MATRIX_TEST_DATABASE_URL` apontando
para `matrix_test_c`) e `uv run ruff check src tests` limpos. `tests/test_rbac.py`, `tests/test_mlops_compat.py`,
`tests/test_l2_gateway_migration_fragment.py` e `tests/test_egress_local_models.py` seguem verdes. Sem mudança de esquema:
o fragmento `l2_gateway.py` continua valendo.
