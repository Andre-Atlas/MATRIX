# ADR-017: benchmarks reais no Ollama local (lm-eval e adaptador de visão)

Status: aceito · 2026-12-16

## Contexto
O ADR-010 previa os motores `lm-evaluation-harness` e `VLMEvalKit`; até aqui eram stubs que respondiam `EngineUnavailable`. O ciclo 3 (ADR-016) exige tudo local, sem custo e sem rede pública: o modelo é o Ollama da máquina (`qwen2.5:0.5b`, `moondream`), em CPU, e o servidor só alcança caminhos de inferência por `egress.local_model_client`.

## Decisão
1. **Texto: `lm-eval` real.** O harness roda de verdade (prompts few-shot, filtros de resposta, métricas, erro padrão). O que é nosso é o `LM` (`MatrixLocalLM`), que manda cada requisição por `local_model_client(purpose="model")` para `/v1/chat/completions` ou `/v1/completions`, e as tarefas: configurações montadas em código com `dataset_path: json` sobre fixtures no disco (`benchmarks/fixtures/gsm8k_mini`), `TaskManager(include_defaults=False)` (as tarefas embutidas baixam do Hugging Face) e o Hub em modo offline. O usuário escolhe só nomes do catálogo, nunca YAML ou caminho de dataset. Só `generate_until`: o Ollama ignora `echo`/`logprobs`, então `loglikelihood` não existe de verdade e é simulado com motivo.
2. **Visão: adaptador mínimo, não VLMEvalKit.** Justificativa:
   - `vlmeval` não está no PyPI (404); só se instala de um clone do git, e puxa `torch`, `transformers` e OpenCV (gigabytes, sem GPU);
   - os datasets (POPE, MMMU, DocVQA) vêm do Hugging Face ou de URLs do opencompass por `requests`/`urllib`, fora do `egress`; não dá para provar que um run não toca a rede pública;
   - os wrappers de API dele têm pilha HTTP própria e contornariam o cliente local.

   O adaptador mantém o mesmo contrato (`BenchmarkTaskResult`, `simulated` por tarefa) e chama `moondream` pelo mesmo cliente local, com a imagem num `data:` URI. O benchmark é o `pope`, sobre 8 imagens sintéticas desenhadas por `fixtures/make_pope_mini.py` (stdlib; um teste confere que os arquivos commitados são a saída do script). O `moondream` no Ollama ignora a pergunta e descreve a imagem; por isso cada imagem recebe uma legenda e cada sondagem ("Is there a circle in the image?") é respondida pelo texto da legenda.
3. **`simulated=false` só com número real.** O run é `simulated=false` quando todas as tarefas foram medidas pelo motor. Se o motor não puder rodar (extra `engines` ausente, sem servidor local, modelo não aprovado ou não baixado, tarefa sem fixture, `loglikelihood`, `num_fewshot` acima de 3), a tarefa roda no simulador determinístico, `simulated=true`, com o motivo em `simulated_reason`. `runner_config.require_real: true` troca a queda por falha. Um motor real que começa e falha (timeout, 5xx, orçamento) falha o run: nunca vira número simulado.
4. **Modelos aprovados pelo operador (revisão C3, item 8).** `target_model` precisa estar em `MATRIX_LOCAL_CHAT_MODEL`/`MATRIX_LOCAL_VISION_MODEL` ou em `MATRIX_LOCAL_BENCHMARK_MODELS`, estar listado pelo servidor e nunca terminar em `-cloud`/`:cloud`.
5. **Limites.** Amostras (`limit` até 50), tokens de saída (até 256), prazo por chamada (até 300 s), orçamento do run (`max_seconds` até 3600 s), saída cortada em 4000 caracteres, resposta JSON até 2 MB, fixtures de até 200 KB por imagem. Cancelamento e orçamento são checados antes de cada chamada. Progresso por tarefa e por amostra em `summary_metrics.progress`.
6. **Sem migração.** `progress`, `simulated_reason` e `task_details` vão em `summary_metrics` (JSON) e a API os expõe como campos próprios.

## Consequências
- Os números provam que o motor real rodou sobre dados reais, não comparam modelos nem batem com tabelas públicas (fixtures pequenas e originais).
- Só `gsm8k` e `pope` rodam de verdade; as demais tarefas do catálogo seguem como simulação rotulada até ganharem fixture.
- `lm-eval` fica no extra opcional `engines` (`uv sync --extra engines`); sem ele o servidor sobe normalmente.
- O processo do worker, enquanto o harness roda, tem `HF_HUB_OFFLINE`/`HF_DATASETS_OFFLINE` ligados; o ambiente anterior é restaurado depois.
- Um benchmark de visão em CPU leva dezenas de segundos por imagem (carga do modelo incluída): por isso o padrão é 4 imagens.
