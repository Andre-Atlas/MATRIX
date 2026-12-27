# MATRIX como app no Mac

Um app com ícone que liga o MATRIX ao abrir, mostra a tela em janela própria e desliga ao fechar. A decisão está no
[ADR-024](adr/024-app-do-mac.md).

## Instalar

```bash
make mac-app-install
```

Monta o app neste Mac e o copia para **Aplicativos** (ou para `~/Applications`, se a primeira não aceitar escrita). Precisa
só das ferramentas de linha de comando da Apple (`xcode-select --install`), do Docker e do `deploy/.env` já criado
([`docs/local.md`](local.md)). Não baixa nada, não pede conta de desenvolvedor e não muda nada no MATRIX.

Rode o comando da pasta onde o projeto vive: o app guarda esse caminho. Se a pasta mudar de lugar, use **MATRIX >
Escolher a pasta do MATRIX…**. Depois de um `git pull` que mexa em `apps/mac/`, feche o app e rode o comando de novo.

## O que acontece ao abrir

1. Roda `make start`: abre o Docker se ele estiver fechado e liga só o que falta. Com tudo desligado leva uns 20 segundos.
   A primeira vez demora mais, porque monta as imagens.
2. Confere que quem respondeu no endereço é o MATRIX e abre a tela. O login fica guardado no app, separado do navegador;
   com o Touch ID ligado, o app pede a digital em vez disso ([`docs/entrar.md`](entrar.md)).
3. Roda `make llm-up`, que abre o Ollama se ele estiver fechado. Sem o Ollama o MATRIX funciona, só que sem os modelos
   locais, e a barra da janela avisa.

O perfil leve (`MATRIX_LIGHT=1` no `deploy/.env`) vale aqui também.

## O que acontece ao fechar

**Fechar a janela, ou Command+Q, desliga o MATRIX** (`make stop`). Os dados ficam, e o Docker devolve a memória uns 6 minutos
depois. Se houver um trabalho em andamento, o app pergunta antes. Um trabalho interrompido volta para a fila e recomeça na
próxima abertura. Se um backup estiver rodando, o app espera ele terminar, tanto para ligar quanto para desligar.

Para fechar a janela e deixar o MATRIX ligado, escolha **MATRIX > Ao fechar > Deixar o MATRIX ligado**. É o caso de quem usa o
gateway, a ingestão de traces ou o servidor MCP sem a tela aberta: com o MATRIX desligado, nada disso responde.

Ao reiniciar ou desligar o Mac o app não roda o `make stop`. Se o Docker abre com o Mac, o MATRIX volta ligado com ele.

## Menu

| Item | Para quê |
|---|---|
| Ao fechar | desligar (padrão) ou deixar ligado |
| Ligar de novo com o código atual | `make start BUILD=1`: refaz as imagens; use depois de um `git pull` |
| Abrir no navegador | a mesma tela no navegador padrão (lá o login é outro) |

Links para fora do MATRIX abrem no navegador, e um arquivo baixado pergunta onde salvar.

## Quando algo dá errado

O app diz o que houve e o que fazer: Docker ausente ou que não respondeu, porta ocupada (com o nome do programa), disco do
Docker cheio, falta do `deploy/.env`, ou o serviço que não ligou. Os registros ficam em `~/Library/Logs/MATRIX/`:
`app.log` (o que o app fez) e `start.log` e `stop.log` (a última saída do `make`).

## Remover

Feche o app e arraste **MATRIX** de Aplicativos para o Lixo. Os dados e a pasta do projeto não são tocados.

## Para mexer no app

- `apps/mac/Sources/Core.swift` lê a saída do `make start` e escolhe a mensagem; `make mac-app-test` testa isso.
- `Stack.swift` chama o Makefile, `Runner.swift` roda o comando e `main.swift` tem a janela e o menu.
- `TouchID.swift` guarda e usa a chave da digital ([ADR-025](adr/025-manter-conectado-e-touch-id.md)).
- `Resources/splash.html` é a tela de abertura. Depois de mudar `icon.svg`, rode `python3 apps/mac/make_icon.py`.
- O workflow `mac-app` monta o app num Mac do GitHub e o abre e fecha com a web de verdade (em modo de demonstração) e um Docker de mentira (`apps/mac/Tests/e2e`).
