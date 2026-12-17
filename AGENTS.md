<!-- ATLAS:BEGIN -->
## ATLAS: orquestração de agentes

Este projeto usa o ATLAS. Em todo pedido que vá produzir ou alterar código, design,
arquitetura ou um relatório de auditoria, carregue primeiro o skill `atlas-maestro`
e siga o fluxo dele: declarar a linha de classificação, rodar as fases do tamanho
declarado e respeitar os dois gates (spec + plano, e integração).

- Perfil: `web`
- Lanes instaladas: design, arquitetura, auditoria
- Stacks: react, python
- Manifesto completo: `.atlas/atlas.json`
- Artefatos de trabalho (spec, plano, ledger, revisões): `docs/atlas/` do projeto
- Subagentes por tarefa: modelo (haiku a opus) e esforço pela complexidade, via `atlas-dispatch`; esforço máximo `high`

No Antigravity: delegar a um agente é `invoke_subagent` com o nome do agente de
`.agents/agents/`; a lista de tarefas é um artefato do tipo task. A tradução completa
das ferramentas citadas pelos skills está em `references/antigravity.md`, dentro do
skill `atlas-maestro`. Os dois gates continuam valendo: pare e peça aprovação.

Este bloco é gerado pelo instalador do ATLAS. Edite fora dos marcadores.
<!-- ATLAS:END -->

## Versionamento local

O versionamento deste projeto é feito no git desta pasta (`~/MATRIX`), não na nuvem.

- Claude e Antigravity trabalham nesta mesma pasta, no branch `feat/ciclo3-antigravity`. Commit local é a entrega: o outro lado já o enxerga.
- Sem `git push`, sem `git pull` e sem PR. O push do `origin` está desativado neste clone; só o usuário religa.
- Não troque de branch nem use `stash`, `reset` ou `checkout` de arquivos sem combinar: a árvore de trabalho é compartilhada.
- Commit por caminho (nunca `git add -A`) e deixe no índice só o que é seu.

## Retomada (passagem de bastão)

Trabalho em andamento no branch `feat/ciclo3-antigravity`. Estamos no **ciclo 3 (tudo local)**.
Antes de agir, leia `docs/atlas/2026-11-27-ciclo-local/divisao.md` (quem faz o quê, ordem e regras
de convivência) e `docs/atlas/2026-11-27-ciclo-local/plan.md`. O estado do ciclo anterior e como
religar o ambiente está em `docs/atlas/2026-11-17-reconciliacao/HANDOFF.md`. Não abra PR nem mexa
no `main` sem o usuário pedir.

- **Antigravity:** tarefas A1 a A4 em `docs/atlas/2026-11-27-ciclo-local/tasks/A*.md`, no branch
  `feat/ciclo3-antigravity`. Faça A1 e A2 já; A3 e A4 só
  depois das dependências.
- **Claude:** tarefas C1 a C9 (backend de segurança, motores, migração 0010, auditoria final).
- Linear: projeto "MATRIX · Ciclo 3 — tudo local" (AND-43 a AND-55). Cada lado move a própria issue.
- Modelos no Antigravity: `haiku→flash`, `sonnet/opus→pro`; esforço não tem equivalente.
- Migrações: agentes em paralelo só escrevem fragmentos em `server/migrations/fragments/`.
- Um banco de teste por agente; commits convencionais, por caminho (nunca `git add -A`); sem segredos.

## Perguntas Interativas (Checkbox & Multicheck)

Sempre que precisar consultar o usuário para decisões de escopo, arquitetura, design ou priorização entre opções, **use obrigatoriamente a ferramenta interativa de perguntas com opções/checkbox (`ask_question`)**, com `is_multi_select: true` quando múltiplas seleções forem válidas. Evite listas de perguntas em texto simples.
