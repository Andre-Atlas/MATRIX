# Contrato L4: sandboxes com Inspect AI real (para o web, A3)

Tarefa C6 (AND-50). Decisões: [ADR-010](../../../adr/010-runners-isolados.md), [ADR-016](../../../adr/016-tudo-local-ollama.md). Servidor: `server/src/matrix_server/sandboxes/` (`runner.py`, `inspect_engine.py`, `inspect_entry.py`) e `api/sandboxes.py`. Migração: fragmento `server/migrations/fragments/l4_sandboxes.py` (coluna `sandbox_runs.engine_info` e limpeza de `null` em `sandbox_policy`), montado na `0010` pelo C8.

## Backends (`runner_backend`)

| Valor | O que roda | `simulated` |
|---|---|---|
| `inspect` (novo) | Uma avaliação **Inspect AI real** num contêiner endurecido, com o modelo local do operador (`qwen2.5:0.5b` pelo Ollama) | `false` |
| `docker` | Passos roteirizados (`bash`/`python`) em contêineres endurecidos, um por passo | `false` |
| `fake` | Simulação determinística, só com `MATRIX_ENV=test`/`dev` | `true` |

Selo "motor real" no web: mostre para `runner_backend === "inspect"` **somente** quando `status === "completed"` **e** `engine_info.executed === true`. Um run `inspect` que nunca rodou (`sandbox_unavailable`, `failed` antes do contêiner) tem `total_tasks = 0`, `pass_rate = null`, nenhum transcript e `engine_info.executed = false`: nenhum número é inventado. `simulated` continua `false` nesses casos porque não há resultado nenhum; o que diz se o motor rodou é `engine_info.executed`.

## `POST /api/v1/sandboxes/runs` com `runner_backend: "inspect"`

Exemplo mínimo:

```json
{
  "name": "aritmética",
  "runner_backend": "inspect",
  "solver_config": {
    "tasks": [
      {"task_key": "add", "prompt": "What is 2+2? Reply with only the number.", "expected_output": "4"},
      {"task_key": "capital", "prompt": "Capital of France? One word.", "expected_output": "Paris"}
    ],
    "max_tokens": 32,
    "seed": 7
  },
  "scorer_config": {"name": "includes"},
  "sandbox_policy": {"timeout_seconds": 600}
}
```

As tarefas vêm, nesta ordem: do `dataset_commit_id`/`dataset_id` (cada item: `input.prompt` e `expected_output`), de `solver_config.tasks`, ou de uma tarefa única com `solver_config.prompt` + `scorer_config.expected_output`. Cada tarefa precisa de `prompt` não vazio e de `task_key` único (no máximo 200 tarefas por run); senão o run termina `failed` com o motivo.

### `solver_config` (backend `inspect`)

| Chave | Tipo | Padrão | Limite |
|---|---|---|---|
| `tasks` | lista | — | ver acima |
| `model` | string | modelo do operador | só aceita o próprio `MATRIX_LOCAL_CHAT_MODEL` (ex. `qwen2.5:0.5b`); outro valor dá 422 |
| `system_message` | string | sem | até 8000 caracteres |
| `max_tokens` | inteiro | 256 | 1 a 2048 |
| `temperature` | número | 0 | 0 a 2 |
| `seed` | inteiro | sem | 0 a 2³¹−1 |

`null` explícito em qualquer uma dá 422 (omita a chave para usar o padrão). `solver_config.tasks` precisa ser lista de objetos (até 1000), com `task_key`/`prompt` string e `initial_files` objeto de strings; senão 422. Se o modelo do operador for `*-cloud`, o run falha com 422 (o sandbox só roda modelo local).

### `scorer_config.name` (backend `inspect`)

| Valor | Scorer Inspect | Observação |
|---|---|---|
| `includes` (padrão) | `includes()` | alvo contido na resposta |
| `match` | `match()` | alvo no fim da resposta |
| `exact` | `exact()` | resposta igual ao alvo (normalizada) |
| `regex` | scorer próprio sobre o motor `regex` com tempo limite | exige `pattern` (até 512 caracteres, precisa compilar e não pode expandir além de 20 000 unidades: `(?:(?:a{500}){500}){500}` dá 422); estouro de tempo conta como incorreto |
| `llm_judge` | `model_graded_qa()` com o mesmo modelo local | `rubric` opcional (até 8000 caracteres); dobra o número de chamadas |

