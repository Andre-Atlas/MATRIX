# MCP do MATRIX

O MATRIX como ferramenta do Claude, do Antigravity e do ChatGPT: você pergunta no chat ("o que falhou hoje?", "esse prompt novo melhorou?") e o agente consulta o MATRIX do seu Mac. As decisões estão no [ADR-023](adr/023-servidor-mcp-local.md).

> O MATRIX continua local, mas **o que o agente lê vai para o modelo dele, na nuvem** (Anthropic, Google ou OpenAI). Se um projeto tem dados que não podem sair do Mac, não crie a chave do MCP para ele.

## Ligar

Com o MATRIX no ar (`make start`; depois de um `git pull`, `make start BUILD=1`):

```bash
make mcp-key        # cria a chave e guarda em ~/.config/matrix/mcp.key
make mcp-connect    # liga aos programas instalados neste Mac
```

Assim o agente **só lê**. Para ele também criar (datasets, casos, prompts, experimentos), use `WRITE=1` nos dois:

```bash
make mcp-key WRITE=1
make mcp-connect WRITE=1
```

- Com mais de um projeto, o primeiro comando pede qual: `make mcp-key PROJECT="nome"`. O MCP vê só esse projeto.
- Rodar o `make mcp-key` de novo troca a chave e revoga a anterior. Não precisa ligar de novo.
- Para escolher os programas: `make mcp-connect CLIENTS=claude-code,antigravity`. Os nomes são `claude-code`, `claude-desktop`, `antigravity` e `chatgpt`.
- `make mcp-connect SHOW=1` só mostra o que seria gravado, e `REMOVE=1` tira o MATRIX dos programas.

O comando muda só a entrada `matrix` de cada configuração e guarda antes uma cópia do arquivo, com final `.antes-do-matrix-<data>`. Um arquivo que ele não entende fica como está.

## Em cada programa

| Programa | Onde fica | Depois de ligar |
|---|---|---|
| Claude Code (terminal ou aba Code do app) | `claude mcp add --scope user` (todas as pastas) | sessão nova e `/mcp` |
| Claude (app do Mac) | `~/Library/Application Support/Claude/claude_desktop_config.json` | feche com Cmd+Q e abra |
| Antigravity (app, IDE e CLI) | `~/.gemini/config/mcp_config.json` | atualize a lista em MCP Servers |
| ChatGPT (app do Mac) e Codex | `~/.codex/config.toml` | Settings > MCP servers e reinicie |

O ChatGPT e o Claude **no navegador ou no celular** não alcançam um MCP local: eles só aceitam servidor com endereço público, e o MATRIX não tem um. Use os aplicativos do Mac.

Na primeira vez que usa uma ferramenta, cada programa pede a sua permissão.

## O que ele faz

**Ler (sempre):**

| Assunto | Ferramentas |
|---|---|
| Saúde e visão geral | `matrix_status`, `overview`, `list_alerts` |
| Traces e conversas | `list_traces`, `get_trace`, `list_sessions`, `get_session` |
| Treino e modelos | `list_training_runs`, `get_training_run`, `compare_training_runs`, `list_models`, `get_model`, `get_lineage` |
| Avaliação | `list_experiments`, `get_experiment`, `list_datasets`, `get_dataset`, `benchmark_runs`, `safety_scans`, `drift_reports` |
| Prompts e gateway | `list_prompts`, `get_prompt`, `gateway_usage` |

**Criar (só com `WRITE=1`):**

| Ferramenta | O que cria |
|---|---|
| `create_dataset`, `add_dataset_item` | dataset e casos |
| `add_trace_to_dataset` | um caso a partir de uma chamada real |
| `score_trace` | uma nota num trace, marcada como dada por um modelo |
| `create_prompt_version` | uma versão de prompt, sem mudar a que está em produção |
| `create_experiment`, `rejudge_experiment` | um experimento nos modelos do Ollama, ou o novo julgamento de um |
| `run_playground` | a mesma pergunta a até 4 modelos locais |

Nenhuma apaga, sobrescreve ou promove. Isso continua na web.

## Exemplos de pedido

- "O que falhou no MATRIX nas últimas 24 horas, e por quê?"
- "Compare os dois últimos treinos e diga o que mudou nos parâmetros."
- "Pegue os traces com erro de hoje, transforme em casos no dataset *regressão* e rode o prompt atual contra uma versão nova."
- "Quanto cada modelo custou nesta semana?"

## Se não funcionar

| Mensagem | O que fazer |
|---|---|
| `MATRIX is not answering` | `make start` |
| `no MATRIX API key` ou `answered 401` | `make mcp-key` |
| `answered 403` numa ferramenta que cria | `make mcp-key WRITE=1` |
| `a imagem da API é antiga` | `make start BUILD=1` |
| `agy --print` não responde: sem tela ele nega o que não foi liberado antes | `--settings '{"permissions":{"allow":["mcp(matrix/list_traces)"]}}'`, com cada ferramenta que ele pode usar |
| O programa não acha o servidor | a pasta do MATRIX mudou de lugar? Rode `make mcp-connect` de novo |

Outro programa que aceite MCP por stdio também serve: o comando é o caminho completo de `apps/mcp/.venv/bin/matrix-mcp`, com `--write` se quiser. Variáveis opcionais: `MATRIX_ENDPOINT` (só endereço deste computador; padrão `http://127.0.0.1:8000`), `MATRIX_API_KEY_FILE` e `MATRIX_API_KEY`.

## Desenvolvimento

O código fica em `apps/mcp`, com o SDK oficial (`mcp`). Os testes sobem a API e o worker de verdade, em SQLite, e falam com o servidor por um cliente MCP:

```bash
(cd server && uv sync) && cd apps/mcp && uv sync && uv run pytest -q
```
