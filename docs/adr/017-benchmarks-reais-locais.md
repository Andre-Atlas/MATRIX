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

## Adendo B1 · Ciclo 9 (2026-12-19, AND-109): fixtures próprias de IFEval, múltipla escolha, BBH e código

**Decisão.** Mais quatro tarefas do catálogo rodam de verdade, sobre fixtures nossas, pequenas e versionadas em `server/src/matrix_server/benchmarks/fixtures/`, no mesmo formato das tarefas oficiais:

| Tarefa do catálogo | Fixture | Formato | Onde roda | Métrica principal do resultado real |
|---|---|---|---|---|
| `ifeval` | `ifeval_mini` (12) | IFEval (`key`, `prompt`, `instruction_id_list`, `kwargs`) | lm-eval | `strict_acc` (também `loose_acc` e por instrução) |
| `mmlu_pro` | `mcq_mini` (12 + 3 de few-shot) | MMLU-Pro (`question`, `options`, `answer`, `answer_index`, `category`) | lm-eval | `acc` (letra escolhida, resposta direta) |
| `bbh` | `bbh_mini` (12 + 3) | BBH (`input`, `target`) | lm-eval | `exact_match` (geração; não há log-verossimilhança normalizada no Ollama) |
| `humaneval` | `code_mini` (8) | HumanEval (`prompt`, `test`, `entry_point`) | sandbox Docker | `pass@1` |

- **IFEval:** as checagens são nossas (`benchmarks/own_scoring.py`), com os mesmos ids de instrução, os mesmos `kwargs` e as mesmas regras estrita e frouxa da implementação de referência, para um subconjunto que não precisa de tokenizador. O módulo `lm_eval.tasks.ifeval` não é importado: ele chama `nltk.download` ao carregar, o que sairia para a rede pública.
- **Código:** cada resposta vira um programa (a função, o `check` do problema e a chamada) que roda com `python -c` num contêiner novo do sandbox endurecido (`--network none`, somente leitura, uid 65534, sem capacidades, memória 256 MB, 64 pids, 1 CPU, 15 s). Passa quem sai com código 0. Nada roda no processo do worker; sem Docker ou sem a imagem, a tarefa vira simulação rotulada (ou falha com `require_real`). O `humaneval` do lm-eval não é usado: ele baixa o dataset e executa o código no próprio processo.
- **Rótulo:** todo resultado real dessas fixtures (e do `gsm8k`) leva `fixture_label` = "fixture própria, não comparável com números publicados" e `comparable_with_published: false` nos detalhes da tarefa e no resumo do run; o catálogo traz `real_fixture_label`. O SDK Python tem `benchmarks.fixture_labels(run)`.
- **Tokens:** sem `runner_config.max_tokens`, cada fixture usa o seu padrão (IFEval e código 256, múltipla escolha 16, BBH 32, GSM8K 64).
- **Few-shot:** até 3 em `mmlu_pro`, `bbh` e `gsm8k`; `ifeval` e `humaneval` são zero-shot.

**Datasets oficiais: desligado, aguardando o OK do André.** O servidor nunca baixa os datasets do Hugging Face. A opção que existe é `MATRIX_BENCHMARK_DATA_DIR` (vazia por padrão): se apontar para um diretório com `<fixture>/test.jsonl` (e `train.jsonl` quando houver few-shot) no mesmo formato, a tarefa lê dali e o resultado diz `data_source: "operator"`, com o rótulo "dados do operador em MATRIX_BENCHMARK_DATA_DIR, avaliados pelo protocolo reduzido do MATRIX: não comparável com números publicados". Mesmo com os dados oficiais, o protocolo daqui (até 50 amostras, resposta direta sem cadeia de raciocínio, só geração) não reproduz o publicado. Trazer os arquivos oficiais para esse diretório é um passo manual, feito uma vez, que está na lista de aprovações em lote do Ciclo 9 e ainda não foi feito.

**CI.** O job `engines-fixtures` roda a cada push: instala o extra `engines` (o lm-eval 0.4.13 não puxa `torch`), baixa `python:3.12-slim` e roda as quatro fixtures no lm-eval e no sandbox contra um servidor compatível falso em 127.0.0.1, com `simulated=false`, sem skip. O teste ao vivo (`test_benchmarks_real_ollama.py`, marcador `engines`) roda as quatro contra o Ollama do Mac.