`unit_test`, `file_exists` e `artifact_hash` continuam só nos backends `docker`/`fake`; no `inspect` dão 422. `includes`/`match`/`exact` são só do `inspect`.

## `sandbox_policy` (todos os backends)

Validação estrita (Pydantic): tipos exatos (`"5"` ou `true` não valem como número), faixas fechadas, **nenhuma chave desconhecida**, e `null` explícito recusado com 422 (`"<chave> must not be null (omit the key to use the server default)"`). Chaves omitidas usam o padrão do servidor.

| Chave | Tipo | Padrão | Faixa |
|---|---|---|---|
| `network_mode` | `"none"` | `"none"` | qualquer outro valor: 422 (sem rede) |
| `image` | string | 1ª da allowlist (`docker`); `matrix-sandbox-inspect:0.3.293` (`inspect`) | precisa estar em `MATRIX_SANDBOX_IMAGES` |
| `pids_limit` | inteiro | 128 | 1 a 4096 |
| `memory` | string (`"512m"`, `"1g"`) | `512m` (`docker`), `1g` (`inspect`) | 16m a 8g |
| `memory_mb` | inteiro | — | 16 a 8192; alternativa a `memory` (não envie as duas). O modal atual do web manda `memory_mb`: continua valendo |
| `cpus` | número | 1 | > 0 e ≤ 4 |
| `timeout_seconds` | número | 600 no `inspect` (tempo total do contêiner) | 1 a 3600 |
| `task_timeout_seconds` | número | 30 (`docker`, por passo); 120 (`inspect`, por amostra) | 1 a 600 |
| `max_steps` | inteiro | 30 | 1 a 100 (no `inspect` vira o `message_limit` da amostra) |

Continuam recusadas (422): `mounts`, `volumes`, `is_admin`, `network_approved_by`. A mensagem de erro vem em `detail` como texto, prefixada por `invalid sandbox_policy:` quando é erro de tipo/faixa.

## Respostas

### Run (`GET /runs`, `GET /runs/{id}`, `POST /runs`, `POST /runs/{id}/cancel`)

Campo novo:

| Campo | Tipo | Significado |
|---|---|---|
| `engine_info` | `object \| null` | `null` em runs `docker`/`fake` e em runs antigos ou ainda na fila |

`engine_info` de um run `inspect`:

```json
{
  "engine": "inspect", "executed": true,
  "image": "matrix-sandbox-inspect:0.3.293", "image_id": "sha256:…",
  "model": "qwen2.5:0.5b", "inspect_version": "0.3.293", "inspect_status": "success",
  "metrics": {"includes/accuracy": 1.0, "includes/stderr": 0.0},
  "exit_code": 0, "timed_out": false, "cancelled": false, "flooded": false, "truncated": false,
  "protocol_errors": 0, "model_calls": 2, "model_calls_refused": 0,
  "duration_ms": 5321.4, "stderr_tail": "…"
}
```

- Antes do contêiner rodar (indisponível, configuração inválida) só existem `engine`, `executed: false`, `image` e às vezes `model`.
- `truncated: true`: algum quadro ou o total de transcripts (8 MiB) passou do teto; as amostras além dele não foram gravadas.
- `stderr_tail`: últimos 4000 caracteres do stderr do contêiner (diagnóstico; pode ser mostrado num bloco recolhido).
- `total_cost_usd` é sempre `0` no `inspect` (modelo local, sem API paga). `total_tokens` soma os tokens que o Inspect contou.
- `pass_rate` é `null` quando um run `inspect` não tem transcript nenhum (nos backends `docker`/`fake` segue `0`).

`status` do run (sem valores novos): `queued`, `running`, `completed`, `failed`, `cancelled`, `sandbox_unavailable`.

| Situação | `status` | `error` (exemplo) |
|---|---|---|
| Sem Docker | `sandbox_unavailable` | `Docker daemon is not available` |
| Imagem do Inspect ausente no host | `sandbox_unavailable` | `Inspect sandbox image '…' is not present on the Docker host; build it with \`make sandbox-image\`` |
| Modelo local não configurado | `failed` | `local model server not configured: …` |
| Estourou `timeout_seconds` | `failed` | `Inspect evaluation timed out after 600s; container removed` |
| Memória (exit 137) | `failed` | `Inspect container killed (exit 137: …)` |
| Inspect terminou com erro | `failed` | `Inspect evaluation error: …` |
| Cancelado | `cancelled` | — (transcripts já recebidos ficam) |

