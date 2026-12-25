# V1 no Mac · conferências do Ciclo 10 (AND-128)

Máquina: MacBook M5 Pro 24 GB, Ollama nativo (Metal), compose com PostgreSQL e ClickHouse, juiz `qwen2.5:7b`.
Dados brutos em [`dados-ciclo10/`](dados-ciclo10/); o script é `scripts/verify_ciclo10_mac.py` (um projeto próprio por
rodada, só pela API) e as telas foram conferidas com Playwright no navegador. Tudo local, nenhum dataset oficial baixado.

## N1 · métricas de RAG (AND-118)
Experimento `c10-rag` (6 casos em português, `expected_output` e `context`), juiz `qwen2.5:7b`, as 4 métricas.
**Todas devolveram valor, nenhuma `not_evaluated`.** Tempo: 40 a 50 s por experimento de 6 casos (geração + 4 métricas),
**7 a 8 s por caso**. Médias: `context_recall` 0,42, `context_entities_recall` 0,92, `noise_sensitivity` 0,00,
`factual_correctness` 0,61 a 0,72 (varia entre rodadas: o juiz de 7b não é determinístico).
`context_recall` 0,42 é baixo para casos em que o contexto traz a resposta: o juiz de 7b é severo ao verificar as
afirmações de referência (coerente com o Spearman 0,41 da calibração abaixo).

**N1.4 (regressão):** com a mesma etiqueta de variante nos dois experimentos (as células só se comparam por item e
variante), `qwen2.5:0.5b` contra a linha de base `qwen2.5:7b` deu **3 regressões de `factual_correctness`** (0,61 → 0,17),
nenhuma incomparável. A `noise_sensitivity` ficou em 0,00 nos dois modelos, então **o sentido "menor é melhor" não pôde
ser visto com dado real**: ele continua coberto só pelos testes automáticos (uma rodada anterior, com variantes de
etiquetas diferentes, não comparou nada, e por isso o script agora usa a mesma etiqueta). Pendente: um dataset com
contextos ruidosos que faça o juiz marcar afirmações erradas apoiadas em contexto irrelevante.

## Calibração do conjunto v3 (`scripts/judge_calibrate_local.py`, `qwen2.5:7b`)
| Métrica | pares | Spearman | kappa | MAE | ms/caso |
|---|---:|---:|---:|---:|---:|
| faithfulness | 23 | 0,817 | 0,749 | 0,167 | 2095 |
| answer_relevancy | 24 | 0,478 | 0,299 | 0,308 | 981 |
| context_precision | 24 | 0,706 | 0,448 | 0,118 | 1200 |
| g_eval | 24 | 0,912 | 0,915 | 0,115 | 2490 |
| **context_recall** | 28 | 0,405 | 0,296 | 0,315 | 1813 |
| **factual_correctness** | 27 | 0,365 | 0,174 | 0,442 | 3708 |
| **noise_sensitivity** | 27 | 0,258 | 0,271 | 0,210 | 4024 |
| agent_goal_accuracy | 25 | 0,355 | 0,224 | 0,400 | 745 |
| knowledge_retention | 23 | 0,298 | 0,067 | 0,649 | 1802 |
| role_adherence | 25 | 0,377 | 0,106 | 0,640 | 1295 |
| conversation_completeness | 20 | 0,620 | 0,380 | 0,383 | 2363 |

As três métricas de RAG julgadas (negrito) ficam entre 0,26 e 0,41 de Spearman: **o 7b não discrimina bem essas três**;
`faithfulness` e `g_eval` são confiáveis. Os rótulos de RAG da v3 foram escritos pelo Claude e **continuam esperando a
revisão do André**: o JSON (`calibracao-v3-qwen2.5-7b.json`) não traz o campo `unreviewed_metrics`, então esse aviso
não sai do script local. Ficou como pendência.

## X1 · trace automático do gateway
Gateway em PostgreSQL + ClickHouse do compose, `uv run python scripts/load_gateway_otlp.py --concurrency 1,16 --duration 15`,
sem trace (`MATRIX_GATEWAY_TRACE=false`) contra com trace (`true`). Provedor mock, req/s; p50 e p99 em ms (sem / com):

| Cenário | Conc. | Req/s sem | Req/s com | p50 | p99 |
|---|---:|---:|---:|---:|---:|
| chat-miss | 1 | 169,3 | 209,5 | 6,09 / 4,45 | 8,57 / 9,67 |
| chat-miss | 16 | 500,9 | 465,1 | 28,53 / 30,92 | 79,91 / 84,87 |
| chat-hit | 1 | 172,5 | 206,3 | 5,97 / 4,53 | 8,57 / 9,25 |
| chat-hit | 16 | 519,2 | 467,3 | 27,24 / 30,59 | 79,73 / 89,89 |
| stream | 1 | 172,1 | 180,3 | 5,88 / 5,11 | 9,35 / 13,41 |
| stream | 16 | 476,1 | 437,3 | 30,03 / 32,76 | 83,61 / 93,91 |

