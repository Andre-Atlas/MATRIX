# Escopo do MATRIX e ciclos restantes

Levantamento de 2026-12-19, sobre o `main` em `747b44d` (PR #51). Pedido do André: conferir o escopo planejado do projeto, comparar com o que já foi feito e dizer quantos ciclos faltam. **Deploy não é necessidade:** o MATRIX é de uso pessoal e serve para melhorar o processo de desenvolvimento **com** modelos (apps, prompts, agentes que usam LLMs) e **de** modelos (treino, fine-tune, avaliação de pesos).

Documento no Linear: [Escopo do MATRIX e ciclos restantes](https://linear.app/andreatlas/document/escopo-do-matrix-e-ciclos-restantes-dd1112ec74b3).

## Aprovação

**Aprovado pelo André em 2026-12-19, 14h11 (horário de São Paulo): "Aprovo, sem a E1".** Valem os 3 ciclos novos (9, 10 e 11), a lista de "não faremos" e o critério de pronto abaixo. A E1 do Ciclo 8 (AND-104, API com vários processos) foi cancelada.

**Regra do André, 2026-12-19, 14h12:** "O projeto novamente deve rodar completamente local, no meu PC pessoal(macbook pro m5 pro) sem custos". O alvo de todos os ciclos é o MacBook Pro M5 Pro: Apple Silicon, Metal e MLX onde fizer sentido, sem GPU NVIDIA, serviço pago ou nuvem no caminho de uso.

O Ciclo 9 está planejado em [`../2026-12-19-ciclo9/plan.md`](../2026-12-19-ciclo9/plan.md) (Linear P-AND-10). O Ciclo 10 está planejado em [`../2026-12-19-ciclo10/plan.md`](../2026-12-19-ciclo10/plan.md) (Linear P-AND-11). O Ciclo 11 está planejado em [`../2026-12-24-ciclo11/plan.md`](../2026-12-24-ciclo11/plan.md) (Linear P-AND-12).

## Estado final

**Escopo fechado em 2026-12-26.** Cada linha da seção 2 terminou em "Feito" ou "Não faremos", e os seis critérios da seção 4 foram
provados no Mac. A tabela linha por linha, com as provas, está em
[`../2026-12-24-ciclo11/auditoria-final-z1.md`](../2026-12-24-ciclo11/auditoria-final-z1.md). O texto abaixo é o levantamento de 19/12, mantido como estava.

## Resposta curta

- **Faltam 3 ciclos novos (9, 10 e 11)** depois de fechar os Ciclos 7 e 8, que estão em execução. Contando esses dois, são **5 ciclos até o projeto ficar pronto**.
- O escopo original é o blueprint (`docs/blueprint-sota.md`) detalhado nas fatias G0 a G9 do ciclo 2. O MVP (LLMOps) e as fatias G0, G1, G2, G3 e G6 estão feitos. G4, G5, G7 e G8 estão em parte. **G9 quase não foi feita:** o ciclo 2 foi interrompido pelo limite de uso, a reconciliação com o `main` trocou o plano, e as tarefas T56, T57, T58 e T60 nunca voltaram a nenhum plano.
- Os Ciclos 4 a 8 trabalharam quase só em robustez, auditoria e operação. Isso deixou a base firme, mas pouco avançou o escopo de produto.

## 1. Onde está o escopo

| Parte do escopo | Onde está | Data |
|---|---|---|
| Visão e blueprint: 5 camadas e 6 módulos da interface, pilha recomendada | `docs/blueprint-sota.md` | 2026-11-09 |
| MVP (fatia LLMOps) e seus 6 critérios de pronto; o que ficou fora vira "roadmap, cada um é um novo ciclo" | `docs/atlas/2026-11-09-plataforma-mvp/spec.md` (§2 e §6) | 2026-11-09 |
| **Escopo completo:** "Este ciclo entrega todo o resto do blueprint", fatias G0 a G9 com 11 critérios de pronto | `docs/atlas/2026-11-10-plataforma-completa/spec.md` (§1, §2 e §5) e `contracts/g0.md` a `g9.md` | 2026-11-10 |
| Interrupção do ciclo 2 e troca para a reconciliação | `docs/atlas/2026-11-10-plataforma-completa/ledger.md` (cortes por limite de uso, "Reconciliação com o main") | 2026-11-10 a 2026-11-19 |
| Módulos que vieram do `main` em paralelo: MLOps Studio, benchmarks, sandboxes, versionamento de dados | `docs/atlas/2026-11-13-mlops-studio/spec.md`, `docs/atlas/2026-11-13-sota-completion/spec.md`, ADR-014 e ADR-015 | 2026-11-13 e 2026-11-14 |
| Restrição "tudo local, sem custo" e motores reais sobre o Ollama | `docs/atlas/2026-11-27-ciclo-local/plan.md`, ADR-016 | 2026-11-27 |
| Ciclos 4 a 8 (robustez, juiz, operação) | `docs/atlas/2026-12-17-ciclo4/plan.md` a `docs/atlas/2026-12-19-ciclo8/plan.md`; Linear P-AND-5 a P-AND-9 | 2026-12-17 a 2026-12-19 |

No Linear não há documento de visão: os únicos documentos são os planos dos Ciclos 5 a 8. Os projetos P-AND-4 (Ciclo 3) e P-AND-5 (Ciclo 4) ainda aparecem como "In Progress" e P-AND-6 a P-AND-9 como "Planned", embora os Ciclos 3 a 5 estejam fechados no `main`.

## 2. Escopo original contra o `main`

Legenda: **Feito**, **Parcial** (existe, mas não cumpre o que o escopo pede) e **Falta**.

### MVP (LLMOps)
**Feito.** Ingestão OTLP com OpenInference, sessões, traces e spans com waterfall, TTFT e grafo de agentes, Prompt CMS com rótulos, golden datasets com span → item em um clique, matriz de experimentos com tríade RAG, G-Eval e asserções, fila de anotação com regras, par DPO exportado (`/exports/dpo.jsonl`) e avaliação online com alerta. Juiz local real desde o Ciclo 4, calibrado no Ciclo 5, padrão `qwen2.5:7b` (ADR-020).

### Ciclo 2, fatias G0 a G9

| Fatia | Situação | O que falta (com evidência no código) |
|---|---|---|
| G0 usuários, RBAC, artifact store | Feito | — |
| G1 tracking de treino | Feito em grande parte | Telemetria de GPU só por NVML (`sdk/python/src/matrix_sdk/system.py`); no Mac (Apple Silicon) não há GPU medida |
| G2 sweeps | Feito | Grid, random, TPE, ASHA, Hyperband (`sweeps/engine.py`) |
| G3 registry, dados, linhagem | Feito | Adaptador `.dvc` não existe; LakeFS só como `external_uri` (proposta: não faremos) |
| G4 vetores e drift | Parcial | UMAP e HDBSCAN reais, projetor 3D e lacunas de conhecimento estão feitos. **Falta** drift tabular (KS, Wasserstein, KL, χ²), descritores de texto, qualidade de dados e monitores agendados que gerem alerta: `vectors/drift.py` só tem JSD, PSI e centroide sobre embeddings |
| G5 red-teaming | Parcial | Só 5 categorias OWASP (`safety/categories.py`: LLM01, 02, 06, 07, 09). **Falta** jailbreak codificado (Base64, ROT13, leetspeak), crescendo multi-turno, injeção indireta via documento do RAG, BOLA/BFLA via agente, injeção SQL/shell em argumento de ferramenta, viés, toxicidade e "achado → caso de regressão" |
| G6 agentes em sandbox | Feito em grande parte | Inspect AI real com Docker endurecido. **Falta** a transcrição virar trace do MATRIX (`sandboxes/runner.py` não grava spans) |
| G7 benchmarks | Parcial | lm-eval real só em `gsm8k_mini` e adaptador de visão só em `pope_mini` (`benchmarks/catalog.py`, `REAL_ENGINE_FIXTURES`). MMLU-Pro, GPQA, IFEval, BBH, HumanEval, MMMU, DocVQA e os demais rodam só como simulação rotulada. **Avaliar uma versão registrada é simulado:** `POST /mlops/models/{id}/versions/{v}/evaluate` cria benchmark `local_sim` fixo em `gsm8k` com `simulated=True` (`api/mlops.py:1441`) |
| G8 AI Gateway | Parcial | Compatível com OpenAI, SSE, chaves virtuais, fallback, retries, rate limit, orçamento e custo estão feitos. **Falta** o trace automático de cada chamada no MATRIX (o gateway grava só o próprio log, `gateway/router.py:_record_log`), divisão de tráfego A/B, e o cache "semântico" é só normalização de espaços (`gateway/cache.py`) |
| G9 Eval+ e acabamento | Quase toda falta | Inspector multimodal (PDF, áudio, caixas) está feito. **Falta** T56 métricas novas (context recall, context entities recall, noise sensitivity, factual correctness, tool call accuracy, agent goal accuracy, knowledge retention, role adherence, conversation completeness, métrica DAG): `evals/metrics.py` só registra as 12 do MVP. **Falta** T57 dataset sintético, T58 comparação cega par a par e T60 ação de regra `webhook` (`rules.py`: só `annotate`, `add_to_dataset`, `alert`) |

### Blueprint, fora das fatias G
| Item do blueprint | Situação |
|---|---|
| SDK TypeScript | Feito (X1, Ciclo 7) |
| Playground de prompts sobre spans reais, vários modelos lado a lado (módulo 3 e Phoenix) | Parcial: o playground de prompts só renderiza o template, sem chamar modelo (`components/prompts/playground.tsx`); o do gateway chama um modelo por vez |
| Time-travel debugging de grafos (LangSmith) | Falta, e não estava em nenhuma fatia G |
| Fidelidade multimodal, RAG visual (ColPali, ViDoRe) | Falta, e não estava em nenhuma fatia G |
| VLMEvalKit como motor | Trocado por adaptador próprio, com motivo registrado em `benchmarks/vision_engine.py` |
| Kafka, Ray, pgvector, MinIO + LakeFS | Trocados por fila no PostgreSQL (ADR-003), ClickHouse para vetores e RustFS; decisões registradas |

### Feito fora do escopo original
Tudo útil, mas nada disso estava no blueprint: auditorias e backlog MEDIUM/LOW (Ciclos 3 a 6), calibração do juiz com rótulo humano (Ciclo 5), lease da fila e banco sem superusuário (Ciclo 6), majors da web (Ciclo 6), backup e restauração, `/metrics`, teste de carga (Ciclo 7), ingestão OTLP em fila, Prometheus com alertas e API com vários processos (Ciclo 8). Parte disso (carga, vários processos, Prometheus) é preparo de produção, que o uso pessoal não pede.

## 3. Ciclos restantes

A ordem segue o uso pessoal: primeiro o laço de desenvolvimento **de** modelos, que hoje termina numa avaliação simulada; depois o laço **com** modelos; por último o que completa o blueprint. Cada ciclo segue as regras atuais: tudo local e sem custo, fase por branch e PR, mescla com CI verde, trabalho só do Mac por card, auditoria final.

### Antes: fechar os Ciclos 7 e 8 (em execução)
Ciclo 7: R1, W1, V1 no Mac e Z1. Ciclo 8: J1, K1, V1 no Mac e Z1. A **E1 (API com vários processos)** saiu do Ciclo 8 por decisão do André em 2026-12-19.

### Ciclo 9: laço de desenvolvimento de modelos
Fecha G7 e o resto de G1 e G3 para o caso "treinei um modelo, ele é melhor?".
1. **Servir uma versão registrada no Ollama local.** Importar GGUF ou adaptador LoRA de uma versão do registry (Modelfile com `ADAPTER`), por comando do operador; o alias (`@champion`) vira um modelo que o gateway e os experimentos chamam. Pede ADR, porque hoje o egress local bloqueia `create` do Ollama de propósito.
2. **Avaliar a versão de verdade.** `.../versions/{v}/evaluate` roda experimento com o juiz sobre um golden dataset e benchmark real contra o modelo servido; resultado ligado à versão e à linhagem, `simulated=false`.
3. **Benchmarks reais além de `gsm8k_mini`.** Fixtures locais de IFEval, MMLU-Pro (subconjunto), BBH e HumanEval (código no sandbox). Baixar datasets oficiais do Hugging Face uma vez é decisão do André (exceção de egress); a alternativa sem decisão são fixtures próprias versionadas.
4. **Leaderboard base × fine-tune** por tarefa e métrica, com a linhagem dataset → run → versão → benchmark.
5. **Telemetria no Mac:** GPU e memória unificada do Apple Silicon no `sys/*` do SDK. Opcional, fora do escopo original: callback do MLX-LM, se o André treina com ele.
6. V no Mac (um fine-tune LoRA pequeno de ponta a ponta) e Z1.

### Ciclo 10: avaliação completa e laço com modelos
Fecha G9 e o resto de G6 e G8.
1. **Trace automático das chamadas do gateway** (com TTFT e custo), para que todo app pessoal que passe pelo gateway apareça no inspector.
2. **Métricas novas** da T56: RAG (context recall, context entities recall, noise sensitivity, factual correctness), agente (tool call accuracy, agent goal accuracy), conversa (knowledge retention, role adherence, conversation completeness) e a métrica DAG determinística, todas com proveniência do juiz e entrada no conjunto de calibração.
3. **Dataset sintético** com evoluções (raciocínio, multi-contexto, condicional) gerado pelo juiz local.
4. **Comparação cega par a par** entre dois experimentos (API e web).
5. **Playground de prompts que chama modelos** lado a lado a partir de um span real.
6. **Transcrição do sandbox como trace** e ação de regra `webhook` assinada.
7. V no Mac e Z1.

### Ciclo 11: drift, red-team e gateway, e fechamento do escopo
Fecha G4, G5 e G8.
1. **Drift completo:** tabular (KS, PSI, Wasserstein, KL, χ²), texto (comprimento, tokens, OOV, legibilidade, regex proibida), qualidade de dados, e monitores agendados que geram alerta pelas regras.
2. **Red-team completo:** as categorias e técnicas que faltam (lista no item G5 acima) e "achado → caso de regressão".
3. **Gateway:** divisão de tráfego A/B entre rotas e cache semântico por embedding local.
4. **Roteiro do escopo** (`scripts/verify_scope.py` ou `make verify-scope`) que percorre o critério de pronto abaixo, V no Mac e Z1.

Ordem de corte se o André quiser menos: o Ciclo 11 é o que menos pesa no uso pessoal. Dele, o drift tabular e o red-team ampliado podem virar "não faremos" sem prejudicar os dois laços.

### Proposta de "não faremos" (decisão do André)
Deploy e produção; time-travel debugging; RAG visual (ColPali, ViDoRe) e fidelidade multimodal; VLMEvalKit como dependência; adaptador `.dvc`; telemetria NVML de GPU real (não há GPU); Kafka, Ray e pgvector.

## 4. Critério de pronto do projeto

O MATRIX fica pronto quando tudo isto vale ao mesmo tempo:

1. **Escopo fechado.** Cada linha da seção 2 está "Feito" ou "Não faremos" com o motivo aceito pelo André.
2. **Nada simulado no caminho normal.** Com o compose e o Ollama no Mac, nenhum resultado aparece com `simulated=true` fora do modo demo rotulado: avaliação de versão, benchmarks marcados como reais, red-team, drift e métricas.
3. **Laço de modelos de ponta a ponta no Mac:** fine-tune LoRA pequeno → run com curvas e telemetria → versão registrada → servida no Ollama → experimento com juiz e benchmark real → comparação com o modelo base → promoção a `@champion` → o gateway passa a usar o `@champion`.
4. **Laço com modelos de ponta a ponta no Mac:** app instrumentado (ou chamada pelo gateway) → trace → span vira caso → playground compara dois modelos → experimento com as métricas novas → comparação cega → regra manda trace ruim para a fila → correção vira caso de regressão e par DPO.
5. **Prova automática:** `make verify-local` e o roteiro do escopo terminam em OK no Mac, o CI fica verde e a auditoria final não deixa CRITICAL nem HIGH abertos.
6. **Sem deploy e sem custo, tudo no MacBook Pro M5 Pro do André:** modelos no Ollama nativo (Metal), fine-tune pelo MLX-LM, nenhum serviço pago nem nuvem no caminho de uso. O CI no GitHub (repositório público, sem custo) continua como ferramenta de desenvolvimento, não de uso.

Depois disso, o trabalho vira manutenção sob demanda (atualização de dependências, correções), sem ciclos novos.