### Transcript (`GET /runs/{id}/transcripts`, `GET /runs/{id}/transcripts/{task_key}`)

Formato igual ao atual; no `inspect`:

- `status`: `passed` (score 1), `failed` (score < 1 ou limite estourado), `error` (erro do Inspect na amostra).
- `score`: 0 a 1 (`llm_judge` pode dar 0,5 para "parcial").
- `simulated: false`; `verified_artifacts: []`; `duration_ms` é o tempo da amostra no Inspect; `input_tokens`/`output_tokens` vêm do Inspect.
- `steps`: mensagens da conversa, não passos de ferramenta: `{"step": 1, "kind": "message", "role": "system" | "user" | "assistant", "content": "…"}` (até 50 mensagens, 4000 caracteres cada). Não há `tool_name`, `stdout`, `exit_code`: o web deve escolher a renderização por `kind === "message"`.
- `scorer_details`: `{"engine": "inspect", "scorer", "value", "raw" ("C"/"I"/"P"), "answer", "explanation", "input", "target", "completion", "limit"}`; textos com teto (`completion`/`input` 16000, demais 2000).

## O que o operador precisa (para a tela de ajuda/erro)

1. `make sandbox-image` (constrói `matrix-sandbox-inspect:0.3.293` de `deploy/sandbox-inspect/`; atrás de proxy com CA própria: `make sandbox-image SANDBOX_BUILD_CA=/caminho/ca.crt`).
2. `MATRIX_SANDBOX_IMAGES` incluindo `matrix-sandbox-inspect:0.3.293` (e `MATRIX_SANDBOX_INSPECT_IMAGE` se usar outra tag).
3. Ollama de pé (`make llm-up llm-pull`) e `MATRIX_LOCAL_LLM_URL` listada em `MATRIX_LOCAL_MODEL_ENDPOINTS` (ADR-016).
4. O worker precisa falar com o Docker (`docker` CLI + socket). Não precisa de nenhum diretório compartilhado com o host: o contêiner do Inspect não monta nada.

## Segurança (resumo para revisão)

- Contêiner: `--network none`, `--read-only`, `--user 65534:65534`, `--cap-drop ALL`, `no-new-privileges`, `--pids-limit`, `--memory` = `--memory-swap`, `--cpus`, `--tmpfs /tmp` de 256 MiB `noexec`, `--ipc none`, ulimits, `--pull never`, imagem só da allowlist, **nenhum** volume. `--log-driver none` (o daemon não guarda cópia do que o contêiner imprime). Variáveis passadas: só `HOME`, `XDG_*` e `PYTHONDONTWRITEBYTECODE`.
- Modelo: o contêiner não tem rede; cada chamada do Inspect vai por stdin/stdout até o servidor, que só repassa `POST /v1/chat/completions` (e `GET /v1/models`) para o modelo do operador, sem `stream`, com `n = 1`, `max_tokens` ≤ 2048, corpo ≤ 1 MiB e orçamento de chamadas por run, via `egress.local_model_client(purpose="model")` (ADR-016: só endpoints listados, só rotas de inferência, IP privado fixado, linha de auditoria `egress.request` com `local: true`). Rotas de administração do Ollama (`pull`, `create`, `delete`…) e modelos `*-cloud` são recusados.
- Limpeza: tempo total, cancelamento e perda do lease do worker matam o contêiner; `docker rm -f` roda sempre num `finally`. Se o próprio worker morrer, o contêiner sai sozinho: ao fechar o stdin (o cliente `docker run` fecha) ou por um relógio interno (`timeout_seconds` + 30 s).
- Protocolo: leitura e escrita dos quadros em threads próprias com fila limitada, chamadas ao modelo numa thread de relay (um modelo lento ou um contêiner que parou de ler não adia o timeout nem o cancelamento); o relay só repassa campos conhecidos do corpo; mais quadros `req` do que o orçamento explica (`engine_info.flooded`) derruba o run; `id` de `req` só escalar curto; texto vindo do contêiner perde NUL e surrogates antes de gravar.
- ReDoS: regex de scorer (todos os backends) roda no motor `regex` com tempo limite de 1 s, padrão de até 512 caracteres e validação na criação (422 se não compila).
