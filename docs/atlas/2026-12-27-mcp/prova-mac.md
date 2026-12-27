# Prova do MCP no Mac (27/12/2026)

Guia: `docs/mcp.md` (PR #177, já no main). MATRIX no `main`, `make start BUILD=1` (no ar em 22 s), Mac M5 Pro. Esta página não traz conteúdo de traces nem a chave.

## O que foi ligado

- **Chave:** `make mcp-key WRITE=1 PROJECT='V1 ciclo9'`, guardada em `~/.config/matrix/mcp.key` (modo 600). Havia 5 projetos; o mais recente (`verify-scope-…`, 26/12) é de teste, então usei o `V1 ciclo9` (7 traces, o último de 24/12; os outros: `C8 conferencia` com 1 trace de 19/12 e dois projetos sem traces).
- **`make mcp-connect SHOW=1`** mostrou os caminhos corretos; depois `WRITE=1`.
- **Claude (app):** `~/Library/Application Support/Claude/claude_desktop_config.json` gravado, com cópia `.antes-do-matrix-<data>`. Conferido: só `mcpServers.matrix` mudou (o resto do arquivo é igual).
- **Antigravity:** `~/.gemini/config/mcp_config.json` gravado, com cópia. Só `matrix` mudou; o servidor `slack` que já estava segue igual.
- **Claude Code:** o `make mcp-connect` não achou o `claude` no PATH ("não encontrei neste computador"). O binário está dentro do app Claude (`…/claude-code/2.1.358/…/claude.app/Contents/MacOS/claude`); rodei `make mcp-connect WRITE=1 CLIENTS=claude-code` com um link para ele só no PATH do comando. Antes fiz uma cópia manual de `~/.claude.json` (`.antes-do-matrix-manual`). Só `mcpServers.matrix` entrou. `claude mcp list` mostra `matrix … ✔ Connected`.
- **ChatGPT/Codex:** não instalado (sem `codex`, sem `~/.codex`, sem app). Nada foi gravado.

## Resultado por programa

| Programa | Resultado |
|---|---|
| Claude Code | Registrado e **conectado** (`claude mcp list`). **A pergunta não foi respondida pelo `claude -p`:** o login do Claude Code expirou ("this login reached its time limit… run `claude auth login`"), e eu não faço login. Falta o André rodar `claude auth login` e repetir; enquanto isso, provei o servidor direto (abaixo). |
| Claude (app) | Configuração gravada e válida. **Falta abrir à mão:** Cmd+Q no app, abrir e conferir o MATRIX em Configurações > Conectores. Não testei dentro do app. |
| Antigravity (`agy`) | **Funcionou.** `agy --print` com permissão só para `matrix_status` e `list_traces` (via `--settings`, que não grava nada) respondeu: MATRIX pronto (`database`, `clickhouse`, `api_key` ok), 7 traces nos últimos 7 dias, 1 com `status=error` (o mesmo id da API). |
| ChatGPT/Codex | Não instalado: nada a testar. Falta instalar o Codex ou o app e rodar `make mcp-connect`. |

## Conferência com a API (servidor MCP falado direto, por stdio)

- `list_traces(since=7d)`: 7 traces, **os mesmos ids** que `GET /api/v1/traces` devolve para o projeto; status: 6 `ok` e 1 `error`. `status=error` devolve 1.
- O erro: um span `gateway.chat_completions` com `model_not_allowed` (modelo local não permitido), duração de 1 ms. `get_trace` abriu o trace sem problema.
- O servidor expõe 31 ferramentas (com `--write`).

## Criar pelo MCP

- `create_dataset` "mcp-prova" e `add_dataset_item` com 1 caso; `create_experiment` com a variante `qwen2.5:0.5b` e a métrica `contains`.
- O experimento terminou em 0,6 s (`done`, 1 célula, 0 falhas, `simulated: false`). A nota é 0 (`contains` = 0,0): o modelo de 0,5 B respondeu errado à pergunta de teste. Isso mostra que a avaliação roda de verdade; não é falha do MCP.
- A API devolve o dataset na lista e o experimento como `done` com esse resumo.
- **Na web:** não consegui abrir a tela. O login do app é do André, e o usuário de teste de antes foi recusado (401) neste banco. A rota `/experiments` responde 307 (pede login). Falta abrir `/experiments` e `/datasets` logado e conferir "mcp-prova" e "mcp-prova-exp".

## Tempos (servidor `matrix-mcp`, 20 chamadas cada, no Mac)

| Medida | p50 | p95 | máximo |
|---|---:|---:|---:|
| Partida + `initialize` | 0,51 s | | |
| `matrix_status` | 9 ms | 21 ms | 39 ms |
| `list_traces` (7 dias, 20) | 12 ms | 13 ms | 15 ms |
| `list_traces` (100) | 11 ms | 11 ms | 11 ms |

O tempo do modelo na nuvem fica fora destes números.

## Problemas

1. `claude -p`: login do Claude Code expirado, não respondeu (e não fiz login).
2. `make mcp-connect` não acha o Claude Code quando o `claude` só existe dentro do app Claude (fora do PATH); precisei apontar o PATH. Vale o guia dizer isso.
3. `agy --print` sem permissão prévia recusa a ferramenta MCP ("headless mode cannot prompt"); funcionou com `--settings '{"permissions":{"allow":["mcp(matrix/matrix_status)","mcp(matrix/list_traces)"]}}'`.
4. A conferência na web e o teste dentro do app Claude ficaram pendentes (login e Cmd+Q são do André).

## Estado final

MATRIX no ar (`make start BUILD=1`, opcionais como estavam), chave e entradas `matrix` ligadas, dataset e experimento "mcp-prova" criados (nada apagado).
