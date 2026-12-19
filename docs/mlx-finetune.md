# Fine-tune no Mac com MLX-LM

Caminho padrão de fine-tune do MATRIX no MacBook (Apple Silicon, Metal), tudo local e sem custo
(Ciclo 9, T1). Módulo: `matrix_sdk.integrations.mlx`.

## Instalar

```bash
cd sdk/python
uv sync --extra mlx          # ou: pip install 'matrix-sdk[mlx]'
```

O extra `mlx` só instala `mlx` e `mlx-lm[train]` em macOS arm64. Em qualquer outra máquina ele não
instala nada, e `from matrix_sdk.integrations import mlx` falha na hora com a dica do `pip install`,
antes de qualquer run ser criado.

O modelo base precisa estar em formato MLX, numa pasta local ou num repositório do Hugging Face. Um
repositório do HF é baixado pelo MLX-LM na primeira vez: passe uma pasta local para não baixar nada.

## Treinar

```python
from matrix_sdk.integrations import mlx as mx_mlx

result = mx_mlx.finetune(
    model="/models/qwen2.5-0.5b-instruct-mlx",
    data="data/sft",                      # train.jsonl e valid.jsonl no formato do MLX-LM
    adapter_path="adapters/sft-v1",
    iters=200, learning_rate=1e-5, lora_parameters={"rank": 8},
    dataset_version="<id da versão do dataset>",   # linhagem dataset -> run
    register_as="qwen-sft",                         # linhagem run -> versão do registry
)
```

Qualquer argumento do `mlx_lm lora` entra como palavra-chave; nome desconhecido dá `TypeError` antes de
qualquer chamada ao servidor. `model` e `data` são obrigatórios porque os padrões do MLX-LM apontam para
downloads do Hugging Face.

O que fica no run:

| O quê | Onde |
|---|---|
| Hiperparâmetros e `lora_config` | params do run |
| `train/loss`, `train/perplexity`, `train/learning_rate` | métricas, passo = iteração do MLX-LM |
| `train/tokens_per_second`, `train/iterations_per_second`, `train/trained_tokens` | métricas |
| `mlx/peak_memory_gb` (pico de memória do Metal) | métricas |
| `val/loss`, `val/perplexity`, `val/time_s` | métricas |
| Adaptador (`adapter_config.json` + `adapters.safetensors`) | artefato `model`, zip reprodutível (mesmo conteúdo, mesmo SHA-256) |
| Versão do modelo (`model_type="lora"`, `lora_config`, métricas finais) | registry, com `run_id` |

Sem `run`, `finetune` cria um e o fecha (`failed` se o treino quebrar, sem subir adaptador). Com um run
seu, ele só registra; `dataset_version` só vale para run novo.

Para usar o seu próprio laço (`mlx_lm.lora.train_model` ou `mlx_lm.tuner.trainer.train`):
`MatrixCallback(run, config=args)` e depois `log_adapter(adapter_path, run, register_as=...)`.

## Levar para o Ollama

O MATRIX nunca cria modelo no Ollama (ADR-016): o helper só prepara o `Modelfile` e devolve o comando
que o operador roda no Mac.

```python
export = mx_mlx.export_for_ollama("adapters/sft-v1", tag="qwen-sft:v1", out_dir="ollama/qwen-sft")
print(" ".join(export.create_command))   # ollama create qwen-sft:v1 -f .../Modelfile
```

- `mode="fused"` (padrão): `mlx_lm fuse --dequantize` funde o adaptador no modelo base e o `Modelfile`
  aponta para a pasta safetensors fundida. Funciona para as arquiteturas que o Ollama importa de
  safetensors.
- `mode="gguf"`: o mesmo com `--export-gguf` (só Llama, Mistral e Mixtral).
- `mode="adapter"`: sem fundir, `FROM <modelo base no Ollama>` + `ADAPTER <pasta>`. Só para Llama,
  Mistral e Gemma, com o mesmo modelo base sem quantização. O MLX-LM grava o adaptador no formato dele,
  então esse caminho precisa ser provado no Mac antes de virar padrão.

## Teste ao vivo (só no Mac)

```bash
MATRIX_MLX_MODEL=/models/um-modelo-mlx-pequeno uv run pytest -m mlx_live tests/test_mlx_live.py
```

Fora do Mac o teste não é coletado (`addopts = -m 'not mlx_live'`); selecionado sem o modelo ou sem o
extra, ele falha em vez de pular.
