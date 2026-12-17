# Contrato L3: benchmarks reais (para o web, A3)

Tarefa C5 (AND-49). Decisão técnica: [ADR-017](../../../adr/017-benchmarks-reais-locais.md). Servidor: `server/src/matrix_server/benchmarks/` e `api/benchmarks.py`. Nenhuma migração: tudo novo cabe nos JSON já existentes (`summary_metrics`), por isso não há fragmento `l3_benchmarks.py`.

## Como ler o selo "motor real" / "simulado"

- `run.simulated === false`: **todas** as tarefas do run foram medidas pelo motor real, com um modelo local.
- `run.simulated === true`: pelo menos uma tarefa é simulada. `run.simulated_reason` diz por quê (texto curto, em inglês, seguro para mostrar). Cada tarefa tem o próprio `simulated` e `details.simulated_reason`; um run misto (ex. `gsm8k` real + `ifeval` simulada) é `simulated: true`.
- Um run `queued`/`running` com backend `lm_eval`/`vlmeval` aparece como `simulated: true` até existirem números reais (o valor correto só se sabe no fim). Não mostre "motor real" antes de `status === "completed"`.
- Um run `failed` não tem `task_results`: nenhum número é inventado quando o motor real começa e falha.

## Mudanças em endpoints existentes

### `GET /api/v1/benchmarks/runs/{id}` e `POST /api/v1/benchmarks/runs` (resposta), `GET /runs` (lista)

Campos novos no run:

| Campo | Tipo | Significado |
|---|---|---|
| `simulated_reason` | `string \| null` | Por que `simulated` é `true`. `null` quando o motor real mediu tudo. |
| `progress` | `object \| null` | `null` antes de o run começar. Ver abaixo. |

`progress` (atualizado a cada ~1 s enquanto roda; no fim fica com `tasks_done === tasks_total`):

```json
{
  "tasks_total": 2, "tasks_done": 1, "current_task": "pope",
  "task_samples_total": 4, "task_samples_done": 2,
  "updated_at": "2026-12-16T17:15:00Z"
}
```

`task_samples_*` são do `current_task` (amostras para texto, imagens para visão). Faça polling de `GET /runs/{id}` (ex. a cada 2 s) enquanto `status` for `queued` ou `running`.

`summary_metrics` ganha: `engine` (`"lm_eval"`, `"vlmeval"`, `"local_sim"`, `"http"`), `real_tasks` (lista de nomes), `simulated_tasks` (lista de nomes). As chaves `task_details`, `progress` e `simulated_reason` ficam fora do `summary_metrics` da resposta: use os campos próprios.

Campo novo em cada item de `task_results`:

| Campo | Tipo | Significado |
|---|---|---|
| `details` | `object \| null` | Detalhes do motor para a tarefa (`null` em runs antigos). |

`details` de uma tarefa **real de texto** (lm-eval): `engine: "lm-eval"`, `engine_version`, `fixture` (`"fixture:gsm8k_mini"`), `fixture_note`, `model`, `api` (`"chat"` ou `"completions"`), `limit`, `samples`, `num_fewshot`, `max_tokens`, `seed`, `examples` (até 3 `{prompt, target, response}`, cada texto com no máximo 200 caracteres).

`details` de uma tarefa **real de visão**: `engine: "ollama-vision-adapter"`, `engine_note`, `fixture`, `fixture_note`, `scoring: "caption_names_object"`, `model`, `limit`, `images`, `probes`, `confusion {tp, fp, tn, fn}`, `max_tokens`, `seed`, `examples` (até 3 `{image, caption}`).

`details` de uma tarefa **simulada** de um motor real: `{ "engine": "local_sim", "simulated_reason": "..." }`.

`metrics` de tarefas reais traz o que o motor mede, não a lista do catálogo: `gsm8k` devolve `exact_match` e `exact_match_stderr` (o `acc` do catálogo não existe no real); `pope` devolve `f1`, `acc`, `precision`, `recall`, `yes_ratio`. `sample_count` é o número realmente avaliado (`limit`), não o do catálogo. A métrica primária (`primary_metric`) está sempre em `metrics`. No `pope`, `sample_count` conta sondagens (2 por imagem).

`eval_mode` da tarefa de visão real é sempre `multimodal`.

### `runner_config` dos backends `lm_eval` e `vlmeval`

