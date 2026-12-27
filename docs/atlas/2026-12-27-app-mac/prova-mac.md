# Prova do app do Mac (27/12/2026)

Guia: `docs/app-mac.md` (PR #178). Mac M5 Pro, macOS 27.3, Xcode 27.3, `main` com a montagem corrigida (PR #180).

## Resumo

| Passo | Resultado |
|---|---|
| 1. `make mac-app-test` | **Passou** ("testes ok", 3,6 s). A primeira tentativa, antes do PR #180, falhou com "unable to load standard library"; agora não. |
| 1. `make mac-app-install` | **Passou:** montado (416 KB) e instalado em `/Applications/MATRIX.app` em 4,7 s. Os 20 volumes do Docker são os mesmos antes e depois. |
| 2. Desligar tudo | **Passou:** `make stop`, nenhum contêiner de outro projeto (`docker ps` vazio), Docker Desktop fechado (nenhum processo `Docker.app`, VM parada). O Ollama **não fechou**: o `osascript quit` respondeu "Cancelado pelo usuário" e o app continuou aberto (2 processos); `ollama ps` estava vazio. |
| 3. `open -a MATRIX` | **FALHOU.** O app mostrou "Outro programa está usando o endereço do MATRIX" 13 s depois de abrir. Sem `ready seconds`, sem `page`, sem `models ok=true`. |
| 4 a 6 | **Não rodaram** (dependem do passo 3). |
| 7. Restaurar | Feito: app instalado, MATRIX ligado, opcionais religados, mesmos volumes. |

## O que falhou, e por quê

`app.log` (completo em `registros/app.log`):

```
2026-12-27T04:03:05Z starting folder=/Users/andreatlas/MATRIX rebuild=false
2026-12-27T04:03:18Z failed Outro programa está usando o endereço do MATRIX
```

- O `make start` que o app rodou **deu certo** (`start.log`: "MATRIX no ar em 13 s", todos os contêineres `Healthy`; o Docker Desktop foi aberto pelo app). Quem falhou foi a conferência seguinte.
- Essa conferência está em `apps/mac/Sources/main.swift` (`checkAndOpen`, linha 88): ela baixa `/login` e exige que a página contenha `<title>MATRIX`. A página real tem `<title>Sign in · MATRIX</title>`, então a conferência nunca acha o MATRIX e mostra o erro de "outro programa na porta", mesmo com o MATRIX respondendo (`curl http://localhost:3000/` dá 307 para `/login`, e `/login` devolve 200).
- Quem escuta as portas 3000 e 8000 é o `com.docker.backend`, o repasse de portas do próprio Docker, como esperado; não havia outro programa.

É um defeito do app (a regra do título), não do Docker nem do MATRIX. Não contornei: não mudei o código nem o título da página.

## O que o app já provou

- Abrir com tudo desligado, inclusive o Docker Desktop fechado: o app abriu o Docker sozinho e o `make start` terminou em 13 s.
- Fechar (`osascript -e 'quit app "MATRIX"'`, resposta "User canceled" normal): `app.log` registra `stopped ok=true seconds=2` e nenhum contêiner ficou ligado.

## O que não deu para verificar

- Tempos de abertura (`ready seconds`), a linha `page`, `models ok=true`, memória e CPU do app e dos processos WebKit parado, e a abertura com o Docker já ligado.
- O limite de 3 GiB do ClickHouse durante a abertura pelo app (conferi só depois de religar pelo `make start`: 3 GiB, perfil leve valendo).
- Fotos da abertura e da tela pronta: o macOS não deixou (`screencapture`: "could not create image from display").
- O login: é do André; não digitei senha.

## Estado final

App instalado em `/Applications/MATRIX.app`, MATRIX ligado em perfil leve (ClickHouse com 3 GiB), Prometheus, backup-status e RustFS religados, agendamento do backup ativo, 20 volumes iguais aos de antes. O Ollama segue aberto.

## O que falta

Ajustar a conferência do app para aceitar o título real (por exemplo `MATRIX` em qualquer posição do `<title>`), refazer o `make mac-app-install` e repetir os passos 3 a 6.
