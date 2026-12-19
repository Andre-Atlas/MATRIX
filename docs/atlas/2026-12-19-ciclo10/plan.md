# Ciclo 10 — Avaliação completa e laço com modelos no Mac

`ATLAS · feature · arquitetura, dados, auditoria, design · standard → plano, execução por tarefas, revisão, auditoria final · lanes: arquitetura, auditoria, design`

## Contexto
Segundo dos três ciclos que o André aprovou em 2026-12-19 no documento [Escopo do MATRIX e ciclos restantes](../2026-12-19-escopo/escopo-e-ciclos-restantes.md) ("Aprovo, sem a E1"). Regra dele do mesmo dia: **o projeto roda completamente local, no MacBook Pro M5 Pro dele, sem custos.** Modelos no Ollama nativo com Metal (padrão no Mac desde a M0 do Ciclo 9, PR #63), juiz `qwen2.5:7b`, embeddings `all-minilm`; nada pago e nada de nuvem no caminho de uso.

Este ciclo fecha a G9 e o resto da G6 e da G8, que é o laço de desenvolvimento **com** modelos (apps, prompts e agentes que usam LLMs). Hoje esse laço tem buracos:

1. **O gateway não gera trace.** Grava só o próprio log (`server/src/matrix_server/gateway/router.py`, `_record_log`); um app pessoal que chama o gateway não aparece no inspector.
2. **Só existem as 12 métricas do MVP** (`server/src/matrix_server/evals/metrics.py`). A T56 do contrato G9 (`docs/atlas/2026-11-10-plataforma-completa/contracts/g9.md`) nunca voltou a nenhum plano: faltam as métricas de RAG, de agente, de conversa e a `dag` determinística.
3. **Não há dataset sintético** (T57) **nem comparação cega par a par** (T58).
4. **O playground de prompts não chama modelo** (`apps/web/src/components/prompts/playground.tsx` só renderiza o template); o do gateway chama um modelo por vez.
5. **A transcrição do sandbox não vira trace** (`server/src/matrix_server/sandboxes/runner.py` grava só `SandboxTaskTranscript`).
6. **As regras não têm a ação `webhook`** (T60; `server/src/matrix_server/rules.py`: só `annotate`, `add_to_dataset` e `alert`).

**Regras que continuam valendo:** tudo local e sem custo; cada fase num branch próprio com PR, e quem executa acompanha o CI direto no GitHub e mescla no minuto em que fica verde; aprovações em lote no fim; trabalho que só o Mac faz vai para a sessão do Mac por card assim que estiver pronto. Este ciclo começa enquanto o Ciclo 9 termina (regra do André de 2026-12-19, 13h44); o limite de 5 threads ao mesmo tempo vale para os dois ciclos juntos.

**Migrações:** a S1 do Ciclo 9 usa a 0017 (PR #65). Cada fase deste ciclo que precisar de schema entrega fragmento em `server/migrations/fragments/` e pega a próxima revisão livre depois de rebasear no `main` (0018 se a A1 do Ciclo 9 não a tiver usado), como no Ciclo 8.

## Decisões de arquitetura
1. **Tudo que chama modelo usa o Ollama local.** Juiz das métricas novas, gerador do dataset sintético e playground usam o `qwen2.5:7b` e os demais modelos do Ollama nativo; o provedor `fake` determinístico e rotulado existe só para teste. Os provedores pagos (`openai`, `anthropic`) continuam no código, mas ficam fora do caminho normal e de todo teste de pronto.
2. **Métricas novas em módulos próprios** (`evals/metrics_rag.py` na N1, `evals/metrics_agent.py` na N2), registradas pelo `register_metric` que já existe, para as duas fases andarem em paralelo. Toda métrica com juiz grava a proveniência e entra no conjunto de calibração.
3. **O nó `code` da `dag` roda no sandbox endurecido** da G6, nunca no processo do servidor.
4. **Traces gravados pelo próprio servidor** (gateway, sandbox) entram pelo mesmo span store da ingestão OTLP, de forma best-effort e fora do caminho da resposta: falha ao gravar nunca derruba nem atrasa a chamada.
5. **Webhook só para destino local por padrão.** O envio passa pelo `egress_client` com a regra atual (loopback e rede privada); os templates `slack` e `pagerduty` montam o formato, mas mandar para fora do Mac é decisão do André (lista de aprovações).
6. **A comparação cega nunca revela o lado antes de concluir,** nem na API nem na web; o mapeamento X/Y fica só no servidor.

## Tarefas
| # | Tarefa | Onde roda | Conflita com o Ciclo 9? | Lane | Nível | Modelo/esforço |
|---|---|---|---|---|---|---|
| N1 | Métricas de RAG: `context_recall`, `context_entities_recall`, `noise_sensitivity`, `factual_correctness` | Nuvem; rodada real no Mac na V1 | Não (só `evals/`; rebasear se a A1 mexer antes) | `[core]` | C3 | sonnet/medium |
| N2 | Métricas de agente e conversa (`tool_call_accuracy`, `agent_goal_accuracy`, `knowledge_retention`, `role_adherence`, `conversation_completeness`) e `dag`; campos novos no `EvalCase` e nos itens de dataset | Nuvem | Não (`evals/`, datasets; rebasear na A1 se ela mexer no runner) | `[core]` | C4 | opus/medium + database-reviewer |
| D1 | Dataset sintético com evoluções e crítica, gerado pelo `qwen2.5:7b` local | Nuvem; geração real no Mac na V1 | Não | `[core]` | C4 | opus/medium |
| C1 | Comparação cega par a par entre dois experimentos (API, estatísticas, SDKs) | Nuvem | Não (rebasear se a A1 mexer na API de experimentos) | `[data]` | C4 | opus/medium + database-reviewer |
| P1 | Playground que chama até 4 modelos locais lado a lado a partir de um span (API) | Nuvem; prova no Mac na V1 | Não muda o roteador; usa `@alias` quando a G1 estiver no `main` | `[core]` | C3 | sonnet/medium |
| I1 | Transcrição do sandbox (Inspect) gravada como trace | Nuvem; execução real no Mac na V1 | Não | `[core]` | C3 | sonnet/medium |
| U1 | Ação de regra `webhook` assinada (HMAC, retries, entregas), destino local por padrão | Nuvem | Não | `[arch]` | C3 | sonnet/medium + segurança + database-reviewer |
| X1 | Trace automático de cada chamada do gateway (TTFT, tokens, custo, `traceparent`, redação) | Nuvem; prova no Mac na V1 | **Sim** (roteador do gateway, como a G1): depois da G1 | `[arch]` | C4 | opus/medium |
| W1 | Web: comparação cega (votação com atalhos) e playground lado a lado | Nuvem | **Sim** (`apps/web/`, como a L1): depois da L1 | `[design]` | C3 | sonnet/medium + design-director + a11y |
| W2 | Web: detalhes das métricas novas, job sintético, webhook nas regras, link sandbox → trace | Nuvem | Depois da W1 (mesmo diretório) | `[design]` | C3 | sonnet/medium + design-director + a11y |
| V1 | Laço com modelos de ponta a ponta no MacBook Pro M5 Pro (item 4 do critério de pronto do escopo) | **Só Mac** | — | `[core]` | C3 | sonnet/medium |
| Z1 | Auditoria final, relatório e PR; triagem do backlog do Z1 do Ciclo 9 | Nuvem | Depois do Z1 do Ciclo 9 | `[audit]` | C5 | opus/high |

## Critério de pronto
- **N1:** testes com o juiz falso cobrem cada métrica; sem `expected` ou sem `contexts` o resultado é "não avaliado", nunca nota inventada; teste ao vivo marcado `engines`.
- **N2:** testes com o juiz falso para cada métrica; a `dag` dá o mesmo resultado em duas rodadas; nó `code` sem sandbox dá erro claro; migração (se houver) sobe e desce em SQLite e PG; database-reviewer sem HIGH.
- **D1:** com o provedor falso, cada evolução, a crítica e os descartes estão cobertos; mesmo `seed` dá o mesmo dataset; a API devolve a estimativa de chamadas antes de começar; isolamento por projeto e papéis.
- **C1:** ordem aleatória com semente, nada vaza o lado antes de concluir, estatísticas (Wilson, teste do sinal) contra valores conhecidos, isolamento; migração sobe e desce; database-reviewer sem HIGH.
- **P1:** dois modelos falsos pelo gateway, span de origem ligado, erro de um modelo não derruba os outros; teste ao vivo marcado `engines`.
- **I1:** transcrição gravada de exemplo gera a árvore de spans esperada; falha ao gravar não derruba a execução.
- **U1:** receptor local falso confere a assinatura, retries e falha final registrada; destino público recusado pelo egress; segredo nunca gravado nem logado; segurança e database-reviewer sem HIGH.
- **X1:** chat, streaming com TTFT, erro de provedor, `traceparent`, chave com trace desligado e redação testados; teste de carga do Ciclo 7 sem piora relevante de latência.
- **W1 e W2:** Vitest, Playwright e axe (incluindo `moderate`) verdes; a tela de votação não mostra o lado; campo ausente aparece como "—".
- **V1:** saída de cada passo no relatório do ciclo; tudo no Metal, sem nuvem e sem custo.
- **Z1:** zero CRITICAL e HIGH abertos, relatório em `docs/atlas/2026-12-19-ciclo10/`, backlog com destino.
- Em todas: CI verde e PR mesclado no minuto em que fica verde.

## Ordem
1. **Já, sem conflito com o Ciclo 9 (nas vagas do limite de 5 threads):** N1, C1 e D1 primeiro (o núcleo do laço), depois N2, P1, I1 e U1.
2. X1 depois da G1 do Ciclo 9 (AND-114).
3. W1 depois da L1 do Ciclo 9 (AND-115), da C1 e da P1.
4. W2 depois da W1; pode entrar em partes conforme N1, N2, D1, U1 e I1 chegam ao `main`.
5. V1 no Mac por card, em partes, assim que as fases de que cada parte depende estiverem no `main` (X1 e P1 primeiro, para o começo do laço).
6. Z1 depois de todas e do Z1 do Ciclo 9.

| Tarefa | Bloqueada por |
|---|---|
| N1, N2, D1, C1, P1, I1, U1 | — |
| X1 | G1 do Ciclo 9 (AND-114) |
| W1 | L1 do Ciclo 9 (AND-115), C1, P1 |
| W2 | W1, N1, N2, D1, U1, I1 |
| V1 | todas as fases de nuvem, em partes |
| Z1 | todas as outras; Z1 do Ciclo 9 (AND-117) |

## Riscos
- **Tempo do juiz local:** o `qwen2.5:7b` faz cerca de 0,4 req/s no Mac (Ciclo 8). Métricas com várias chamadas por caso e o dataset sintético com crítica ficam lentos: `num_samples` padrão pequeno, estimativa antes de começar, e a V1 mede.
- **Memória do Mac:** juiz `qwen2.5:7b` e modelo candidato carregados juntos no playground e na comparação; a V1 mede e registra, e o playground serializa as chamadas quando o Ollama só aguenta uma.
- **Volume de traces do gateway** no ClickHouse: a retenção atual vale; a X1 não grava conteúdo quando a chave pede redação.
- **Métricas de conversa dependem das convenções de mensagens dos spans:** a N2 documenta quais atributos lê e marca "não avaliado" quando faltam.
- **Ordem de corte:** W2, depois I1, depois U1. N1, N2, C1, D1, P1, X1 e W1 são o laço e ficam.

## Fora deste ciclo
- `multimodal_faithfulness` do contrato G9: depende de RAG visual, que está em "não faremos".
- Condições compostas (`AND/OR`), `cooldown_minutes` e agrupamento de alertas nas regras: estão no contrato G9, mas não no escopo aprovado. Ficam fora salvo decisão do André (lista abaixo).
- Divisão de tráfego A/B e cache semântico do gateway: Ciclo 11.

## Lista de aprovações em lote (não bloqueia o ciclo)
- **Webhook para fora do Mac** (Slack ou PagerDuty): exige exceção de egress para esses hosts e usa serviço externo. O padrão do ciclo é só receptor local.
- **Condições compostas, cooldown e agrupamento nas regras:** incluir no Ciclo 11 ou deixar em "não faremos".

Nenhum download novo é preciso: `qwen2.5:7b` e `all-minilm` já vêm no `make llm-pull`.

## Notas para o Ciclo 11 (mesma regra: só o Mac, sem custo)
- Cache semântico e drift com embeddings do `all-minilm` no Ollama nativo; alvos do red-team só locais (gateway e modelos do Ollama); nada de serviço externo de moderação.
- O trace do gateway (X1) é a base da divisão A/B: cada braço aparece no inspector e pode ser comparado com as métricas e a comparação cega deste ciclo.

## Linear
Projeto **MATRIX · Ciclo 10 — avaliação completa e laço com modelos no Mac** (P-AND-11).

| Tarefa | Issue |
|---|---|
| N1 | AND-118 |
| N2 | AND-119 |
| D1 | AND-120 |
| C1 | AND-121 |
| P1 | AND-122 |
| I1 | AND-123 |
| U1 | AND-124 |
| X1 | AND-125 |
| W1 | AND-126 |
| W2 | AND-127 |
| V1 | AND-128 |
| Z1 | AND-129 |