Todas as chaves são opcionais; valor inválido devolve 422.

| Chave | Tipo | Padrão | Limite | Efeito |
|---|---|---|---|---|
| `limit` | inteiro | 8 (texto), 4 (visão, imagens) | 1 a 50 | Amostras por tarefa |
| `max_tokens` | inteiro | 64 (texto), 24 (visão) | 1 a 256 | Tokens de saída por chamada |
| `timeout_seconds` | número | 120 | até 300 (acima disso é cortado) | Prazo de cada chamada ao modelo |
| `max_seconds` | número | 900 | até 3600 | Orçamento do run inteiro; estourou, o run falha com "time limit" |
| `api` | `"chat"` \| `"completions"` | `"chat"` | só texto | Usa `/v1/chat/completions` ou `/v1/completions` |
| `seed` | inteiro | 42 | 0 a 2^31-1 | Semente do modelo e do harness |
| `require_real` | booleano | `false` | | `true`: se o motor real não puder rodar, o run **falha** (status `failed`, `error` com o motivo) em vez de cair na simulação |

Regras do modelo: `target_model` precisa ser um modelo aprovado pelo operador (`qwen2.5:0.5b` para texto, `moondream` para visão por padrão, mais os de `MATRIX_LOCAL_BENCHMARK_MODELS`) e estar baixado no Ollama. Modelos `*-cloud` nunca são aprovados. Fora disso o run cai na simulação com o motivo.

Só `eval_mode: "generate_until"` roda de verdade em texto: o Ollama não devolve logprobs do prompt, então `loglikelihood` vira simulação com motivo. `num_fewshot` real vai até 3.

Cancelamento: `POST /runs/{id}/cancel` vale também para um run `running`; o worker para na próxima amostra e nenhum resultado é gravado.

## Endpoint novo: `GET /api/v1/benchmarks/engines` (viewer)

Para o selo e para desabilitar a opção "real" quando não houver motor. Faz uma sondagem barata (`GET /api/tags`, 5 s) no servidor de modelo local.

```json
{
  "engines": {
    "lm_eval": {
      "available": true, "reason": null,
      "approved_models": ["qwen2.5:0.5b"], "pulled_models": ["qwen2.5:0.5b"],
      "package": "lm-eval", "package_version": "0.4.13",
      "tasks": ["gsm8k"], "eval_modes": ["generate_until"]
    },
    "vlmeval": {
      "available": false, "reason": "model 'moondream' is not pulled on the local model server",
      "approved_models": ["moondream"],
      "package": null, "package_version": null, "adapter": "ollama-vision-adapter",
      "tasks": ["pope"], "eval_modes": ["multimodal"]
    }
  },
  "limits": {
    "max_samples": 50, "max_tokens": 256, "max_request_timeout_seconds": 300.0,
    "max_run_seconds": 3600.0, "default_text_limit": 8, "default_vision_limit": 4
  }
}
```

`available: false` traz `reason`. `pulled_models` só existe quando `available` é `true`. Não leia `approved_models` como segredo: são nomes de modelo públicos.

## Catálogo: `GET /api/v1/benchmarks/catalog`

Cada tarefa ganha `real_engine: boolean` e `real_fixture: string | null`. Hoje só `gsm8k` (lm_eval) e `pope` (vlmevalkit) têm `real_engine: true`; as outras rodam só como simulação rotulada. Os números reais vêm de fixtures pequenas e originais, em estilo do benchmark: **não comparáveis** com as tabelas públicas. Diga isso na tela (ex. rótulo "amostra local").

## Erros e estados

- `status`: `queued`, `running`, `completed`, `failed`, `cancelled` (sem mudança).
- Falha de timeout, resposta 5xx do Ollama ou orçamento estourado: `status: "failed"`, `error` curto (ex. `local model server answered HTTP 500: model runner crashed`, `request timed out`, `the run exceeded its time limit (900s)`).
- Falha do motor real não gera retry no worker (o run já está `failed`).
- Todas as chamadas ao modelo ficam na auditoria (`egress.request`, `purpose: "model"`, `local: true`).

## Texto sugerido para o selo (acessível, não só cor)

- `simulated === false`: "Motor real" (`title`: modelo e motor, de `details.model` e `details.engine`).
- `simulated === true`: "Simulado" e o `simulated_reason` num tooltip/linha de apoio.
