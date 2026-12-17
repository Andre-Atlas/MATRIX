# Ledger — MATRIX ciclo 2 (plataforma completa)

## Decisões do usuário

- 2026-11-10: "além do LLMOps, vamos implementar as outras partes em vez de só ir para o MVP" — escopo = todo o restante do blueprint.
- `main` do MATRIX foi criado pelo usuário no commit final do ciclo 1 (Gate 2 do ciclo 1 concluído). O trabalho continua no branch `ccr-9443eae6-fk5867`, que parte desse mesmo commit.

- 2026-11-10 **Gate 1 aprovado** pelo usuário: executar o plano inteiro de forma autônoma (G0→G9), revisão só no fim; usar Inspect AI, lm-eval-harness e VLMEvalKit reais num runner isolado; validar GPU e chaves reais depois (sem GPU nem chaves neste ambiente).

## Rulings

- Ruling: Docker passou a funcionar neste ambiente (daemon iniciado manualmente) — sandboxes do G6 e `docker compose` serão executados de verdade, diferente do ciclo 1 — custo: nenhum.

## Despachos

Formato: `T<n> · [tag] · C<n> → modelo/esforço (papel)`.

- T20 · [arch] · C4 → orquestrador inline (ADR-006/007/012, contrato g0, esqueleto RBAC/auditoria)
- T21 · [core] · C5 → opus/high (implementer) — usuários, sessões, RBAC, escopo de chaves
- T22 · [arch] · C4 → opus/medium (implementer) — artifact store
- T23 · [core] · C4 → opus/medium (implementer) — política de egress
- T25 · [arch] · C4 → orquestrador inline (ADR-008, contrato g1)
- T26 · [arch] · C5 → opus/high (implementer) — runs + séries ClickHouse + M4
- T27 · [core] · C4 → opus/medium (implementer) — SDK de tracking, telemetria, integrações

## Progresso

- Contratos prontos: g0, g1, g2, g3 (em `contracts/`). Próximos a escrever: g4 (vetores/drift), g5 (red-team), g8 (gateway), g6/g7 (runners), g9.

- Gate 1 aprovado; G0 iniciado.

- Ruling: o downsampling de séries usa **M4 dentro do ClickHouse** (ADR-008) em vez de LTTB em Python (que a spec citava) — preserva picos e vales, é exato para gráficos de linha e não traz pontos brutos para a API — custo: nenhum para a UI.
- Ruling: MinIO não está disponível (a imagem `minio/minio` foi retirada do Docker Hub e o `quay.io` exige login); o servidor S3 de testes e do compose passa a ser **RustFS** (imagem `rustfs/rustfs`, validado aqui com boto3, URL pré-assinada PUT/GET e HEAD) — o código usa a API S3 genérica via boto3 — custo: trocar o serviço no compose.
- Ruling: o esqueleto compartilhado (`Role`, `Principal`, `require`, `audit.record`, modelo `AuditLog`) foi escrito antes de despachar T21–T23 para que as três tarefas codem contra a mesma interface; as migrações Alembic de cada fatia são geradas uma vez, pelo orquestrador, no fecho da fatia — custo: nenhum.

- 2026-11-10 (17:20 UTC): o limite de uso de 5 h interrompeu T21, T22, T23, T26 e T28 (trabalho salvo, sem commit; 44 arquivos em `server/` e `sdk/`). O worker reiniciou e Postgres, ClickHouse, Docker e o S3 de teste ficaram desligados.
- Conferência pedida pelo usuário (`audit`, lane Auditoria): produção (sonnet/medium, C3), segurança (opus/medium, C4), falhas silenciosas (sonnet/medium, C3), testes (sonnet/medium, C3), consolidação pelo `audit-lead` (opus/medium, C4). Relatório: `docs/atlas/auditorias/2026-11-10-matrix-conferencia.md` — 0 CRITICAL, 4 HIGH, 24 MEDIUM, 15 LOW.
- Ruling: o ciclo 2 fica **pausado** até o usuário decidir; os 5 agentes interrompidos NÃO foram retomados — o estado real (3 testes falhando em `test_runs_api.py`, 4 erros de ruff) precisa ser revisto antes — custo: tempo.
- Ruling: performance, fluxos de interface, apps com LLM e comentários ficaram fora da auditoria para poupar o limite de uso; decisão do orquestrador, a confirmar com o usuário.
- 2026-11-10: usuário respondeu "corrige os 4 HIGH e retoma os agentes; pode ligar Postgres e ClickHouse". Ligados Postgres e ClickHouse (Docker e S3 não: só esses dois foram autorizados). Baseline com bancos reais: 909 passed, 9 failed (3 testes de `test_runs_api` × 3 backends, todos do T26), 64 skipped.
- Fix 4 HIGH · C4 → opus/medium (implementer; gatilho de segurança: revisão depois)
- Retomados do estado salvo: T21 (opus/high, C5), T22, T23, T26 (opus), T28 (sonnet/medium). Ruling: o S3 real (RustFS) fica sem validar nesta rodada — exige Docker, não autorizado — custo: testes S3 pulam.

