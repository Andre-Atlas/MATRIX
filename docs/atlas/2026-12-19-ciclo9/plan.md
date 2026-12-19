# Ciclo 9 — Laço de desenvolvimento de modelos no Mac

`ATLAS · feature · arquitetura, dados, auditoria, design · standard → plano, execução por tarefas, revisão, auditoria final · lanes: arquitetura, auditoria, design`

## Contexto
Primeiro dos três ciclos que o André aprovou em 2026-12-19 no documento [Escopo do MATRIX e ciclos restantes](../2026-12-19-escopo/escopo-e-ciclos-restantes.md) ("Aprovo, sem a E1"). Regra dele do mesmo dia: **o projeto roda completamente local, no MacBook Pro M5 Pro dele, sem custos.** Alvo deste ciclo: Apple Silicon, Metal e MLX onde fizer sentido; nada de GPU NVIDIA, serviço pago ou nuvem no caminho de uso.

Hoje o laço "treinei um modelo, ele é melhor?" para no meio:

1. **A avaliação de uma versão registrada é simulada.** `POST /mlops/models/{id}/versions/{v}/evaluate` cria benchmark `local_sim` fixo em `gsm8k` com `simulated=True` (`server/src/matrix_server/api/mlops.py:1441`).
2. **Nada liga uma versão do registry a um modelo que se possa chamar.** A versão guarda artefato e `lora_config`, mas não diz qual modelo do Ollama a serve; o servidor também não pode criar modelos no Ollama (ADR-016 bloqueia `create` e `blobs` de propósito).
3. **Só duas tarefas de benchmark são reais** (`gsm8k_mini` e `pope_mini`, `benchmarks/catalog.py`); o resto do catálogo é simulação rotulada.
4. **Não há caminho de fine-tune do Mac.** O SDK integra Transformers, PyTorch, sklearn, XGBoost e LightGBM, mas não o MLX-LM, que é o que roda no Metal.
5. **A telemetria de GPU só existe por NVML** (`sdk/python/src/matrix_sdk/system.py`): no Mac nenhum treino mostra GPU.
6. **O Ollama padrão do compose roda em contêiner,** e no macOS o Docker não usa o Metal. Na prática o Mac já usa o Ollama nativo (`docs/atlas/2026-12-19-ciclo7/c1-carga-mac.md`), mas o padrão contraria a regra do André.

**Regras que continuam valendo:** tudo local e sem custo; cada fase num branch próprio com PR, e quem executa acompanha o CI no GitHub e mescla no minuto em que fica verde; aprovações em lote no fim; trabalho que só o Mac faz vai para a sessão do Mac por card assim que estiver pronto. Este ciclo começa enquanto os Ciclos 7 e 8 terminam (regra do André de 2026-12-19, 13h44).

**Migrações:** a próxima livre depois de rebasear no `main` (0016 se ninguém a usou). A S1 é dona da primeira; outra fase que precise de schema entrega fragmento em `server/migrations/fragments/`.

## Decisões de arquitetura
1. **O servidor nunca cria modelo no Ollama.** Quem roda `ollama create` é o operador, no próprio Mac, por um comando do SDK e do `matrix-admin` (`serve-version`), que baixa o artefato, monta o Modelfile (`FROM` + `ADAPTER`) e registra a tag na versão. O servidor só confere a tag por rotas de inferência já permitidas. A ADR que deixaria o servidor fazer isso sozinho vai para a lista de aprovações.
2. **Fine-tune padrão no Mac é o MLX-LM,** num extra opcional do SDK. Transformers e PyTorch continuam como estão (MPS onde houver).
3. **Benchmarks com fixtures próprias como caminho padrão,** pequenas, versionadas no repositório e no formato das tarefas oficiais, rotuladas "fixture própria, não comparável com números publicados". Baixar os datasets oficiais do Hugging Face fica para a decisão do André.
4. **Sem `serving`, nada de avaliação simulada.** A avaliação de versão sem modelo servido responde 409 com o motivo; a simulação fica só no modo demo rotulado.
5. **No Mac, o Ollama padrão é o nativo** (Metal), alcançado pelo compose em `host.docker.internal:11434`; o contêiner fica para Linux. A exceção de egress do ADR-016 continua exigindo endereço privado ou loopback.

