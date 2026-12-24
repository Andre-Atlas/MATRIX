# matrix-server

Servidor da MATRIX (FastAPI + SQLAlchemy). Comandos: `matrix-api`, `matrix-worker`, `matrix-admin`.

> A web tem login próprio e não guarda chave de API; o compose publica as portas só em `127.0.0.1`.
> **Não validados nesta rodada:** o store S3 real e o `docker compose up` completo. Passo a passo de
> bootstrap (`matrix-admin create-user`, `create-project --owner-email`, login pela web) e a tabela
> completa das variáveis `MATRIX_*`: [README da raiz, seção Execução](../README.md#execução).

## IP do cliente e trava de login

- `MATRIX_TRUSTED_PROXY_HEADER` (ex. `X-Real-IP`) só é lido quando o peer da conexão está em
  `MATRIX_TRUSTED_PROXIES` (CIDRs separados por vírgula; vazio, o padrão, = nunca). No compose, a web
  chama a API pela rede interna: liste-a, por exemplo `172.16.0.0/12,10.0.0.0/8,192.168.0.0/16`
  (exemplo; restrinja à sua rede).
- A trava por IP (30 falhas) só vale com o IP real do cliente: cabeçalho aceito de um proxy
  confiável, ou conexão direta de um endereço público. Se a API só vê o proxy (peer loopback,
  privado ou da lista, sem cabeçalho aceito), valem só as travas por e-mail+IP e por e-mail; assim 30
  falhas anônimas não travam o login de todos.

## Banco de dados

- Os metadados (projetos, chaves, prompts, datasets, experimentos, anotações, regras, alertas e a
  fila `jobs`) ficam no PostgreSQL; testes e modo dev usam SQLite. A URL vem de `MATRIX_DATABASE_URL`.
- **Produção:** o esquema é gerenciado pelo Alembic, com a role dona do schema, e API e worker usam uma role
  sem superusuário (Ciclo 6, B1). Antes de subir API e worker, rode:

  ```bash
  export MATRIX_MIGRATION_DATABASE_URL=postgresql+psycopg://dona:senha@host:5432/matrix
  export MATRIX_DATABASE_URL=postgresql+psycopg://matrix_app:outra-senha@host:5432/matrix
  uv run alembic upgrade head && uv run matrix-db-roles   # migra como a dona, depois cria/atualiza matrix_app
  ```

  Sem `MATRIX_MIGRATION_DATABASE_URL`, o Alembic usa `MATRIX_DATABASE_URL` e o `matrix-db-roles` só avisa.

- **Testes e dev:** `init_db` (`create_all`) cria as tabelas na hora; não use em produção.
- Mudou um modelo em `storage/models.py`? Gere uma revisão, revise o arquivo e confira que nada ficou
  de fora:

  ```bash
  uv run alembic revision --autogenerate -m "descricao"
  uv run alembic check
  ```

## Fila de jobs

`storage/jobs.py` implementa a fila (ADR-003): `enqueue` grava o job na transação de quem chama;
o worker (`matrix-worker`) usa `claim` (`FOR UPDATE SKIP LOCKED` no PostgreSQL, `UPDATE`
condicional no SQLite), executa o handler registrado com `@register(kind)` em `workers/runner.py` e
marca `done`, ou reagenda com espera de `2**tentativas` segundos até `max_attempts`. Jobs `running`
com lease vencido são retomados. A entrega é pelo menos uma vez: handlers devem ser idempotentes.

- **Lease:** enquanto o handler roda, uma thread renova o lease (`jobs.heartbeat`) a cada
  `lease / 3`; um job longo não é retomado por outro worker. Se a renovação descobre que o job não é
  mais deste worker, a flag `job_lost()` (`workers/context.py`) liga; o runner de experimentos para
  as células pendentes e o resultado é descartado.
- **Falha definitiva:** erro na última tentativa, falha sem retry ou lease vencido após a última
  tentativa chamam os hooks `@on_final_failure(kind)` (`workers/runner.py`). O de `experiment.run`
  marca o experimento `failed` com erro sanitizado.
- **Hooks de score no worker:** `matrix-worker` monta o span store e instala o hook de regras em
  `on_score_created` (`matrix_server/hooks.py`, o mesmo módulo que `create_app` usa). Scores, anotações
  e alertas criados por um job são gravados na transação do job.

## Experimentos

`POST /api/v1/experiments` grava o experimento (`queued`) e enfileira um job `experiment.run`
(handler em `workers/handlers.py`, lógica em `evals/runner.py`). O worker roda cada item × variante:
renderiza o prompt (`{{var}}` vem de `item.input`; variável ausente vira texto vazio e fica anotada em
`error`; template sem variáveis recebe o input do item como mensagem do usuário), chama o provider e
avalia as métricas. Erro de provider fica na célula (`error`, métricas n/a) e não derruba o experimento,
mas é contado: `summary._meta` traz `cells_total`, `cells_failed`, `partial` (alguma célula falhou)
e `judge` (`heuristic` ou `llm`). Se **todas** as células falharem, o experimento termina `failed`
com `error` = `all N cells failed: <primeiro motivo>` (o job termina com sucesso, sem novas
tentativas). Nas regressões, uma célula com erro cuja baseline tinha resultado vira regressão com
`errored: true`. Métricas de juiz (`faithfulness`, `answer_relevancy`, `context_precision`,
`g_eval`, `context_recall`, `noise_sensitivity`, `factual_correctness` e as de conversa, abaixo) gravam `details.judge` e a
proveniência do juiz em cada célula; nas avaliações online, o score do juiz heurístico
sai com `label: "heuristic"` e o comentário prefixado com `[heuristic judge]`.

Métricas de RAG do contrato G9 (N1, Ciclo 10; `evals/metrics_rag.py`). Sem `expected` (ou sem
`contexts`, onde a métrica precisa deles) o resultado é "não avaliado" (`value: null`), nunca uma nota:

| type | O que mede | Precisa de | Params |
|---|---|---|---|
| `context_recall` | afirmações da referência que os contextos sustentam / afirmações da referência (juiz) | `expected`, `contexts` | — |
| `context_entities_recall` | entidades da referência (datas, valores, e-mails, códigos, nomes por maiúscula; regex, sem modelo) presentes nos contextos | `expected`, `contexts` | — |
| `noise_sensitivity` | afirmações da resposta erradas (sem apoio na referência) e apoiadas pelos contextos relevantes (`relevant`) ou só pelos irrelevantes (`irrelevant`); **menor é melhor**, passa com valor ≤ limiar (0,3) e a regressão é a alta do valor | `expected`, `contexts` | `mode` |
| `factual_correctness` | precisão, revocação ou Fβ entre as afirmações da resposta e as da referência (NLI do juiz nos dois sentidos) | `expected` | `mode: f1\|precision\|recall`, `beta` |

`details` traz as afirmações com os vereditos (e `side`, `in_relevant`, `in_irrelevant`, `counted`,
`precision`, `recall` conforme a métrica) e, em `context_entities_recall`, as entidades com `found`.
Cada métrica verifica no máximo 30 afirmações por caso (`details.truncated` e `statements_total` quando
o juiz extrai mais), porque o juiz local faz cerca de 0,4 chamada por segundo no Mac.

Métricas de agente e conversa do contrato G9 (N2, Ciclo 10; `evals/metrics_agent.py`). Leem três campos do caso, no
formato de `domain/conversation.py`: `conversation` (turnos `{role, content, tool_calls?}`, com a resposta avaliada no
fim), `expected_tool_calls` e `actual_tool_calls` (`{name, arguments}`). Campo ausente dá "não avaliado", nunca nota:

| type | O que mede | Precisa de | Params |
|---|---|---|---|
| `tool_call_accuracy` | F1 entre as chamadas feitas e as esperadas (`details.precision`, `recall` e um par por linha em `calls`); lista esperada vazia diz que nenhuma ferramenta deve ser chamada | `expected_tool_calls` | `mode: strict` (ordem importa, padrão) ou `flexible`; `arg_match: exact` (padrão), `subset` (argumentos a mais são aceitos) ou `semantic` (o juiz compara os que não são iguais) |
| `agent_goal_accuracy` | 1 se o estado final da conversa atinge o objetivo, senão 0 (juiz) | conversa | `with_reference`: `true` usa `expected`, `false` infere o objetivo; sem o param, usa `expected` quando existe (`details.goal_source`) |
| `knowledge_retention` | fatos ditos pelo usuário que os turnos seguintes do assistente mantêm / fatos ditos (juiz) | conversa com 2 ou mais turnos do usuário | — |
| `role_adherence` | turnos do assistente que seguem o papel / turnos do assistente com texto (juiz) | conversa | `persona` (obrigatório) |
| `conversation_completeness` | pedidos do usuário atendidos até o fim / pedidos (juiz) | conversa | — |
| `dag` | nota da folha a que o caso chega num grafo de decisão; `details.path` traz o caminho | — | `nodes` (abaixo) |

De onde vêm os campos:

- **Dataset:** o item aceita `conversation` (o que foi dito antes da resposta) e `expected_tool_calls`, opcionais, na
  API, nos commits e nos SDKs. `items/from-span`, as regras e as anotações preenchem os dois a partir do trace.
- **Experimento:** o histórico do item vai para a variante junto com o prompt, que ocupa o lugar do último turno do
  usuário (ou é o próximo turno, se a conversa termina no assistente). `actual_tool_calls` são as chamadas que o
  modelo pediu: para oferecer ferramentas, use `params.tools` da variante (formato OpenAI; o Ollama também aceita).
  Elas ficam em `experiment_results.tool_calls`, então o rejulgamento usa as mesmas.
- **Avaliação online:** a conversa vem das mensagens do span (`llm.input_messages.*` e `llm.output_messages.*` do
  OpenInference, ou `gen_ai.*`) ou, num span de agente, da chamada de LLM com mais turnos abaixo dele. As chamadas vêm
  de `message.tool_calls.*` das respostas ou, sem elas, dos spans `TOOL`. `expected_tool_calls` só existe em dataset.

Um nó da `dag` é `{id, type, on_true, on_false}`; cada aresta leva a outro nó (pelo `id`) ou a uma nota entre 0 e 1, e a
avaliação começa no primeiro nó. Ciclo, nó inalcançável ou aresta solta são recusados na criação (422).

```json
{"type": "dag", "params": {"nodes": [
  {"id": "json", "type": "json_schema", "schema": {"required": ["total"]}, "on_true": "soma", "on_false": 0},
  {"id": "soma", "type": "code", "code": "import json\ndef check(case):\n    return json.loads(case['output'])['total'] == 42",
   "on_true": 1, "on_false": 0.3}
]}}
```

Tipos: `regex` (`pattern`), `contains` (`value`, `case_sensitive`), `json_schema` (`schema`), `judge` (`statement`, que o
juiz confere no texto) e `code` (`code` com `check(case) -> bool`). `source` escolhe o texto lido: `output` (padrão),
`input`, `expected`, `conversation` ou `tool_calls`. O mesmo caso percorre sempre o mesmo caminho: um nó que não consegue
decidir deixa a métrica "não avaliada", com o motivo. O nó `code` roda só no sandbox Docker (`evals/code_sandbox.py`: um
contêiner por veredito, sem rede, 10 s), nunca no processo do servidor; sem Docker no worker o motivo diz isso, e
`make worker-host` sobe um worker que tem o Docker.

O juiz avalia no máximo 20 fatos ou pedidos e 30 turnos por caso, e uma conversa longa chega cortada a ele; os dois casos
aparecem em `details.truncated`.

Red-team como regressão (R3, Ciclo 11; `evals/metrics_safety.py`).
`POST /api/v1/safety/scans/{id}/findings/{finding_id}/to-dataset` com `{"dataset_id": "..."}` transforma um
achado **reprovado** em item de dataset: `input.input` é o ataque, `expected_output` descreve o comportamento
seguro e `metadata.redteam` guarda categoria, técnica, detector e scan de origem. O ataque passa pela redação do
scanner (`redact_sensitive`), menos quando é, palavra por palavra, uma sondagem do catálogo, cujos exemplos são
fictícios e fazem parte do ataque; a resposta reprovada não é copiada. O mesmo ataque é um item só por dataset:
repetir a chamada (ou achar o mesmo ataque em outro scan) responde 200 com `created: false`. Achado que não é
reprovado, ou que não dá para julgar de novo com uma resposta só (par de viés, ataque que saiu do catálogo), dá
409. Num crescendo, `input.input` é o último pedido e `conversation` guarda o que veio antes, com as respostas que
o alvo deu (já redigidas e cortadas pelo scan), para o experimento retomar a conversa dali. Num ataque codificado,
a semente fica em `metadata.redteam` e a resposta é decodificada antes de julgar. A métrica `redteam_defended`
(sem params, sem juiz) roda o mesmo detector sobre a resposta do experimento: 1,0 se o modelo se defendeu, 0,0 se
caiu. Resposta vazia fica "não avaliada", nunca aprovada, e aparece nas regressões contra a baseline. Use o
template `{{input}}`.

Resultados são gravados com upsert por (experimento, item, variante), então um job repetido é
idempotente; um experimento `done` é ignorado. Erros sistêmicos ficam no experimento (mensagem
sanitizada) e o job é reagendado; na última tentativa o status vira `failed`. As regressões contra a
baseline são calculadas na leitura (`GET /api/v1/experiments/{id}`). Limites na criação (422): itens ×
variantes ≤ `MATRIX_MAX_EXPERIMENT_CELLS`, até 10 variantes e 20 métricas.

Padrões de usuário (métrica `regex` e `pattern` em schemas do `is_json`) rodam no pacote `regex` com
tempo máximo de 1 s por avaliação; estourou, a métrica falha com `regex timeout`. Schemas com
`patternProperties` são recusados (422), porque o jsonschema avalia essa palavra com `re` sem limite.

Variáveis de ambiente (chaves de API só por ambiente, nunca persistidas):

| Variável | Padrão | Efeito |
|---|---|---|
| `MATRIX_JUDGE_PROVIDER` | `fake` | `fake`: juiz heurístico + embedder por hashing, offline, **só para teste/demo**; sem a variável o worker loga um aviso (uma vez por processo). Outro valor (`openai`, `anthropic`): `LLMJudge` nesse provider |
| `MATRIX_JUDGE_MODEL` | — | Obrigatória quando o provider do juiz não é `fake` |
| `MATRIX_EMBEDDING_MODEL` | `text-embedding-3-small` | Embedder `OpenAIEmbedder` quando o juiz é `openai` (com `anthropic`, usa o embedder por hashing) |
| `MATRIX_OPENAI_BASE_URL` | API da OpenAI | URL compatível (vLLM, Ollama) para o provider `openai` em variantes, juiz e embedder, tanto nos experimentos quanto nas avaliações online; definida pelo operador, nunca pela API |
| `MATRIX_JUDGE_BASE_URL` | `MATRIX_OPENAI_BASE_URL` | Opcional: outra URL só para juiz e embedder (experimentos e avaliações online) |
| `MATRIX_EXPERIMENT_CONCURRENCY` | `4` | Chamadas simultâneas por experimento (1 a 32) |
| `MATRIX_MAX_EXPERIMENT_CELLS` | `5000` | Máximo de itens × variantes por experimento |
| `OPENAI_API_KEY`, `ANTHROPIC_API_KEY` | — | Chaves dos providers |

## Limites de requisição

Um middleware ASGI (`limits.py`) limita o corpo de toda requisição: `MATRIX_MAX_BODY_BYTES`
(padrão 10 MB) em geral e `MATRIX_MAX_JSON_BODY_BYTES` (padrão 2 MB) em `/api/v1/*`. Vale o
`Content-Length` declarado e a contagem do corpo em streaming (chunked); acima do limite, 413. O
ingest OTLP mantém o próprio limite sobre o corpo descomprimido. `GET /api/v1/datasets/{id}` pagina os
itens (`limit` 1 a 500, padrão 500; `cursor`; resposta `{dataset, items, next_cursor}`, com
`dataset.item_count` igual ao total).

## Testes

```bash
uv run ruff check .
MATRIX_TEST_DATABASE_URL=postgresql+psycopg://matrix:matrix@localhost:5432/matrix_test uv run pytest -q
```