- 2026-11-10 (noite): segundo corte por limite de uso (reabriu 22:20 UTC); retomados T21–T28 + fix dos HIGH. Concluídos: **4 HIGH corrigidos** (compose sem MinIO e portas locais, proxy web endurecido + aviso de "sem login", experimento `failed`/parcial, juiz heurístico rotulado), T21 (RBAC, S9), T22 (artifact store, S10/S11), T23 (egress, S12), T26 (runs, M4), T28 (avaliação de ML), ajuste web (`_meta`, `errored`). Migração 0003 gerada (up/check/down/up/down-base provados em Postgres). Suíte do servidor com bancos reais: 1044 passed, 70 skipped (S3 real); web 124; SDK 91.
- T21 · [core] · C5 → opus/high; T22/T23/T26/Fix HIGH · C4 → opus/medium; T28 · C3 → sonnet/medium; ajuste web · C2 → sonnet/low; T24 · [design] · C3 → sonnet/medium; revisão de segurança G0/G1 · C4 → opus/medium (security-reviewer).
- Ruling: `source` do score online continua `"llm"` com `label="heuristic"` e prefixo `[heuristic judge]` no comentário, em vez de acrescentar `heuristic` ao enum do contrato — mantém `api/query.py` compatível — custo: filtros por origem precisam olhar o label.
- Ruling: artefatos presigned grandes sem hash comprovável são recusados em vez de guardados como `verified=false` (S11); `MATRIX_S3_TRUST_CHECKSUM=1` permite confiar no checksum do servidor S3 — custo: uploads grandes por presigned exigem esse ajuste ou upload direto.
- Pendência registrada: S3 real (RustFS) sem revalidar depois de S10/S11 (Docker não foi autorizado); `run_worker` deve chamar `service.ensure_reaper_scheduled` (cli.py era do T21).

## Fechamento do G0 + G1 (plano aprovado em 2026-11-17)

- E1 verificada: servidor com Postgres e ClickHouse reais = **1100 passed, 0 failed, 88 skipped** (os pulados são o backend S3 real, sem Docker); ruff limpo; migração 0004 sobe, `alembic check` limpo, desce a 0003, sobe e desce à base sem erro. Isso confirma o commit `2d68c14` (rotulado `wip`) como a correção definitiva da revisão de segurança do servidor.
- E2 retomada: correção de segurança da web (opus/medium, C4) e T29 telas de runs (opus/medium, C4), arquivos disjuntos.

## Fechamento G0+G1 — verificação final e divergência do main (2026-11-17)

- E2–E5 concluídas: correção de segurança da web, T29 (telas de runs), pontas soltas, revisão E4 (2 HIGH + 4 MEDIUM corrigidos). Verificação final: servidor **1140 passed, 88 skipped** (só S3 e teste de desempenho, aceitos por `scripts/check_skips.py`) com Postgres e ClickHouse reais; SDK 91; web 358 (`tsc`, `next build` ok); `make demo` 6/6; compose validado por `scripts/check_compose.py`; migrações 0001–0004 sobem, `alembic check` limpo, descem à base.
- **Achado antes do PR:** `origin/main` (4d05086) avançou 21 commits de André Acioli depois do commit-base (847221d), em paralelo a este branch: migrações `0003_users_and_members`, `0004_safety_scans`, `0005_mlops_studio`, `0006_sota_completion`; benchmarks (lm-eval/VLMEvalKit), sandboxes (Inspect AI), versionamento de datasets com merge de 3 vias, ADRs 006/007 próprios. Sobreposição: 22 arquivos tocados dos dois lados; **colisão de revisões Alembic (0003/0004)**, tabela `users` definida nos dois, **colisão de numeração de ADR (006/007)**. O branch **não** é descendente do main.
- Ruling: NÃO abrir PR, NÃO rebasear nem mesclar o `main` sem decisão do usuário — a integração decide qual implementação vale por área (efeito sobre código de outra linha de trabalho e sobre o esquema do banco) — custo: PR atrasado até a decisão.

