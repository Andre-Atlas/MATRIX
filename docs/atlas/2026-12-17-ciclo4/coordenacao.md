# Coordenação do ciclo 4: sessão do Mac e sessão da nuvem

Desde 2026-12-18 o ciclo 4 anda em duas frentes do Claude, para não travar quando uma delas bate o limite de uso:

- **Mac:** sessão "MATRIX: Unified ML/LLMOPS", no Mac do André, com Ollama local. Trabalha no branch `feat/ciclo4`.
- **Nuvem:** sessão do Claude Duet na nuvem. O ambiente só deixa ela empurrar para `claude/project-thread-8yeo81`, que sai de `feat/ciclo4`.

O Linear é o quadro comum. O git é a passagem do trabalho. Nenhuma das duas abre PR para o `main` nem faz merge nele: isso é o Gate 2 (Z1), do André.

## Protocolo

1. **Antes de pegar uma issue**, leia os comentários dela no Linear e o `git log` dos dois branches (`origin/feat/ciclo4` e `origin/claude/project-thread-8yeo81`). Não pegue uma issue que a outra frente assumiu e não liberou.
2. **Ao pegar**, comente na issue: `Assumida por: Mac` (ou `Nuvem`), o branch e a data. Mova para In Progress.
3. **Commit e push cedo.** Cada item revisado vira commit e push na hora, sem esperar a leva inteira. Trabalho pela metade também sobe: num commit `wip(<item>): ...` quando a sessão perceber que vai parar (aviso de limite, fim do turno longo, troca de máquina). Trabalho que só existe no disco de uma máquina não existe para a outra.
4. **Ao parar**, comente na issue: `Parada: <Mac|Nuvem>`, o que ficou pronto, o branch e o último commit, o que falta e o próximo passo, e se há trabalho local sem push (e onde).
5. **Ao retomar**, cada frente traz o branch da outra antes de começar:
   - Mac: `git fetch origin claude/project-thread-8yeo81 && git merge --no-edit FETCH_HEAD` em `feat/ciclo4`, depois `git push`.
   - Nuvem: `git fetch origin feat/ciclo4 && git merge --no-edit FETCH_HEAD` no seu branch, depois `git push`.
   Conflito se resolve mantendo as duas mudanças e vira linha `Ruling:` no ledger.
6. **Donos por arquivo.** A frente que assumiu uma issue é dona dos arquivos dela até liberar. A outra frente não edita esses arquivos; se precisar, comenta na issue e espera, ou entrega um patch pequeno no comentário.
7. **O que fica com cada frente.**
   - Só o Mac: o que precisa do Ollama local, do Docker do Mac ou do macOS (V2, testes `engines` live, V3).
   - Nuvem de preferência: servidor e web que rodam sem o Mac (pytest com PostgreSQL e ClickHouse, Vitest, Playwright em modo mock), auditorias e revisões.
   - Z1 e o PR do Gate 2: preparados por qualquer frente; o PR só abre com o sim do André.
8. **Decisões técnicas** cada frente toma sozinha e registra no `ledger.md` como `Ruling:`. Só o Gate 2 para no André.

## Estado em 2026-12-18 20h (SP)

| Issue | Item | Com quem | Observação |
|---|---|---|---|
| AND-60 | R2 | Mac | em curso no disco do Mac, sem push |
| AND-61 | R3 | Mac | terminado no disco do Mac, sem push |
| AND-67 | M1 | Mac | código e testes prontos no disco do Mac, sem push |
| AND-58 | E3 | Mac | em curso no disco do Mac, sem push |
| AND-68 | M2 | Mac | em curso no disco do Mac, sem push |
| AND-64 | V1 | Mac | em curso no disco do Mac, sem push |
| AND-65 | V2 | Mac | backlog, precisa do Mac |
| AND-69 | Z1 | Nuvem (pré-auditoria) | nuvem audita o que já está em `feat/ciclo4` (E1, E2, R1, R4, R5, V3); o resto entra quando o Mac empurrar |