## Tarefas
| # | Tarefa | Onde roda | Conflita com R1 ou W1 do Ciclo 7? | Lane | Nível | Modelo/esforço |
|---|---|---|---|---|---|---|
| S1 | Versão servível: `serving` na versão, resolução de alias, comando do operador `serve-version`, migração | Nuvem; comando provado no Mac na V1 | Não (mlops, storage, SDK) | `[data]` | C4 | opus/medium + database-reviewer |
| B1 | Benchmarks reais com fixtures próprias: `ifeval_mini`, `mcq_mini`, `bbh_mini`, `code_mini` (no sandbox) | Nuvem; rodada com Ollama no Mac na V1 | Não (só `benchmarks/`) | `[core]` | C3 | sonnet/medium |
| T1 | Integração do MLX-LM no SDK: run, métricas, memória do Metal, adaptador como artefato, versão registrada | Nuvem; treino real no Mac na V1 | Não (só `sdk/python/`) | `[core]` | C4 | opus/medium |
| H1 | Telemetria do Apple Silicon no `sys/*` (GPU pelo `ioreg`, memória unificada, Metal) | Nuvem; prova no Mac na V1 | Não (só `sdk/python/`, junto da T1) | `[core]` | C3 | sonnet/medium |
| M0 | Ollama nativo com Metal como padrão no Mac (compose, `Makefile`, `check_compose.py`, `docs/local.md`, nota no ADR-016) | Nuvem; prova no Mac na V1 | Sim (compose e `Makefile`, como a R1): depois da R1 | `[arch]` | C3 | sonnet/medium + segurança |
| A1 | Avaliação real da versão: experimento com o juiz e benchmark real contra a tag servida; 409 sem `serving`; SDKs | Nuvem; rodada real no Mac na V1 | Não | `[core]` | C4 | opus/medium |
| G1 | Gateway chama `matrix/<modelo>@<alias>`; mover o alias troca o destino | Nuvem | Sim (gateway, como a R1): depois da R1 | `[arch]` | C3 | sonnet/medium |
| L1 | Web: versão servida, avaliação real e leaderboard base × fine-tune | Nuvem | Sim (`apps/web/`, como a W1): depois da W1 | `[design]` | C3 | sonnet/medium + design-director + a11y |
| V1 | Laço de ponta a ponta no MacBook Pro M5 Pro: fine-tune LoRA com MLX, versão servida, avaliação real, base × fine-tune, `@champion` no gateway, `make verify-local` | **Só Mac** | — | `[core]` | C3 | sonnet/medium |
| Z1 | Auditoria final, relatório e PR; triagem do backlog do Z1 do Ciclo 8 | Nuvem | — | `[audit]` | C5 | opus/high |

## Critério de pronto
- **S1:** versão ligada a uma tag aparece na API e no SDK; alias resolve para a tag; tag inexistente dá erro claro; isolamento por projeto e papéis testados; a migração sobe e desce em SQLite e PG; database-reviewer sem HIGH.
- **B1:** cada fixture roda no lm-eval (ou no sandbox, para código) contra um servidor compatível falso no CI com `simulated=false` e o rótulo de fixture própria; teste ao vivo marcado `engines`.
- **T1:** testes com um `mlx_lm` falso cobrem métricas, artefato e linhagem; sem o extra, erro claro e nenhum run falso.
- **H1:** testes com saídas gravadas de `ioreg`; o backend usado aparece no run; nada pede `sudo`.
- **M0:** no Mac o compose chega ao Ollama nativo sem abrir egress para outro host (teste de egress); no Linux nada muda; revisão de segurança sem HIGH.
- **A1:** versão servida gera avaliação `simulated=false` ligada à versão e à linhagem, com teste que falhava antes; versão sem `serving` dá 409.
- **G1:** com dois modelos servidos falsos, mover o alias troca o destino na próxima requisição; alias sem versão servida dá erro, sem fallback.
- **L1:** Vitest, Playwright e axe (incluindo `moderate`) verdes; campo ausente aparece como "—".
- **V1:** saída de cada passo no relatório do ciclo; tudo no Metal, sem nuvem e sem custo.
- **Z1:** zero CRITICAL e HIGH abertos, relatório em `docs/atlas/2026-12-19-ciclo9/`, backlog com destino.
- Em todas: CI verde e PR mesclado no minuto em que fica verde.