## Reconciliação com o main (2026-11-17)

- Decisões do usuário após `docs/atlas/2026-11-17-reconciliacao/analise.md`: (1) **branch como base**, módulos do `main` portados sobre ele com correções de segurança obrigatórias; (2) **simulação rotulada agora, motores reais depois** (`simulated=true`; sandbox só com Docker, falha fechada). Plano e tabela de custo em `docs/atlas/2026-11-17-reconciliacao/plan.md` — aguardando Gate 1.

## E0 — gate do Docker (2026-11-17), plano de integração aprovado

- Aprovação do usuário: "o docker não estava aberto antes, teste agr; caso passe, está aprovado".
- Resultado: `dockerd` iniciado manualmente (Docker 29.9.2, overlayfs, cgroup v1) responde. **Provado:** container simples roda; com as flags do sandbox (`--network none --read-only --user 65534:65534 --cap-drop ALL --no-new-privileges --pids-limit 128 --memory 256m --cpus 1 --tmpfs /tmp`) o processo roda como uid 65534, **escrita em `/etc` bloqueada**, `/tmp` (tmpfs) permitido, estourar 256 MB **mata o processo (exit 137)**, `--network none` deixa só a interface `lo`; sem as flags o mesmo código roda como root e escreve em `/etc` (controle). `docker compose config` com `deploy/.env.example` renderiza os 5 serviços. Imagens `server` e `web` **constroem**; a do servidor roda como uid 10001 e tem `matrix-api`, `matrix-worker`, `matrix-admin` e `alembic` (head 0004).
- Ressalvas: (1) neste ambiente o TLS é interceptado por proxy; os builds só passam com a CA do proxy injetada numa cópia do Dockerfile (feito no rascunho, o repositório não muda) — em CI/host normal não é necessário; (2) o teste de rede do sandbox só é conclusivo pela lista de interfaces (`lo` vs `lo, eth0`), porque a saída direta é bloqueada aqui mesmo sem flags; (3) `docker pull` esbarrou uma vez em 429 do Docker Hub (transitório).
- Ruling: Docker passa a ser usado de verdade neste ciclo: sandbox real (T7), `compose up` e builds (T11), RustFS como S3 de teste (pendência S3 do G0). Continua não validado: GPU/NVML e os motores reais.

## Passagem de bastão para o Antigravity (2026-11-19)

- Pedido do usuário: "sumarize faça os commits, vou passar a carga de trabalho para o Antigravity". Respostas: instalar o ATLAS para o Antigravity no repo; continuar no mesmo branch (`ccr-9443eae6-fk5867`).
- Estado: T1–T4 feitas e verificadas (servidor 1359 passed / 88 skipped / 0 falhas; SDK 112; web 494; migrações 0001–0008 ok). T5, T7 e T8 foram cortadas pelo limite de uso antes de gravar qualquer arquivo (nenhum fragmento, nenhuma nota); T6 e T9–T13 não iniciadas.
- Entrega: `docs/atlas/2026-11-17-reconciliacao/HANDOFF.md` e `tasks/T5…T13` (autocontidas); ATLAS instalado para claude-code e antigravity (`AGENTS.md`, `.agents/`).
- Ruling: nenhuma mudança de código de produto nesta entrega; sem PR e sem tocar no `main` (Gate 2 segue com o usuário) — custo: T5–T13 ficam para o Antigravity.

## Retomada Antigravity — T9 (`[design]`) (2026-11-20)

