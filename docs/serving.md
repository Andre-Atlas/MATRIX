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
3. antes de mexer no Ollama, olha o que já existe nele (`GET /api/tags`, em `OLLAMA_HOST` ou `http://127.0.0.1:11434`):
   - uma tag que já existe e não é a desta versão **não é sobrescrita**, porque o `ollama create` troca os pesos sem avisar. Use outra `--tag`, ou `--replace` para trocar mesmo;
   - o modelo base do adaptador **precisa estar instalado**, porque o `ollama create` baixaria o que falta. O comando para e diz o que falta, e nada é baixado sozinho;
4. escreve o Modelfile e roda `ollama create <tag> -f Modelfile` no Mac;
5. lê o digest da tag no Ollama do Mac e liga a versão à tag pela API.

Opções:

| Opção | Padrão |
|---|---|
| `--tag nome:v1` | `matrix-<nome do modelo>:v<versão>` |
| `--base <modelo do Ollama>` | o primeiro que estiver instalado entre `lora_config.base_model` da versão e `base_model` do modelo registrado. Um fine-tune com MLX grava ali um nome do Hugging Face ou uma pasta, que não é nome do Ollama: nesse caso, passe `--base` |
| `--replace` | não sobrescreve uma tag que existe e não é a desta versão |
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
- **422** também se a tag foi criada a partir de um modelo de nuvem do Ollama: o nome é comum, mas o Ollama informa `remote_host`, e os prompts sairiam do Mac;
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

## Avaliação real de uma versão (A1)

`POST /api/v1/models/{id}/versions/{v}/evaluate` (member; também sob `/api/v1/mlops/`) avalia a versão contra a tag que a serve. Antes do A1 essa rota criava um benchmark `local_sim` fixo em `gsm8k`, com `simulated=True`: o modelo nunca era chamado.

- **Benchmark real:** motor `lm_eval` sobre as fixtures próprias do B1, com `require_real` (tarefa que não roda de verdade falha a execução, em vez de virar simulação) e `target_model` = a tag servida. Padrão: `gsm8k`, `ifeval`, `mmlu_pro` e `bbh`; `humaneval` (sandbox Docker) só quando pedido; `tasks: []` desliga o benchmark. `limit` fixa as amostras por tarefa (1 a 50, o teto do motor). Todo resultado leva o rótulo "fixture própria, não comparável com números publicados".
- **Experimento com o juiz local:** com `dataset_id` (golden dataset), uma variante com a tag servida no provedor `ollama`, julgada pelo juiz local (`qwen2.5:7b` por padrão). `metrics` e `prompt` são opcionais (padrão: rubrica `g_eval` de correção e uma instrução curta). A proveniência do juiz sai como em todo experimento.
- Os dois ficam ligados à versão na linhagem (`evaluated_by`), com a tag e o digest servidos (`served` na resposta, `runner_config.served` no benchmark). A chamada fica no log de auditoria (`model.evaluate`).
- **409** se a versão não está servida: nada é simulado no lugar. `demo: true` é a simulação rotulada (benchmark `local_sim` com nome `[demo] …`, nenhum modelo chamado).

A tag servida não está na lista de modelos aprovados do operador (`MATRIX_LOCAL_BENCHMARK_MODELS`, lista do juiz). Ela é aceita só nessas execuções, porque a versão está ligada a ela no projeto e a ligação foi conferida no Ollama local. O benchmark e o experimento conferem a ligação de novo quando rodam: se ela foi desfeita ou trocada no meio, a tag não é chamada. Um benchmark ou experimento comum que cite a tag continua recusado.

```python
handle = client.registry.evaluate(model_id, 3, dataset_id=golden_id, limit=20)
state = client.registry.evaluation(handle)   # benchmark, experiment, done
```

No SDK TypeScript: `client.models.evaluate(modelId, 3, { datasetId })` e `client.models.evaluation(handle)`.

## Na web: avaliação da versão e leaderboard (L1, AND-115)

Em **Models → Versions & Promotion**, a coluna *Served As* mostra a tag do Ollama local e o começo do digest de cada versão (ou "—" quando ela não está servida). O botão **Evaluation** de cada versão abre o painel dela:

- **Como ela está servida:** tag, digest, quando e por quem foi ligada. Sem `serving`, o painel diz como servir (`matrix-admin serve-version <id> <versão>` no Mac) e não oferece a avaliação: nada é simulado no lugar.
- **Rodar a avaliação:** as tarefas das fixtures próprias (GSM8K, IFEval, MMLU-Pro e BBH marcadas; HumanEval, que roda no sandbox Docker, só quando marcada), amostras por tarefa (1 a 50, o teto do motor) e, opcionalmente, um golden dataset para o experimento julgado. Chama `POST /api/v1/models/{id}/versions/{v}/evaluate` (A1).
- **Último resultado real:** pontuação por tarefa com o selo "fixture própria, não comparável", o modelo chamado e, quando houver, o experimento julgado com a proveniência do juiz (modelo do juiz local, ou "heurística simulada"). O painel acompanha o benchmark e o experimento enquanto estão na fila ou rodando.