## Ordem
1. **Já, sem conflito com a R1 e a W1 do Ciclo 7:** S1 ∥ B1 ∥ T1.
2. H1 na próxima vaga (mesmo pacote da T1: trazer o `main` antes de mesclar).
3. A1 depois de S1 e B1.
4. M0 e G1 depois da R1 do Ciclo 7 (AND-97); G1 também depois da S1.
5. L1 depois da W1 do Ciclo 7 (AND-98) e da A1.
6. V1 no Mac por card, em partes, assim que as fases de que cada parte depende estiverem no `main` (T1 e H1 primeiro, para o treino).
7. Z1 depois de todas.

| Tarefa | Bloqueada por |
|---|---|
| S1, B1, T1 | — |
| H1 | — (vaga) |
| A1 | S1, B1 |
| M0 | R1 do Ciclo 7 (AND-97) |
| G1 | S1, R1 do Ciclo 7 (AND-97) |
| L1 | A1, W1 do Ciclo 7 (AND-98) |
| V1 | todas as fases de nuvem, em partes |
| Z1 | todas as outras |

## Riscos
- **Formato do adaptador:** o Ollama importa adaptadores safetensors para algumas famílias (Llama, Mistral, Gemma); para outras é preciso fundir o adaptador no modelo e importar o modelo inteiro. A T1 e a S1 cobrem os dois caminhos, e a V1 escolhe o modelo base por isso.
- **Fixtures próprias provam o caminho, não ranqueiam modelos:** por isso o rótulo "não comparável" em todo lugar.
- **Memória do Mac (24 GB):** treino LoRA pequeno e juiz `qwen2.5:7b` não devem rodar ao mesmo tempo; a V1 mede e registra.
- **Ordem de corte:** L1, depois H1.

## Lista de aprovações em lote (não bloqueia o ciclo)
- Baixar uma vez os datasets oficiais do Hugging Face (IFEval, MMLU-Pro, BBH, HumanEval) para benchmarks comparáveis, com exceção de egress só para isso.
- ADR que deixaria o servidor criar modelos no Ollama local (`create` e `blobs`), no lugar do comando do operador.
- Baixar o modelo base do fine-tune da V1 (um modelo pequeno em formato MLX, na faixa de 1 a 2 GB).

## Notas para os Ciclos 10 e 11 (mesma regra: só o Mac, sem custo)
- **Ciclo 10:** juiz e geração de dataset sintético no `qwen2.5:7b` nativo (Metal); playground lado a lado só com modelos locais do Ollama; os provedores pagos (`openai`, `anthropic`) ficam fora do caminho normal e dos testes de pronto; trace automático do gateway sobre o Ollama nativo.
- **Ciclo 11:** embeddings do cache semântico e do drift pelo `all-minilm` no Ollama nativo; alvos do red-team só locais (gateway e modelos do Ollama); nada de serviço externo de moderação.

## Linear
Projeto **MATRIX · Ciclo 9 — laço de desenvolvimento de modelos no Mac** (P-AND-10).

| Tarefa | Issue |
|---|---|
| S1 | AND-108 |
| B1 | AND-109 |
| T1 | AND-110 |
| H1 | AND-111 |
| M0 | AND-112 |
| A1 | AND-113 |
| G1 | AND-114 |
| L1 | AND-115 |
| V1 | AND-116 |
| Z1 | AND-117 |