- Ruling: apps/web keeps dark-only theme (#09090b / zinc-950) across T9 screens — matches `globals.css` design system and passes WCAG 2.2 AA contrast on all 13 views (`e2e/t9-a11y-shots.cjs`) — adding a full light palette later costs only CSS variable theming in `globals.css`.

## Retomada Antigravity — T11, T12, T13 (2026-11-24)

- Dispatch (Antigravity: haiku→flash, sonnet/opus→pro; esforço sem equivalente, ignorado — registrado uma vez): T11 · [arch] · C3 → pro (revisão `architect` + `code-reviewer`, pro); T12 · [audit] · C5 → pro (4 auditores paralelos + `audit-lead`); correções T12 · [core]/[arch]/[design] · C4 → pro (5 workers de escopo disjunto).
- Ruling: `sync_exec` em benchmarks passa a valer só em ambiente de teste (gate `is_test_env()`), então E2E e `verify_mvp` rodam com worker real — custo: E2E ~2s mais lento.
- Ruling: `HttpBenchmarkEngine` passa a `simulated=True` até existir scorer real de dataset — custo: UI mostra selo "Simulado" também em backends http/vllm.
- Ruling: `api_key_env` de benchmarks restrito ao prefixo `MATRIX_BENCH_API_KEY_` ou à allowlist `MATRIX_BENCHMARK_ALLOWED_ENV_VARS` — custo: operador precisa nomear as variáveis.
- Ruling: `migrations/env.py` passa a `disable_existing_loggers=False` (testes Alembic desabilitavam loggers e quebravam `caplog`).
- Ruling: 3 testes do SDK que dependem de `libomp.dylib` (xgboost/lightgbm) ficam como falha de ambiente macOS, não de código.
- Cota dos subagentes esgotou durante as correções; Workers 1/3/4/5 foram concluídos pelo orquestrador (testes quebrados corrigidos, verificação completa refeita).
- Auditoria T12: 5 CRITICAL + 17 HIGH confirmados e corrigidos; 23 MEDIUM + 4 LOW adiados (docs/atlas/2026-11-17-reconciliacao/audit-final.md).

## Ciclo 3 — tudo local (2026-11-27)

- Estado de partida: `main` `82643fe` (PR #1 e #2 mesclados, T1–T13 do Antigravity); `ff98b61` (commit da sessão antes dos cabeçalhos HTTP), que ficou só em `feat/reconciliacao-t5-t13`, foi trazido por cherry-pick.
- Pedido do usuário: pendências da auditoria + motores reais + validação de infra + recursos adiados, com a restrição **tudo local, sem gasto com deploy ou sistemas**, prioritária sobre as demais desde que a qualidade não caia demais, mantendo o propósito de unificar os frameworks.
- Gate 1 aprovado: `docs/atlas/2026-11-27-ciclo-local/plan.md` (L1–L12).
- Ruling: Ollama local como servidor de modelo único (qwen2.5:0.5b, all-minilm, moondream, CPU) para gateway, lm-eval, VLMEvalKit, Inspect AI, embeddings e safety; exceção de egress só para `MATRIX_LOCAL_MODEL_ENDPOINTS` fixados pelo operador — custo: números de benchmark em CPU/0,5B só provam o motor, não comparam modelos.

## Ciclo 3 — pausa a pedido do usuário (2026-11-27)

- Agentes interrompidos e trabalho salvo (`wip` rotulados), branch `ccr-9443eae6-fk5867` no remoto.
- **L1 concluída**: egress `local_model_client` (fins `model`/`embedding`, só hosts de `MATRIX_LOCAL_MODEL_ENDPOINTS`), ADR-016, serviço `ollama` (perfil `llm`), `make llm-up`/`llm-pull`; 380 testes focados verdes. Pendente: revisão de segurança da exceção de egress; `make llm-*` não executados de fato.
- **L8 quase concluída**: posse por projeto de `sweep_id`/`dataset_commit_id`, webhooks inativos cancelados, `sandbox_unavailable` preservado, paginação de `sweep_detail` + importância via job, paginação de modelos, `diff_commits`/`find_lca` em SQL limitado, teto agregado em `_fetch_hop_edges`. Faltou só a verificação final por módulo (banco `matrix_test_b`) e o item de cobertura MEDIUM #21.
- **L7 concluída** (C2, AND-44): `/data-sets` por manifesto, SDK `matrix_sdk.data_sets`, fragmento `l7_data_sets.py`; verificação ampla feita (RBAC por papel e escopo de chave, isolamento por projeto, limites, linhagem, SDK contra o servidor real em PostgreSQL, fragmento em upgrade/downgrade num PostgreSQL real). Bugs achados e corrigidos na verificação: NUL em cursor, prefixo, nome e texto virava 500 no PostgreSQL; inteiros fora do INTEGER viravam 500; tag `v1` escondida por versão 1; manifestos acima de ~15 mil arquivos davam 413 (teto JSON de 2 MB contra 100 mil arquivos do contrato); linhagem de versão apagada com `force`; `X-Filename` não ASCII no SDK; `diff(kind=)` ausente no helper do SDK.
- **L2 iniciada** (`wip`): só `net.async_client_kwargs`; provedor ollama, SSE, chaves virtuais e fragmento ainda por fazer.
- **L3 iniciada** (`wip`): só o extra `engines` (lm-eval 0.4.13) no `pyproject`/`uv.lock`; motor por fazer.
- Não iniciadas: L4, L5, L6, L9, L10, L11, L12.
- Retomada: religar Postgres/ClickHouse/Docker (HANDOFF §5; `rm -f /var/run/docker.pid` se o PID estiver reaproveitado), Ollama de dev `matrix-ollama-dev` com os 3 modelos no volume `matrix-ollama` (neste ambiente com a CA do proxy montada); um banco por agente (`matrix_test_a..d`) — compartilhar `matrix_test` corrompe as suítes paralelas. `test_anthropic_provider_complete_translation_and_errors` falha neste container por `ANTHROPIC_BASE_URL` exportado (corrigir na L2).

## Ciclo 3 — divisão Claude × Antigravity e limpeza do Linear (2026-12-16)

- Ruling: usuário aprovou limpar o Linear do PANDORA (27 issues e 3 projetos cancelados; a exclusão definitiva na lixeira é passo manual na interface, o conector não exclui) e dividir o restante "por risco e máquina".
- Projeto "MATRIX · Ciclo 3 — tudo local" criado com 13 issues: C1–C9 (Claude) = AND-43, 44, 45, 48, 49, 50, 51, 52, 55; A1–A4 (Antigravity) = AND-46, 47, 53, 54.
- Documentos: `docs/atlas/2026-11-27-ciclo-local/divisao.md` e `tasks/A1…A4`. Branch do Antigravity: `feat/ciclo3-antigravity`.

## Ciclo 3 — A1 (`AND-46`) e A2 (`AND-47`) no Antigravity (2026-12-16)

- **Dispatch (`atlas-dispatch` no Antigravity; esforço ignorado):**
  - `A1` (`AND-46`, `[core]/[arch] · C3`): modelo `pro`.
  - `A2` (`AND-47`, `[arch] · C2`): modelo `pro`.
  - Fase 5 (revisões paralelas): `code-reviewer`, `python-reviewer`, `security-reviewer` e `architect`, todos em `pro` (`inherit` workspace).
- **A1 entregue (`Done`):** extra `vectors-engines` (`umap-learn>=0.5.7`, `scikit-learn>=1.5`), `vectors/embeddings.py` via `local_model_client` (sem `httpx`, validando índices `0..N-1`), `UMAPProjectionEngine` e `HDBSCANClusterEngine` em `vectors/projection.py`, `simulated=false` estrito para dados reais + Ollama + UMAP + HDBSCAN, correção de `summary.scores` (`float`, não `.value`) + limite `max_items=400` + `get_traces_batch` + embeddings `O(Q+D)` em `api/vectors.py`. Offline: `88 passed, 1 skipped` (`Ollama not available`); com Ollama real via `make verify-local`: `89 passed, 0 skipped` (`check_skips --strict-local`: `0/0`).
- **Ruling (`test_artifacts.py` × RustFS S10):** `rustfs/rustfs:latest` valida `x-amz-checksum-sha256` assinado por `artifacts/s3.py` já no `PUT` pré-assinado e responde `400 BadDigest`/`InvalidDigest` antes do `/complete`. `test_artifacts.py::test_presigned_mismatch_removes_object` passa a aceitar `400` (`BadDigest`/`InvalidDigest` + `/complete` → `409`) além de `200` (`422` + `404`), preservando `artifacts/s3.py` intacto. Toda a suíte `tests/test_artifacts.py` passou contra Postgres + RustFS reais (`176 passed, 0 skipped`).
- **Ruling (`A2` / `AND-47` → `In Review`):** infra local verificada em Linux (`make verify-local` nos passes A `108 passed`, B `176 passed`, C `91 passed, 2 skipped` perf estrutural; revalidação pós-revisão `89 passed, 0 skipped`; `docker compose --profile llm up -d --build --wait` subindo os 6 serviços em `200s` com `/health` `200` e web `:3000`; `check_skips.py` endurecido contra ANSI e `-rN`). Permanece em `In Review` aguardando execução nativa no macOS (OrbStack + `libomp`).
- **Ruling do usuário (`AND-47` → `Done`):** usuário aprovou aceitar a verificação em Linux (`01f7807`) e encerrar `AND-47` em `Done` no Linear (validação nativa no macOS fica opcional para depois).
- **Validação nativa no macOS concluída (`AND-47`):** usuário executou no Apple Silicon + OrbStack + `libomp` + Ollama local (`POSTGRES_PORT=5433`): passe direcionado (`290 passed` em `87.57s`, `10/10` etapas, `0` skips) e suíte completa com `--deselect=tests/test_0009_migration.py::test_0009_alembic_roundtrip_postgres` (`1602 passed, 2 skipped, 1 deselected` em `278.25s`, `10/10` etapas, `check_skips --strict-local`: `2/0` apenas perf estrutural `test_runs_api.py:611`, `ruff check .` limpo).
- **Observações fora do escopo A1/A2 (deixadas intactas pela `divisao.md`):**
  - `tests/test_0009_migration.py::test_0009_alembic_roundtrip_postgres` falha quando `MATRIX_TEST_DATABASE_URL` está ativo porque o commit base `93ef3ce` já adicionou as tabelas `data_sets*` ao `Base.metadata` aguardando a migração `0010` (`C8` / `AND-52`).
  - `egress/local_models.py:local_llm_available()` concatena `/api/tags` e `/v1/models` sem normalizar `/v1` final na URL (pertence a `L1`/`C3`).

## Ciclo 3 — decisão sobre o worker e o sandbox (2026-12-17)

- Ruling: o usuário decidiu rodar o worker **fora do compose** quando quiser sandbox real (Inspect AI em Docker). O socket do Docker não é montado no worker do compose. Registrado no briefing A4 (`tasks/A4-testes-ci.md`, item 3).

## Ciclo 3 — C8 (`AND-52`): integração do Antigravity e migração 0010 (2026-12-17)

- **Merge** de `origin/feat/ciclo3-antigravity` (`2b09b6e`, A1 + A2) em `48d0377`, sem reescrever histórico. Conflitos: `check_skips.py` (estrutura `STRICT_LOCAL_ALLOWED` do A2; entradas Docker/Ollama do Claude em `ALLOWED`), `pyproject.toml` (extras `engines` + `vectors-engines`, marcador `engines` único), `Makefile` (`sandbox-image` + `verify-local`), este ledger. `uv lock` sem mudança. Nenhum fragmento novo do Antigravity.
- **0010** (`b123219`, `20261217_0010_ciclo3_tudo_local.py`): L7, L2, L4, L6, nessa ordem (aditivas primeiro). Fragmentos ficam em `migrations/fragments/` como fonte (convenção da 0009). Downgrade registra em WARNING o que descarta, com contagens; apaga as arestas de linhagem de `data_set_version`. Filtros `PENDING_FRAGMENT_*` e `L6_COLUMNS` removidos; testes de fragmento usam a 0010 real. Provado no Postgres (`upgrade head` do zero, 0009 com dados → 0010, `downgrade 0009` e volta, `alembic check` limpo) e em SQLite.
- **Ruling (ida e volta da L6):** depois de `0010 → 0009 → 0010`, uma varredura L6 perde o `config` e passa a ser tratada como antiga (`simulated = true`, mensagem legada em veredito). Aceito por ser a direção conservadora; documentado.
- **Achado da C2 corrigido** (`3454fb6`): `sweeps.next_trial` valida `dataset_version_id` pelo projeto com a mesma regra de `POST /runs` (agora `runs.service.dataset_ref_kind`).
- Números: suíte do servidor `2052 passed, 160 skipped` (ClickHouse ausente, S3, perf estrutural, 1 Ollama do A1 sem `MATRIX_LOCAL_LLM_URL`); `test_vectors_drift.py` com Ollama real: `35 passed`.
- Fora do escopo, registrado: `test_vectors_drift.py::test_vectors_real_ollama_umap_hdbscan_e2e` só roda com `MATRIX_LOCAL_LLM_URL`/`MATRIX_LOCAL_MODEL_ENDPOINTS` no ambiente (os testes do Claude fazem `monkeypatch`); `local_llm_available()` e o `/v1` final (L1/C3) seguem em aberto.