A aba **Leaderboard** mostra tarefa × métrica × versão do modelo registrado:

- Uma coluna para o **modelo base** (benchmarks reais sem versão cujo `target_model` é o `base_model` do modelo, ou o `lora_config.base_model` de uma versão) e uma para cada versão, com o último benchmark real de cada uma.
- **Δ** compara um par escolhido; o padrão é o modelo base contra a versão `@champion` (sem números do base, a versão mais antiga com números). Δ é o candidato menos a base.
- Só números reais: execuções `local_sim`, `[demo]` e tarefas marcadas como simuladas nunca entram. Célula sem número real mostra "—".
- Tarefas das fixtures próprias levam o selo **"fixture própria, não comparável"** (texto completo: "fixture própria, não comparável com números publicados"): servem para comparar versões entre si, não para ranquear contra leaderboards públicos.
- Cada versão com resultado tem o link para a sua linhagem (dataset → run → versão → avaliação).

Para ter a coluna do modelo base, rode um benchmark nele pela tela **Benchmarks** (motor `lm_eval`, o modelo base na lista aprovada do operador).

## Banco

Migração `0017` (`migrations/fragments/s1_serving.py`): cinco colunas anuláveis em `mlops_model_versions` (`serving_provider`, `serving_model`, `serving_digest`, `serving_bound_at`, `serving_bound_by`). Sem preenchimento retroativo. O downgrade apaga as ligações (as versões ficam) e registra quantas eram.

## Gateway: `matrix/<modelo>@<alias>` (G1, AND-114)

Um app pessoal chama o gateway com o nome do modelo do registry e um alias, e o gateway chama a tag servida daquela versão no Ollama local:

```bash
curl -s http://127.0.0.1:8000/api/v1/gateway/chat/completions \
  -H "Authorization: Bearer mxv_…" -H "Content-Type: application/json" \
  -d '{"model": "matrix/minha-lora@champion", "messages": [{"role": "user", "content": "oi"}]}'
```

Promover outra versão a `@champion` (`PUT /api/v1/models/{id}/aliases/champion`) muda o modelo chamado **na próxima requisição**, sem trocar código no app.

- Vale para chat (com e sem `stream`) e para embeddings. `matrix/<modelo>@3` fixa uma versão.
- **Só o provedor local:** uma referência nunca vai para um provedor pago; `provider` diferente de `ollama` dá **400** `served_ref_local_only`.
- **Sem fallback:** modelo, alias ou versão que não existe no projeto dá **404** `model_ref_not_found`; versão que não está servida dá **409** `model_version_not_served`; nome malformado (`matrix/x` sem `@`) dá **400** `invalid_model_ref`. Nada é chamado nesses casos.
- **Tag recriada:** uma tag é só um nome. Se ela foi recriada com outros pesos depois da ligação (ou apagada), a versão ligada a ela responde **409** `model_version_changed`, em vez de responder com o modelo novo como se fosse a versão antiga. O gateway compara o digest a cada resolução fora do cache; o benchmark e o experimento da avaliação comparam ao começar. Para voltar a chamar, rode `serve-version` de novo, com uma tag só dessa versão.
- A ligação da versão é a autorização: a tag servida não precisa estar em `MATRIX_GATEWAY_LOCAL_MODELS`, porque um membro do projeto a ligou depois de o servidor conferir que ela existe no Ollama local. Modelos `*-cloud` continuam recusados.
- A resposta diz o que foi chamado: `x_matrix.served` (`ref`, `model_name`, `version`, `alias`, `model`, `digest`) e os cabeçalhos `x-matrix-served-version` e `x-matrix-served-model`. O log do gateway guarda a tag que respondeu.
- O cache de respostas do gateway usa a tag e o digest, então a resposta guardada da versão antiga não volta depois da troca do alias nem de recriar a tag.
- Chave virtual com `allowed_models` pode listar a própria referência (`"matrix/minha-lora@champion"`) ou a tag (`"ollama/<tag>"`).
- **Cache de resolução:** curto, por projeto (`MATRIX_GATEWAY_SERVED_REF_CACHE_SECONDS`, padrão 2 s, `0` desliga). Qualquer mudança de alias, de ligação ou a remoção de um modelo limpa o cache do projeto na hora e de novo quando a mudança é gravada; uma resolução lida antes da mudança nunca é guardada depois dela. A API roda um processo só, então a troca vale na próxima requisição; com vários processos, o prazo do cache limita o atraso dos outros.

## O que fica para depois

- A1 (AND-113): avaliação real contra a tag servida.
- V1 (AND-116, no Mac): provar a troca do `@champion` com dois modelos reais no Ollama nativo, pelo gateway.
- A ADR que deixaria o próprio servidor criar modelos no Ollama (`create` e `blobs`) continua na lista de aprovações do André; esta fase não depende dela.
