# Divisão do ciclo 3: Claude × Antigravity

Projeto no Linear: **MATRIX · Ciclo 3 — tudo local** (time `AND`). Plano: [plan.md](plan.md). Regra do ciclo: tudo roda localmente, sem custo de deploy.

## Tarefas

| Chave | Tarefa | Quem | Depende de |
|---|---|---|---|
| AND-43 | C1 · fechar L8 (verificação por módulo, MEDIUM nº 21) | Claude | — |
| AND-44 | C2 · fechar L7 `/data-sets` (verificação ampla) | Claude | — |
| AND-45 | C3 · revisão de segurança da exceção de egress local | Claude | — |
| AND-48 | C4 · L2 gateway (Ollama, SSE, chaves `mxv_`) | Claude | AND-45 |
| AND-49 | C5 · L3 benchmarks reais (lm-eval, VLMEvalKit) | Claude | AND-45 |
| AND-50 | C6 · L4 sandboxes (Inspect AI no Docker) | Claude | AND-45 |
| AND-51 | C7 · L6 safety com alvo real | Claude | AND-48 |
| AND-52 | C8 · montar a migração 0010 | Claude | AND-43, 44, 48, 49, 50 |
| AND-55 | C9 · L12 auditoria final, relatório, PR (Gate 2) | Claude | AND-51, 52, 54, 46, 47 |
| AND-46 | A1 · L5 vetores reais ([A1](tasks/A1-vetores.md)) | Antigravity | — |
| AND-47 | A2 · L10 infra local no Mac ([A2](tasks/A2-infra-mac.md)) | Antigravity | — |
| AND-53 | A3 · L9 web e SDK ([A3](tasks/A3-web-sdk.md)) | Antigravity | AND-44, 48, 49, 50 |
| AND-54 | A4 · L11 testes e CI ([A4](tasks/A4-testes-ci.md)) | Antigravity | AND-53 |

## Ordem

1. Claude: C1, C2, C3. Antigravity: A1, A2.
2. Claude: C4, C5, C6.
3. Claude: C7, C8. Antigravity: A3.
4. Antigravity: A4.
5. Claude: C9. O PR só abre com o OK do usuário (Gate 2).

## Regras de convivência

- O Antigravity trabalha no branch **`feat/ciclo3-antigravity`**, criado a partir de `ccr-9443eae6-fk5867`.
- O Claude integra esse branch antes de C8 e de C9. Nenhum dos dois reescreve o histórico do outro.
- Migrações só como fragmento em `server/migrations/fragments/`. Quem monta a `0010` é o Claude (C8).
- Um banco de teste por agente (`matrix_test_a` a `matrix_test_d`). Nunca compartilhar.
- Commit por tarefa, adicionando por caminho (nunca `git add -A`), sem push (versionamento local, ver `AGENTS.md`), sem segredos.
- Cada lado move a própria issue no Linear (In Progress, In Review, Done).
- Não abrir PR nem mexer no `main` sem o usuário pedir.
