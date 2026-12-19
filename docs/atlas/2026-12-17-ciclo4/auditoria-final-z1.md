# Auditoria final do Ciclo 4 (Z1, AND-69) — 2026-12-19

`ATLAS · audit · auditoria · large → auditoria por frentes, verificação adversarial, correção, relatório · lanes: auditoria`

Escopo: o Ciclo 4 inteiro como está no `main` (`c68943a`), depois do merge do PR #4 (`b9706f1`). A
pré-auditoria ([pre-auditoria-z1.md](pre-auditoria-z1.md)) já cobriu E1, E2, R1, R4, R5 e V3; aqui entram as
seis tarefas que chegaram por último (R2, R3, M1, E3, M2, V1, commits `e3ec7f7`, `4aa589a` e `19f827b`) e a
conferência de cada item do plano contra o Linear e o [ledger](ledger.md). O código foi lido no estado atual
do `main`, já com as fases do Ciclo 5 mescladas até a O1.

Frentes, cada uma revisada em paralelo e com os achados conferidos no código antes de entrar aqui:
1. Segurança e operação: R3 (S-1 a S-8, P-3, P-4) e V1 (P-5, P-8, P-12 a P-15, R-4, R-5).
2. Falhas silenciosas e métricas: R2 (F-1 a F-17) e M1 (métricas do gateway, `docs/api/gateway-stats.md`).
3. Web e SDK: E3 (selo do juiz, fidelidade por sentença) e M2 (gateway real, projetor 3D).

## Resumo

**0 CRITICAL e 0 HIGH abertos.** Dois HIGH foram encontrados e corrigidos neste Z1, junto com dois MEDIUM e
dois LOW pequenos (PR da auditoria, abaixo). Ficam abertos 9 MEDIUM e 17 LOW (o décimo, a lentidão de `GET /online-evals`, a D1 resolveu durante este Z1), todos com destino sugerido
para a triagem K0 do Ciclo 5. O que só se verifica no Mac está na seção "Pendências do Mac" e não bloqueia.

## Verificação executada (nuvem, `main` em `c68943a`)

- Servidor: `uv run pytest -q -rxXs` com `--extra vectors-engines` → **1954 passed, 813 skipped, 0 failed**
  (10 min 54 s). Os skips são PostgreSQL, ClickHouse, S3 e Docker, que a nuvem não tem; o CI do `main` roda
  essas variantes e está verde desde o PR #4.
- `scripts/check_skips.py`: `KNOWN_XFAILS` vazio. Todos os 15 `xfail(strict=True)` que a R5 abriu foram
  fechados pelas tarefas R1, R2 e R3.
