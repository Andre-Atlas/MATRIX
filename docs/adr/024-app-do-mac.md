# ADR-024: app do Mac em Swift, com o WebKit do sistema

Status: aceito · 2026-12-27

## Contexto
O dono pediu para abrir o MATRIX pelo ícone, como um app tradicional que inicia tudo. O projeto roda só no MacBook dele, sem custo, e já houve um ciclo inteiro para deixá-lo leve. `make start` e `make stop` já ligam e desligam a stack.

## Decisão
1. **Swift, AppKit e `WKWebView`, montado no próprio Mac.** Três arquivos de janela e processo e um de lógica, compilados com `swiftc`. O app instalado tem menos de 1 MB e não traz navegador nem runtime.
2. **Sem conta da Apple.** Assinatura ad hoc: um app montado na máquina não passa pela quarentena do Gatekeeper.
3. **O Makefile continua o dono da lógica.** O app chama `make start`, `make stop`, `make llm-up` e `make jobs-running`, lê a saída e a traduz. Nada de `docker compose` no app.
4. **Fechar desliga.** É o que devolve a memória, e reabrir leva uns 20 s. Com trabalho em andamento ele pergunta; uma opção do menu deixa ligado.
5. **A página não manda no app.** Os botões da tela de abertura só valem vindos do arquivo local do app, e só a origem de `MATRIX_WEB_ORIGIN` abre na janela. O resto vai para o navegador. (Mudou no [ADR-025](025-manter-conectado-e-touch-id.md): a página pode pedir a assinatura do Touch ID.)

## Alternativas consideradas

| Forma | Peso | O que exige | Por que não |
|---|---|---|---|
| **Swift + WebKit** (escolhida) | menos de 1 MB; o WebKit já está no sistema | ferramentas de linha de comando da Apple, que o `make` já usa | |
| Electron | centenas de MB em disco e um Chromium próprio em memória | npm e atualizações de segurança frequentes | o mais pesado, para mostrar uma página que já é web |
| Tauri | alguns MB, também com WebKit | Rust e dependências de crates | mais uma linguagem e uma cadeia de pacotes, sem ganho num app só para Mac |
| Safari, "Adicionar ao Dock" | nenhum | nada | só abre a página: não liga o Docker nem a stack |
| Atalho em AppleScript que abre o navegador | nenhum | nada | sem janela própria, sem progresso e sem saber quando foi fechado |

## Consequências
- O WebKit não é o motor dos testes de navegador do CI (Chromium). Uma diferença de tela aparece primeiro no app.
- As mensagens dependem do texto que o Docker e o `make start` imprimem. Um texto novo cai na mensagem genérica, com os detalhes.
- O app só vale no Mac onde foi montado: guarda o caminho da pasta do projeto.
- Com o padrão de desligar ao fechar, o gateway, a ingestão e o servidor MCP param junto.
