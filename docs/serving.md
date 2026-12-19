# Versão servível: ligar uma versão do registry a um modelo do Ollama local

Fase S1 do Ciclo 9 (AND-108). Tudo roda no Mac do operador, sem custo e sem nuvem.

Uma versão do registry guarda o artefato (adaptador LoRA ou modelo inteiro) e o `lora_config`. Para chamá-la, ela precisa estar **servida**: ligada a um modelo que existe no Ollama local. A ligação fica na própria versão, no campo `serving`:

```json
"serving": {
  "provider": "ollama",
  "model": "matrix-minha-lora:v3",
  "digest": "3f1c…",
  "bound_at": "2026-12-19T18:00:00Z",
  "bound_by": "user:…"
}
```

`serving` é `null` numa versão que não está servida.

## Quem cria o modelo no Ollama

**O servidor nunca cria modelos no Ollama** ([ADR-016](adr/016-tudo-local-ollama.md) continua igual: só rotas de inferência). Quem cria é o operador, no próprio Mac, com o comando `serve-version`:

```bash
# no Mac, com o Ollama nativo rodando e a chave do projeto no ambiente
export MATRIX_ENDPOINT=http://127.0.0.1:8000 MATRIX_API_KEY=mx_…
uv run --project sdk/python matrix-serve-version <model_id> <versão> --base qwen2.5:0.5b
# o mesmo comando pelo matrix-admin (precisa do pacote matrix-sdk instalado):
matrix-admin serve-version <model_id> <versão> --base qwen2.5:0.5b
```

O comando:

1. baixa o artefato da versão (com conferência de SHA-256) e o desempacota se for um zip (com proteção contra caminhos que saem da pasta e links);
2. decide o que é: **adaptador** (`adapters.safetensors`, `adapter_model.safetensors`, `adapter_config.json`, um `.safetensors` solto, ou um `.gguf` quando a versão tem `lora_config`) vira `FROM <base>` + `ADAPTER <caminho>`; **modelo inteiro** (um `.gguf`, ou uma pasta com `config.json` e pesos, como um adaptador já fundido) vira `FROM <caminho>`;
3. escreve o Modelfile e roda `ollama create <tag> -f Modelfile` no Mac;
4. lê o digest da tag no Ollama do Mac (`GET /api/tags`, em `OLLAMA_HOST` ou `http://127.0.0.1:11434`) e liga a versão à tag pela API.

Opções:

| Opção | Padrão |
|---|---|
| `--tag nome:v1` | `matrix-<nome do modelo>:v<versão>` |
| `--base <modelo do Ollama>` | `lora_config.base_model` da versão, senão `base_model` do modelo registrado |
| `--adapter` / `--full-model` | decidido pelos arquivos |
| `--ollama <executável>` | `ollama` |
| `--keep-files` | apaga o download e o Modelfile no fim |

O Ollama importa adaptadores safetensors só de algumas famílias (Llama, Mistral, Gemma). Para as outras, funda o adaptador no modelo base e registre o modelo inteiro (`--full-model`).

## API

| Rota | Papel | O que faz |
|---|---|---|
| `PUT /api/v1/models/{id}/versions/{v}/serving` | member (admin se a versão está em `production` ou tem `@champion`/`@production`) | Liga a versão a uma tag que **já existe** no Ollama local. Corpo: `{"provider": "ollama", "model": "<tag>", "digest": "<opcional>"}` |
| `DELETE /api/v1/models/{id}/versions/{v}/serving` | igual ao `PUT` | Desliga a versão (o modelo no Ollama fica como está) |
| `GET /api/v1/serving/resolve?ref=<nome>@<alias>` | viewer | Resolve `nome@alias` (ou `nome@3`) para a tag servida |

As mesmas rotas existem sob `/api/v1/mlops/`.

Na ligação, o servidor confere a tag pelo Ollama que o operador listou em `MATRIX_LOCAL_MODEL_ENDPOINTS`, só por `GET /api/tags` (ou `POST /api/show`, se o servidor de modelos não listar tags), e guarda o digest que o Ollama informa. Erros:

- **422** se a tag não existe no Ollama local (a mensagem diz como criá-la), se o nome é inválido ou se é um modelo de nuvem do Ollama (`…-cloud`), que mandaria os prompts para fora do Mac;
- **409** se o `digest` enviado não bate com o que o Ollama do servidor informa (o servidor está olhando outro Ollama, ou a tag foi recriada);
- **503** se nenhum servidor de modelos local está configurado ou ele não responde.

Na resolução: **404** se o modelo, o alias ou a versão não existe no projeto; **409** se a versão apontada não está servida. Nunca cai para outra versão.

Ligar e desligar ficam no log de auditoria (`model.serving_set`, `model.serving_clear`).

## SDK

```python
import matrix_sdk as mx
from matrix_sdk.serving import serve_version

client = mx.MatrixClient(api_key, "http://127.0.0.1:8000")
serve_version(model_id, 3, client=client, base="qwen2.5:0.5b")   # ollama create + ligação
client.registry.serve(model_id, 3, "minha-tag:v3")               # só a ligação (a tag já existe)
client.registry.resolve("minha-lora@champion")                    # -> {"model": "minha-tag:v3", ...}
client.registry.unserve(model_id, 3)
```

## Banco

Migração `0017` (`migrations/fragments/s1_serving.py`): cinco colunas anuláveis em `mlops_model_versions` (`serving_provider`, `serving_model`, `serving_digest`, `serving_bound_at`, `serving_bound_by`). Sem preenchimento retroativo. O downgrade apaga as ligações (as versões ficam) e registra quantas eram.

## O que fica para depois

- A1 (AND-113): avaliação real contra a tag servida.
- G1 (AND-114): o gateway chama `matrix/<modelo>@<alias>` usando a resolução daqui.
- A ADR que deixaria o próprio servidor criar modelos no Ollama (`create` e `blobs`) continua na lista de aprovações do André; esta fase não depende dela.
