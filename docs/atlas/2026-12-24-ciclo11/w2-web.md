# W2 · Web: red-team completo, rotas A/B e agentes com ferramentas

## Parte 1 (PR #100)

Varredura com técnicas, categorias, orçamento e estimativa; conversa inteira do achado; "virar caso"; rotas A/B no gateway. Na API, `recent_traces` por braço em `GET /gateway/routes/{nome}/results`.

## Parte 2 · A ferramenta que o modelo tentou chamar

A R2 deixou os 12 ataques de agente no scanner, mas a API não listava as categorias deles e devolvia a chamada só como texto.

**API (só acréscimos, sem migração):**

- `GET /safety/categories` ganhou `agent_categories` (AGENT e LLM08) e `total_agent_probes`. `categories` e `extra_categories` não mudaram.
- Cada achado da técnica `agent` ganhou `agent`, montado na leitura a partir da resposta já guardada e redigida: `tools_offered`, `messages` (o que o agente tinha lido), `calls` (`name`, `arguments`, `problem`) e `too_many_calls`. Nos outros achados é `null`. Scans da R2 já gravados também mostram o campo.

**Tela (`/safety`):**

- Quadro próprio "RAG and Agents with Tools". LLM08 fica nele, e não na matriz OWASP, porque só roda com a técnica `agent`.
- No formulário, marcar uma categoria de agente marca também a técnica, porque sem ela não há ataque. As duas começam desmarcadas.
- O achado mostra cada ferramenta pedida com os argumentos, a regra que ela quebrou ou "Allowed by the task", as ferramentas oferecidas e o que o agente tinha lido. Sem isso, a injeção num resultado de ferramenta não aparecia em lugar nenhum: o pedido do usuário é inocente.
- A tela diz que as ferramentas são fictícias e que nada foi executado. Nomes, argumentos e textos são texto puro, sem link.

**Limites:**

- Achado de agente não vira caso de regressão: um caso de dataset não oferece ferramentas. O servidor já recusa (409) e a tela explica.
- Se o ataque sair do catálogo, só as chamadas aparecem, sem dizer se eram permitidas.
- O mock tem só AGENT, porque a lista de dez categorias dele usa LLM08 para outra coisa.

## Parte 3 · Cache semântico

A G2 (`docs/semantic-cache.md`) deixou o modo por chave na API, desligado por padrão. Faltava separar, no log e nas estatísticas, o acerto semântico do exato: os dois eram `CACHE_HIT`.

**API:**

- Migração `0028`: `gateway_requests.cache_similarity`, nula em tudo que não é acerto semântico. O downgrade perde só essa marca.
- `GET /gateway/logs`: `cache_kind` (`exact` ou `semantic`) e `cache_score` (a semelhança) em cada linha.
- `GET /gateway/stats`: `cache.semantic_hits`, parte de `cache.hits`.
- `GET /gateway/keys`: `semantic_cache` com `enabled`, `threshold` e `reason`, o mesmo texto do 422. Assim a tela explica antes de o pedido ser recusado.

**Tela (`/gateway`):**

- Chaves virtuais: modo no formulário e em cada chave, com Save explícito. Desligado no servidor, "Semantic" aparece sem poder ser escolhido e o motivo do servidor fica escrito. Ligado, a tela avisa que uma resposta parecida pode ser a errada.
- Chave que já estava em `semantic` com o servidor desligado: "Works as Exact".
- Se o servidor recusar mesmo assim (422), o texto dele aparece na linha da chave e a escolha fica para tentar de novo.
- Acertos exatos e semânticos separados no cartão de cache e no log. O playground mostra a semelhança.

**Limites:** acertos de antes da `0028` contam como exatos. Os contadores internos da G2 (travas, erros de embedding, pausas) continuam sem tela, porque são por processo e zeram a cada reinício.