Com 16 clientes o trace custa 7 a 10 % de vazão e 3 a 4 ms de p50 (a thread do trace compete pela CPU do mesmo
processo); com 1 cliente a diferença fica dentro do ruído. Sem erros. Com Ollama (`--provider ollama --model local`,
concorrência 1 e 4): chat-miss 3,5/3,6 req/s e stream 3,7/3,5 req/s (sem/com), p50 217 a 1080 ms, TTFB p50 31 ms a 1 cliente.
O custo do trace some diante do modelo. **`matrix_gateway_trace_spans_total{outcome="dropped"}`: zero** (33 509 `written`
na rodada mock, 10 525 na do Ollama; o script agora lê esse contador do `/metrics` com `MATRIX_METRICS_TOKEN`).

**`trace_mode` por chave** (PATCH com sessão admin, chave virtual, Ollama): `full` gravou o span com o conteúdo da chamada
visível no inspector; `metadata` gravou o span **sem** o conteúdo; `off` não gravou span novo.

## D1 · dataset sintético com texto próprio (AND-120)
Texto: `docs/drift.md` (4 500 caracteres), gerador `qwen2.5:7b`, 4 evoluções, 10 pares. `dry_run`: 21 chamadas, **52,5 s esperados**
(0,4 req/s). Real: **30 a 45 s** (mais rápido que a estimativa). Descartes (`discarded_by_reason`): `duplicate` 1 e 7 em duas rodadas.
Pares guardados: legíveis e ancorados no texto, mas **misturam idiomas** (texto em português, parte das perguntas em inglês)
e um par tem resposta inventada (`/drift/monitors/new` como resposta de "qual endpoint", que é uma rota da tela, não da API).

## P1 / W1 · playground e comparação cega
* **API**: `qwen2.5:7b` e `matrix/<modelo>@champion`: 7b 1,45 a 1,56 s, TTFT 112 ms, 41+78/87 tokens; champion (modelo pequeno)
  112 a 165 ms, TTFT 22 a 25 ms. `served` traz modelo, versão, alias e digest. Salvar como caso: ok.
* **Memória** (rodada anterior): juiz 7b 5,6 GB e candidato carregados juntos, 100 % GPU. Um modelo por vez (padrão) é o certo.
* **Tela, a partir de um span real do gateway** ("Open in playground"): champion e 7b lado a lado, latência, TTFT, tokens
  e saída; **Save as case** abre o diálogo, o item foi salvo **ligado ao span** (`source_trace_id` e `source_span_id`). Captura `real-playground-span.png`.
* **Quatro modelos frios** (tudo descarregado com `ollama stop`): 7,3 s no total, **nenhum estourou os 70 s**.
  `moondream` falhou com "the provider returned an empty answer": é um modelo de visão, sem imagem não responde texto (esperado; vale o aviso na tela).
* **Comparação cega pela tela**: criada em `/blind-comparisons`, 6 pares votados com ←, → e ↓. Nada na tela revelou a variante
  durante a votação; o resultado (A 2, B 3, empates 1, IC 12–77 %, p = 1,0) só apareceu ao concluir. O par comparado foi
  7b contra o 7b rejulgado, então "sem preferência" é o resultado correto. A rodada 0,5b × 7b (6 pares, p = 0,03125) vem da V1 anterior.

## W2 · telas
1. Experimento real com N1 e N2: as 4 linhas de métrica aparecem por caso, com afirmações e entidades (`/experiments/<id>`). ok.
2. "Judge again": o experimento rejulgado traz **"Judged again from"** com link para o original. ok.
3. Dataset sintético em `/datasets/synthetic`: lista com 10 / 10 mantidos e descartados, tempo real abaixo da estimativa. ok.
4. **Sandbox → trace**: execução real com container Docker (`runner_backend: docker`, `python:3.12-slim`), transcrição com
   `trace_id`, link "Open in the trace inspector" abre o trace `sandbox.sample` com 3 spans. ok. Achado: a tela de inspeção
   mostra "No transcript steps recorded yet" para essa execução Docker (os passos aparecem só no trace) e o worker do
   **compose não tem Docker**: com os dois workers no ar o job pode cair no do compose e falhar com `Docker daemon is not
   available`; foi preciso parar o worker do compose e dar `DOCKER_HOST` ao do host (Docker Desktop do Mac não usa `/var/run/docker.sock`).
5. **Webhook pela tela** (receptor de `docs/rule-webhooks.md` na porta 9099, segredo local em `deploy/.env`): regra criada em
   `/annotations` (faithfulness < 0,7). Score 0,4 num trace: **entrega 204 na 1ª tentativa**, corpo assinado confere.
   Com o receptor parado: **5 tentativas** em 2, 4, 8 e 16 s (`egress:connection_error`) e status `failed`.
   Achado: com um worker no host e outro no compose, a entrega pode cair no worker sem o segredo e sai `secret_unset` (sem nova tentativa, como documentado).

## Nota
`qwen2.5:1.5b` é recusado em experimentos (fora da lista aprovada); a rodada pequena usou `qwen2.5:0.5b`, que passa.