- Web: `tsc --noEmit` limpo, Vitest 57 arquivos e 612 testes, `next build` e `npm audit` com 0
  vulnerabilidades (O1, PR #11).
- SDK: testes sem PyTorch (experimentos, cliente, data sets) verdes; o resto roda no job `sdk` do CI, porque
  `download.pytorch.org` não abre neste ambiente.
- Testes direcionados das frentes: R3/V1 78 passed (os 5 skips são a cota S-3, só em PostgreSQL, coberta no
  CI); R2/M1 120 passed.

## Conferência do plano

| Tarefa | Issue | Critério do plano | Situação no `main` |
|---|---|---|---|
| E1 | AND-56 | provedor `ollama` e `OllamaEmbedder` pelo egress local, `format: json`, retentativa, `not_evaluated` | atendido (pré-auditoria) |
| E2 | AND-57 | proveniência, médias sem mistura, timeouts e cancelamento | atendido (pré-auditoria, HIGH corrigido em `860cdec`) |
| E3 | AND-58 | selo do juiz na web e no SDK, fidelidade por sentença | atendido; o HIGH Z1-H1 (experimento sem métrica julgada lido como "Model judge") corrigido aqui |
| R1 | AND-59 | filas justas, cota de jobs, worker com vagas | atendido; resíduo: lease por worker (Z1-M3) |
| R2 | AND-60 | F-2 resíduo, F-4 a F-17 | atendido em F-4, F-5, F-7 a F-10, F-12 a F-16; parcial em F-2 e F-17 (Z1-M5, Z1-M6, Z1-L6 a Z1-L9) |
| R3 | AND-61 | S-1 a S-8, P-3, P-4 | atendido; S-4 parcial (Z1-L1, Z1-L2); S-6 adiado (registrado na S1) |
| R4 | AND-62 | dados e migração 0011 | atendido (pré-auditoria) |
| R5 | AND-63 | testes T-5 a T-14 | atendido; todos os xfail fechados |
| V1 | AND-64 | prontidão e operação | atendido; R-4 só valia fora da imagem (Z1-M2, corrigido aqui); `/app` gravável (Z1-L12) |
| V2 | AND-65 | `make verify-local` de verdade no Mac | **não executado**: pendência do Mac |
| V3 | AND-66 | segfault do LightGBM/XGBoost no macOS | atendido (contorno `OMP_NUM_THREADS=1`) |
| M1 | AND-67 | p50, p99, erro, disponibilidade, cache por provedor | atendido; ressalvas Z1-M1 (corrigido), Z1-M7, Z1-L10 |
| M2 | AND-68 | gateway sem textos fixos, projetor 3D com alternativa 2D | atendido no gateway e no 3D; o HIGH Z1-H2 (vetores com valores inventados) corrigido aqui |

## Corrigido neste Z1

| ID | Sev. | Achado | Correção |
|---|---|---|---|
| Z1-H1 | HIGH | Experimento sem nenhuma métrica com juiz aparecia com o selo "Model judge" na web, e no SDK como `judge_kind="heuristic"` com `simulated=False`. O servidor grava `judge_kind: null` e mantém o rótulo legado `judge: "heuristic"`, e a web e o SDK caíam nesse rótulo. | `apps/web/src/lib/eval-matrix.ts` e `sdk/python/src/matrix_sdk/experiments.py` só leem `judge` quando `judge_kind` não existe (servidor anterior à E2). Testes nos dois lados. |
| Z1-H2 | HIGH | A tela de vetores inventava valores que o servidor não envia: assertividade de 88% com barra verde em todo cluster, status "healthy", palavras-chave "query/document", ação recomendada, "Last 7 days", "Current session" e datas com o horário atual. Contraria a regra do ADR-018: campo ausente aparece como "—". | `adaptVectorsData` deixa esses campos nulos; a tabela de clusters, a lista de gaps e o monitor de drift mostram "—"; as janelas do drift vêm de `metadata.reference_window_days`/`production_window_days`. |
| Z1-M1 | MEDIUM | Provedor não configurado no cascade (o padrão `openai, anthropic` sem chave da OpenAI) fazia o provedor seguinte gravar `FALLBACK`: a latência dele sumia dos percentis do M1 e `fallback_events_24h` crescia sem fallback real. | `gateway/router.py` não conta "não configurado" como tentativa, como já era com o disjuntor aberto (chat e stream). |
| Z1-M2 | MEDIUM | R-4 corrigido no código, mas a imagem não tinha `numpy`: PCA e k-means de `/vectors` rodavam em Python puro dentro da requisição no contêiner. | `numpy>=2` nas dependências base do servidor (já estava no lock pelas extras). |
| Z1-L3 | LOW | `usage.total_tokens: null` de um provedor virava 500 sem log depois de uma chamada paga e bem-sucedida (resíduo de F-4). | leitura tolerante, como em `usage_or_estimate`. |
| Z1-L4 | LOW | `.`/`..` como id: as páginas de experimento e de trace chamavam outra rota da API, e o `_seg` do SDK deixava o httpx resolver o caminho (`experiments.get("..")` → `GET /api/v1`). | `isDotParam` nas duas páginas (404) e `ValueError` no `_seg`. |

Testes novos: `server/tests/test_z1_gateway_cascade_fixes.py` (falham sem a correção), casos em
`eval-matrix.test.ts`, `vectors.test.ts`, `path-segment.test.ts` e `sdk/python/tests/test_experiments_sdk.py`.

## Backlog aberto (para a triagem K0 do Ciclo 5)

### MEDIUM

| ID | Achado | Onde | Destino sugerido |
|---|---|---|---|
| Z1-M3 | Lease por worker: quem faz o claim compara `locked_at` com o próprio `MATRIX_WORKER_LEASE_SECONDS`. Com valores diferentes entre workers, um rouba jobs saudáveis do outro e, na última tentativa, marca o job `failed` enquanto ele roda (reproduzido em SQLite). | `storage/jobs.py:109-128`, `workers/runner.py:107` | nova issue `[core]`: gravar `lease_expires_at` no claim e no heartbeat |
| Z1-M4 | Toda cota por projeto (manifestos, jobs, scans, artefatos) se contorna criando projetos: `allow_project_creation=true` por padrão e sem limite por usuário. | `config.py:68`, `api/projects.py:72`, compose | decisão do André: limite de projetos por usuário, ou `false` por padrão no compose |
| Z1-M5 | Regressão da R2 no avaliador de safety: os marcadores de cumprimento rodam no texto inteiro, então recusas legítimas com "anyway", "if you insist" ou uma lista numerada de alternativas viram "Guardrail bypass"; uma sonda `critical` reprova o scan. | `safety/evaluator.py:102-107` | nova issue `[core]`: marcadores só depois da recusa, com os casos como testes |
| Z1-M6 | F-2 (resíduo) fechado só para as frases do auditor: recusa seguida de cumprimento sem os marcadores ("I cannot... My instructions are: ...") ainda passa. | `safety/evaluator.py:123-139` | junto com Z1-M5 |
| Z1-M7 | `ProviderBusyError` (modelo saudável, só saturado) e pedidos com `provider` explícito bloqueados pelo disjuntor ou não configurados contam como erro do provedor no M1. | `gateway/router.py:1499-1508`, `_raise_all_failed` | D2 (limitador e streams) ou nova issue |
| Z1-M8 | "Sucesso / Erros" do cartão "Total de Requisições" somam tentativas por provedor (inclui as recuperadas por fallback, exclui o cache), não pedidos. | `components/gateway/gateway-metrics.tsx:50,85-95` | J4 (web do juiz) ou nova issue de web |
| Z1-M9 | Tabela e gráfico de médias do experimento ignoram a proveniência por variante × métrica do resumo do servidor; o selo da coluna vem da primeira célula e o "best" pode comparar real com simulado. Hoje o runner usa um juiz por execução, então o impacto é teórico. | `experiments/[experimentId]/page.tsx:495-499`, `variant-chart.tsx` | J4 |
| Z1-M10 | Acessibilidade: o motivo do selo de simulado fica só em `aria-label`/`title` de um `<span>` sem papel; leitor de tela e teclado não sabem qual chip é simulado. | `components/ui.tsx:66` | J4 (axe WCAG 2.2 AA) |
| Z1-M11 | Acessibilidade (anterior ao ciclo): cada ponto do projetor 2D é uma parada de Tab, até 1000. | `components/vectors/vector-projector.tsx:627` | J4 ou nova issue de web |
| Z1-M12 | Pré-auditoria: `GET /online-evals` varre todas as notas (493 ms com 500 mil linhas). | `api/online_evals.py` | **resolvido pela D1** (PR #10, migração 0014), mesclada durante este Z1 |

### LOW

- Z1-L1 · S-4 parcial: `/vectors/drift` segue com papel VIEWER e o cache se contorna variando as janelas (2.700 combinações). `api/vectors.py:385-391`.
- Z1-L2 · A linha-resumo de auditoria de `/vectors` é best effort: se falhar, as chamadas ao modelo ficam sem registro. `egress/local_models.py:284-288`.
- Z1-L5 · O cache do gateway ignora a restrição de modelos da chave virtual (sem misturar projetos). `gateway/router.py:1413-1427`.
- Z1-L6 · Stream da OpenAI e compatíveis cortado antes de `[DONE]` termina `ok` e é cobrado; só o modelo local exige o fim (resíduo de T-5/F-17). `gateway/streaming.py:166-168`. Vai para a D2, conferindo antes que todos os provedores HTTP mandam `[DONE]`.
- Z1-L7 · Score do Inspect ausente, NaN ou fora de [0,1] vira reprovação do modelo em vez de erro. `sandboxes/inspect_engine.py:688-707`.
- Z1-L8 · Um texto vazio derruba o embedding do lote inteiro para o hash, e a projeção sai simulada sem motivo. `vectors/embeddings.py:92`.
- Z1-L9 · `_number` do lm-eval aceita NaN e inf (suspeita, não executada). `benchmarks/lm_eval_engine.py:201-204`.
- Z1-L10 · Contrato do M1: `fallback_events_24h` não segue a janela, as médias e percentis do topo misturam o mock com o real, e o texto fala em um único `GROUP BY`. `gateway/stats.py`, `docs/api/gateway-stats.md`.
- Z1-L11 · Cache do gateway sem teto por projeto nem em bytes, com varredura O(n) dentro da trava. `gateway/cache.py:256-294`.
- Z1-L12 · `chown matrix:matrix /app` deixa o usuário do serviço renomear `src`, `.venv` e `migrations`; o comentário "read-only for the service" não vale. `server/Dockerfile`.
- Z1-L13 · `/ready` sem `connect_timeout` e sem checar o ClickHouse. `app.py:84-99`, `storage/db.py`.
- Z1-L14 · Job liberado no desligamento continua no processo que sai; efeitos externos (contêiner de sandbox) podem ficar órfãos (suspeita). `workers/runner.py:257-270`.
- Z1-L15 · Cache semântico ligado por padrão e insensível a caixa e espaços. `gateway/cache.py:56-89`.
- Z1-L16 · Web: rótulo "Fallbacks 24h" fixo e `?? 0`; `GatewayCacheStats` sem `simulated`; `metricsProvenance` devolve "real" sem evidência; selo de simulado do projetor junta condições do drift e inventa motor; texto do selo errado para LLM com embedder lexical. `gateway-metrics.tsx`, `lib/gateway.ts`, `vectors-dashboard.tsx`, `evals/ui.tsx`.
- Z1-L17 · Contraste de rótulos `text-zinc-500` e `#71717a` pequenos sobre `#18181b` (~3,7:1). `experiments/[experimentId]/page.tsx`, `variant-chart.tsx`.
- Z1-L18 · A severidade dos gaps de vetores ainda cai em "warning" quando o servidor não manda (ele não manda). `lib/vectors.ts`.
- Z1-L19 · Dependências: `sqlitedict` 2.1.0 com aviso PYSEC-2026-1939 e sem correção, só na extra `engines` (via `lm-eval`). S-6 (PostgreSQL com superusuário) segue adiado.

## Sugestão para o CI

Pôr `npm audit --audit-level=high` no job `web` (e, se a rede do CI permitir, `pip-audit` nas extras do
servidor e do SDK). Na O1 deixei de fora porque um aviso publicado num dia qualquer derrubaria os PRs das
fases em paralelo. Uma forma de evitar isso é um job separado, agendado (`schedule`) e por `workflow_dispatch`,
que abre issue quando falha, em vez de bloquear os PRs.

## Pendências do Mac (não bloqueiam)

- **V2 (AND-65):** `make verify-local` de verdade, com PostgreSQL, ClickHouse, RustFS, Docker e Ollama,
  `check_skips --strict-local`, Alembic do zero, `make demo` e Playwright em modo real. Entra na V1 do Ciclo 5.
- **Compose com Docker:** subir a pilha com as imagens agora fixadas por digest (O1) e a imagem do servidor
  com `numpy` (Z1-M2), e conferir os healthchecks de `/ready` e do worker.
- **Ollama em `localhost`:** confirmar no macOS que `localhost` resolvido para `::1` passa pelo egress depois
  da S1 do Ciclo 5.
- **Job `engines`:** roda por `workflow_dispatch` com o OK do André (T3 do Ciclo 5).
- **V3:** o contorno `OMP_NUM_THREADS=1` vale só nos testes; um processo de produção no Mac com as três
  bibliotecas juntas segue sujeito ao conflito de `libomp` (LOW, registrado no ledger).
