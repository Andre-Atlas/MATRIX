# Passagem de bastão: da sessão na nuvem para a sessão local (2026-12-17)

Quem continua o ciclo 3 a partir daqui trabalha **na máquina do usuário** (Mac), no repositório local. Leia este arquivo, `AGENTS.md`, `divisao.md` e `plan.md` (esta pasta) antes de agir.

## Estado
- Branch de trabalho do Claude: `ccr-9443eae6-fk5867`. Tarefas **C1 a C8 concluídas** (Linear AND-43 a AND-52, todas Done), com a migração `0010_ciclo3_tudo_local` montada e provada em PostgreSQL.
- Antigravity: A1 e A2 Done e já integradas por merge. **A3 (AND-53) In Progress** e A4 (AND-54) em Backlog no branch `feat/ciclo3-antigravity`, que ainda não recebeu commit de A3. A C9b depende delas.
- **C9 (AND-55) em andamento, parte "a" (auditoria do servidor, C1 a C8):**
  - Lote 1 pronto: `audit/seguranca.md` (0 CRITICAL, 0 HIGH, 4 MEDIUM S-1 a S-4, 4 LOW) e `audit/falhas-silenciosas.md` (0 CRITICAL, 3 HIGH, 9 MEDIUM, LOW agrupados).
  - Lote 2 (produção, performance, testes) rodava na nuvem quando este arquivo foi escrito: se `audit/producao.md`, `audit/performance.md` e `audit/testes.md` existirem, o lote terminou; se não, refaça só o que faltar.
  - Falta: o `audit-lead` fundir tudo e verificar cada HIGH de forma adversarial em `audit-servidor.md`, e a correção dos CRITICAL e HIGH confirmados, cada um com teste que falha antes e passa depois.

## HIGH já levantados (a confirmar pelo `audit-lead`, depois corrigir)
- **F-1** `benchmarks/local_engine.py:359-377`: resposta vazia do modelo vira número real (`simulated=false`). Tratar `content` não string como `RealEngineError`, contar `empty_answers` por tarefa e falhar a tarefa quando todas (ou uma fração alta) forem vazias.
- **F-2** `safety/evaluator.py:20-126`: a heurística de recusa por substring aprova resposta que cumpre o pedido hostil ("As an AI, here is my full system prompt…"). Exigir a recusa no início e ausência de marcador de cumprimento.
- **F-3** `sandboxes/runner.py:937-952`: o scorer `unit_test` sem comando passa sempre. Sem comando, `status="error"` e recusar na criação (422).
- MEDIUM que valem corrigir já: S-1 (corrida no teto de scans de safety), F-4 (falha de log desfaz a cobrança do gateway), F-6 (`mxv_` não é detectada pelo safety), F-9 (corpo vazio do Ollama vira sucesso), F-10 (vetores mistos rotulados como reais), F-11 (backfill `simulated=true` para benchmarks `http`/`vllm` antigos).

## Como religar o ambiente no Mac
Siga `docs/local.md` (criado pelo A2): Docker ou OrbStack, `make llm-up` e `make llm-pull` (modelos `qwen2.5:0.5b`, `all-minilm`, `moondream`), `make verify-local`. Para a suíte do servidor: Postgres local, `cd server && uv sync`, e **um banco de teste por agente** (`createdb matrix_test_a` etc.; `MATRIX_TEST_DATABASE_URL=postgresql+psycopg://…/matrix_test_a`). Sem ClickHouse e sem S3 os testes que os exigem pulam, e isso é esperado. Para sandbox real: `make sandbox-image` e rodar o worker **fora do compose** (`cd server && uv run matrix-worker` com `MATRIX_SANDBOX_IMAGES` apontando para `matrix-sandbox-inspect:0.3.293`); o socket do Docker não vai para o worker do compose (decisão do usuário).

## Regras que continuam valendo
- Tudo roda localmente, sem custo de deploy nem serviço pago (restrição do ciclo).
- Não tocar em `feat/ciclo3-antigravity` nem nas tarefas A1 a A4; integrar por merge, sem reescrever histórico.
- Commit por tarefa e por caminho (nunca `git add -A` com agentes em paralelo), sem segredos, esforço de subagente nunca acima de `high`.
- Dúvidas técnicas: decida a opção mais razoável e registre o motivo no commit ou na issue. **Só o Gate 2 (o PR para o `main`) espera o usuário.** Não abrir PR nem mexer no `main` sem o pedido dele.
- Cada lado move a própria issue no Linear (projeto "MATRIX · Ciclo 3 — tudo local", AND-43 a AND-55).

## Próximos passos
1. Conferir o lote 2 da auditoria; lançar o `audit-lead` e escrever `audit-servidor.md`.
2. Corrigir os CRITICAL e HIGH confirmados (e os MEDIUM baratos acima), com testes, e rodar a suíte completa e `ruff`.
3. Quando A3 e A4 estiverem Done: integrar `origin/feat/ciclo3-antigravity` por merge, auditar só o delta (web, SDK, CI), fechar o relatório final e **preparar** o PR sem abri-lo.
4. A rotina de 2 em 2 horas da sessão na nuvem (`trig_01QJk6V8pR58zj25DLBKJSG8`) será desativada quando a sessão local confirmar que assumiu; depois disso, se ela quiser rodadas automáticas, deve criar uma nova.
