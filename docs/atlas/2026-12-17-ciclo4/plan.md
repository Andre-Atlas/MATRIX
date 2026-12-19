# Ciclo 4 — Avaliação real local, robustez do servidor, validação de ponta a ponta e métricas reais

`ATLAS · feature+fix · arquitetura, auditoria, design, dados · large → spec+plano (G1), execução por tarefas, revisão, auditoria final, G2 · lanes: arquitetura, auditoria, design`

## Contexto
O ciclo 3 (PR #3, `feat/ciclo3-antigravity`, CI verde em `815c252`) colocou os motores reais para rodar sobre o Ollama: lm-eval, VLMEvalKit, Inspect AI, UMAP/HDBSCAN e safety. Ficaram quatro frentes, todas escolhidas pelo usuário para este ciclo:

1. **Avaliação ainda heurística.** As métricas de LLM-como-juiz (fidelidade, relevância da resposta, precisão de contexto e G-Eval), usadas nos experimentos (`evals/runner.py:build_eval_deps`) e nas avaliações online (`workers/online_handlers.py:build_deps`), caem no `HeuristicJudge` e no `HashingEmbedder` por padrão. O registro de provedores (`evals/providers.py:376`) só tem `openai`, `anthropic` e `fake`. Os dois primeiros são pagos, e o `openai` apontado ao Ollama não passa pela exceção de egress local do ADR-016. Fora de `openai`, o embedder é sempre o de hash.
2. **Backlog da auditoria do servidor:** 33 MEDIUM e 30 LOW em [audit-servidor.md](../2026-11-27-ciclo-local/audit-servidor.md), incluindo o resíduo do R-1.
3. **Validação local nunca feita por inteiro:** `make verify-local` e o job `engines` não rodaram. Os testes do servidor pulam 719 casos sem PostgreSQL, ClickHouse, S3 e Docker. No Mac, `test_integrations.py` do SDK dá segfault no LightGBM e no XGBoost.
4. **Métricas sintéticas na interface:** o servidor não envia p50, p99 nem disponibilidade por provedor. A tela do gateway mostra `Cache: <15ms` fixo. O projetor de vetores é 2D, e o blueprint pede 3D.

**Restrições que continuam valendo:** tudo local, sem custo de deploy, nuvem ou API paga. Não abrir PR nem mexer no `main` sem o usuário pedir. Commit por caminho. Neste ciclo **o Claude faz tudo**, sem o Antigravity. Subagentes rodam em módulos disjuntos, 2 ou 3 por vez.

## Pré-requisito
Q0: o PR #3 é mesclado pelo usuário (Gate 2 do ciclo 3). Depois disso, com o OK do usuário, o branch `feat/ciclo4` sai do `main`. Nada deste plano começa antes.

## Decisões de arquitetura (ADR-018, a escrever em E1)
1. **Juiz local por padrão quando houver servidor local.** O provedor `ollama` entra no registro de `evals/providers.py` e usa `egress.local_model_client(purpose="model")`, com os mesmos hosts de `MATRIX_LOCAL_MODEL_ENDPOINTS`. Há também um `OllamaEmbedder` (finalidade `embedding`), que reaproveita o cliente dos vetores. Com `MATRIX_LOCAL_MODEL_ENDPOINTS` definido e sem `MATRIX_JUDGE_PROVIDER`, o padrão passa a ser `ollama`, e não mais a heurística.
2. **Modelo do juiz:** `qwen2.5:1.5b`, novo no `make llm-pull`. O `0.5b` não segue JSON estrito de forma confiável. O juiz pede `format: "json"` ao Ollama, tenta uma vez de novo quando o JSON não parseia e, se falhar outra vez, marca a métrica como `not_evaluated` com o motivo. Nunca há nota inventada.
3. **Proveniência em todo resultado:** `judge_kind` (`llm`/`heuristic`), `judge_model` e `simulated`. Resultados heurísticos são sempre `simulated=true` e entram na web com o selo de simulado. Médias nunca misturam nota real com nota simulada (o mesmo princípio de F-7).
4. **Métricas do gateway calculadas no servidor:** p50, p99, taxa de erro e disponibilidade por provedor, sobre a janela de logs, agregadas com cache curto (fecha também o R-7). Campo ausente aparece como "—" na web, nunca com fallback.
5. **Projetor 3D:** `echarts-gl`, que estende o ECharts já usado e evita uma terceira pilha gráfica (three.js ou deck.gl). É dependência externa nova e fica para aprovação no Gate 1. O 2D continua como padrão em telas pequenas e como alternativa acessível.

## Tarefas
| # | Tarefa | Lane | Nível | Modelo/esforço |
|---|---|---|---|---|
| **A · Avaliação real local** |||||
| E1 | ADR-018. Provedor `ollama` e `OllamaEmbedder` no `evals` pelo egress local; padrão `ollama` quando há endpoint local; `qwen2.5:1.5b` no `make llm-pull`; `format: json`, uma retentativa e `not_evaluated`. Testes de SSRF e de egress | `[arch]` | C4 | opus/medium + segurança |
| E2 | Experimentos e avaliações online com juiz real de ponta a ponta: proveniência (`judge_kind`, `judge_model`, `simulated`), médias sem mistura, timeouts e cancelamento no worker. `FakeOllama` que degrada (JSON inválido, vazio, lento) e teste live marcado `engines` | `[core]` | C3 | sonnet/medium |
| E3 | Web e SDK: selo do juiz (real ou heurístico, com o modelo) nos experimentos, nas avaliações online e na tríade RAG; decomposição por sentença da fidelidade quando o juiz real a fornece | `[design]` | C3 | sonnet/medium + design-director |
| **B · Robustez do servidor** |||||
| R1 | Filas e justiça: resíduo do R-1 (fila do limitador com prazo e 429, cota por projeto, embeddings de vetores no mesmo limitador), S-2 (cota de jobs por projeto) e P-7 (worker com N vagas, reaper e webhooks fora da fila de jobs longos) | `[arch]` | C4 | opus/medium |
| R2 | Falhas silenciosas: F-2 (resíduo), F-4, F-5, F-7, F-8, F-9, F-10, F-12; LOW F-1 (resíduo), F-13 a F-17 | `[core]` | C3 | sonnet/medium |
| R3 | Segurança e cotas: S-1 (corrida de 3 scans), S-3 (cota de manifestos), S-4 (cache e audit de `/vectors`), P-3, P-4; LOW S-5 a S-8 | `[core]` | C3 | sonnet/medium + segurança |
| R4 | Dados e migração 0011: F-11 (linhas antigas `http`/`vllm`), P-6 (caminho multibyte no btree), P-9 (retenção de `jobs`), P-10 (0010 linha a linha), R-2, R-3, R-6, T-8 | `[data]` | C4 | opus/medium + database-reviewer |
| R5 | Testes que faltam: T-5 a T-7 e T-9 a T-14 (fakes que degradam, reserva de orçamento, limites concorrentes, perda de lease, `inspect_entry`, motivos de skip) | `[core]` | C3 | sonnet/medium |
| **C · Validação local de ponta a ponta** |||||
| V1 | Prontidão e operação: P-5 (`/health` com prontidão e healthcheck do worker), P-8 (`stop_grace_period`), P-12 a P-15 e R-4/R-5 (CPU no event loop) | `[arch]` | C3 | sonnet/medium |
| V2 | `make verify-local` executado de verdade no Mac: PostgreSQL, ClickHouse, RustFS, Docker e Ollama, `check_skips --strict-local` verde, Alembic em banco novo, `make demo` e Playwright em modo real (não mock). Corrigir o que quebrar e documentar em `docs/local.md` | `[core]` | C3 | sonnet/medium |
| V3 | Segfault do LightGBM e do XGBoost no macOS com Python 3.14 (suspeita: dois `libomp` carregados). Reproduzir isolado, corrigir ou contornar e registrar a causa | `[core]` | C3 | sonnet/medium |
| **D · Telas e métricas reais** |||||
| M1 | Servidor: p50, p99, taxa de erro, disponibilidade e latência do cache por provedor (ADR-018 §4), agregação com cache (R-7) e contrato atualizado | `[core]` | C3 | sonnet/medium |
| M2 | Web: gateway com métricas reais e sem textos fixos; projetor UMAP 3D com `echarts-gl` (se aprovado) e alternativa 2D; revisão dos MEDIUM de web e SDK que a auditoria do ciclo 3 contou sem detalhar | `[design]` | C4 | opus/medium + design-director + a11y |
| **Fechamento** |||||
| Z1 | Auditoria final (lane auditoria, `audit-lead`), verificação local completa, relatório e PR (Gate 2) | `[audit]` | C5 | opus/high |

## Ordem
1. Q0, depois E1 (base da frente A e revisão de segurança) em paralelo com V3 e R5.
2. E2 ∥ R1 ∥ R4: módulos disjuntos (evals/worker de avaliação; gateway/fila; migrações).
3. R2 ∥ R3 ∥ M1.
4. E3 ∥ M2 (web, depois das APIs de E2 e M1).
5. V1, depois V2, que valida tudo junto na máquina local.
6. Z1.

Migrações só pela `0011` (R4 é dono). Quem tocar o schema fora de R4 entrega fragmento em `server/migrations/fragments/`.

## Verificação
- Suíte do servidor com PostgreSQL, ClickHouse, RustFS, Docker e Ollama, sem skips fora da lista permitida (`check_skips --strict-local`).
- Experimento real: um golden dataset pequeno avaliado pelo juiz `ollama`, com notas `simulated=false` e `judge_model` preenchido; o mesmo experimento sem endpoint local sai `simulated=true`.
- SDK completo no Mac, sem segfault.
- Web: `tsc`, `vitest`, `build`, Playwright das telas do gateway e dos vetores contra o servidor real, e axe WCAG 2.2 AA.
- CI do GitHub verde. O job `engines` roda por `workflow_dispatch` só com o OK do usuário.

## Riscos
- **Juiz pequeno em CPU:** `qwen2.5:1.5b` é lento e erra mais que um modelo grande. As notas provam que o caminho real funciona, não substituem um juiz forte. O operador pode apontar um modelo maior pelo mesmo endpoint.
- **R1 e R4 mexem em fila, worker e schema:** são as tarefas de maior risco de regressão. Por isso rodam cedo, com testes de concorrência e banco novo.
- **Escopo grande:** quatro frentes e 14 tarefas. Se o prazo apertar, a ordem de corte é M2 (3D), depois os LOW de R2 e R3, e por último V1.
- **Ambiente local:** V2 depende do Docker e do PostgreSQL ligados no Mac. Hoje o daemon do Docker está desligado e não há `psql` no PATH.

## Custo estimado de despacho
| Tarefa | Tag | Nível | Modelo | Esforço |
|---|---|---|---|---|
| E1, R1, R4, M2 | arch/arch/data/design | C4 | opus | medium |
| E2, E3, R2, R3, R5, V1, V2, V3, M1 | core/design | C3 | sonnet | medium |
| Z1 | audit | C5 | opus | high |
| Revisões (segurança, banco, design, a11y) | — | — | sonnet | medium |

## Gate 1
Aprovado pelo usuário em 2026-12-17, com o projetor 3D (`echarts-gl`).

Linear: projeto **MATRIX · Ciclo 4 — avaliação real e robustez**.

| Tarefa | Issue | Bloqueada por |
|---|---|---|
| E1 | AND-56 | merge do PR #3 |
| E2 | AND-57 | AND-56 |
| E3 | AND-58 | AND-57 |
| R1 | AND-59 | — |
| R2 | AND-60 | — |
| R3 | AND-61 | — |
| R4 | AND-62 | — |
| R5 | AND-63 | — |
| V1 | AND-64 | — |
| V2 | AND-65 | AND-64, AND-59, AND-62, AND-57 |
| V3 | AND-66 | — |
| M1 | AND-67 | — |
| M2 | AND-68 | AND-67 |
| Z1 | AND-69 | todas as outras |

Próximo passo: depois do merge do PR #3, criar `feat/ciclo4` a partir do `main` e commitar este plano lá.
