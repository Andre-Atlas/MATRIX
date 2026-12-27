# ADR-023: servidor MCP local por stdio, com leitura por padrão

Status: aceito · 2026-12-27

## Contexto
O dono quer que os agentes que usa (Claude, Antigravity e ChatGPT) consultem e operem o MATRIX sem abrir a tela. O projeto roda inteiro no Mac dele, sem custo e sem serviço externo. Não havia servidor MCP no repositório; a API `/api/v1` já cobre o que as telas fazem, com chaves por projeto e escopos (`ingest`, `read`, `write`).

## Decisão
1. **stdio, e não HTTP.** `apps/mcp` é um programa que o cliente inicia como processo filho. Nenhuma porta é aberta, e não há o que publicar. Os três clientes aceitam stdio: Claude Code e o app Claude, Antigravity, e o app ChatGPT do Mac com o Codex, que dividem a mesma configuração.
2. **Um cliente da API, sem acesso ao banco.** Autenticação, papéis, cotas e auditoria continuam no servidor. O endereço precisa ser loopback, sem exceção por variável; o cliente HTTP ignora proxy e não segue redirecionamento, para a chave não ir a outro lugar.
3. **Leitura por padrão, em duas travas.** As ferramentas que criam só aparecem com `--write`, e a chave só escreve se foi criada com esse escopo.
4. **Nada apaga, sobrescreve ou promove.** As que criam só acrescentam: dataset, caso, nota, versão de prompt sem label, experimento, playground e novo julgamento. Pôr um prompt ou um modelo em produção continua sendo ato da pessoa, na web.
5. **Só modelo local.** Experimentos e playground vão sempre com `provider: ollama`; o agente não escolhe provedor, então não há como gerar custo.
6. **A chave fica num arquivo só do dono** (`~/.config/matrix/mcp.key`, 0600; recusado se outros lerem). A configuração dos clientes guarda só o caminho do programa.
7. **SDK oficial (`mcp`, série 2).** É a única dependência nova; o cliente da API é o `httpx`, já usado no projeto. Os esquemas das ferramentas saem sem `$ref` nem `anyOf`, porque são lidos também por Gemini e GPT.

## Alternativas consideradas
- **HTTP no compose:** serviria a um cliente na web, mas pede porta, autenticação própria e, para o ChatGPT na web, um endereço público. Contraria o uso local.
- **Gerar as ferramentas do OpenAPI:** são perto de 180 rotas, com respostas grandes demais para um modelo e exclusões no meio. Uma lista curta, com nomes de tarefas e respostas cortadas, funciona melhor.
- **SDK Python do MATRIX como base:** traria o OpenTelemetry e outros pacotes para fazer chamadas `GET`.
- **SDK em TypeScript:** a suíte e o servidor são em Python, e o `uv` já é pré-requisito.

## Consequências
- O MATRIX não sai do Mac, mas **o que uma ferramenta responde vai para o modelo do cliente**, que roda na nuvem de quem o fornece. Quem não quer isso num projeto não liga o MCP a ele: a chave vê um projeto só.
- O texto de um trace pode trazer instruções escritas por outros. O servidor avisa o modelo de que aquilo é dado, e o pior caso com `--write` é uma linha a mais, nunca uma perda.
- ChatGPT e Claude pelo navegador ou celular não alcançam este servidor.
- Apagar, promover e mudar regras ficam fora. Entram só por decisão do dono.
