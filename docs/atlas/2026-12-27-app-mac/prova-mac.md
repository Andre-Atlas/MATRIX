# Prova do app do Mac (27/12/2026)

Guia: `docs/app-mac.md` (PR #178). Mac M5 Pro, macOS 27.3, Xcode 27.3, `main` com a montagem corrigida (PR #180) e o reconhecimento do título real (PR #184). Registro completo em `registros/app.log` (as 3 primeiras linhas são da tentativa anterior, antes do #184).

## Resultado: passou, menos as fotos

| Passo | Resultado |
|---|---|
| 1. `make mac-app-test` | **Passou** ("testes ok"). |
| 1. `make mac-app-install` | **Passou:** montado (416 KB) e instalado em `/Applications/MATRIX.app`, substituindo a versão anterior. |
| 2. Desligar tudo | **Passou:** `make stop` (0 contêineres, nenhum de outro projeto), Docker Desktop fechado (0 processos, VM parada). O Ollama continuou aberto, como combinado. |
| 3. `open -a MATRIX`, Docker fechado | **Passou:** `ready seconds=12`, `models ok=true`, `page /login Sign in · MATRIX true true`. O Docker Desktop foi aberto pelo app. |
| 3. Limite do ClickHouse | **3 GiB** com o app aberto (`HostConfig.Memory` = 3 221 225 472; `docker stats`: 676 MiB de 3 GiB). O perfil leve continuou valendo. |
| 4. Tela parada há 1 min | **Passou** (medidas abaixo). |
| 5. Fechar (`quit app`) | **Passou:** resposta "Cancelado pelo usuário" (normal), `stopped ok=true seconds=2`, 0 contêineres do MATRIX, os 20 volumes iguais aos de antes, app fechado. |
| 6. Abrir de novo, Docker ligado | **Passou:** `ready seconds=10`, `models ok=true`, `page /login … true true`; limite de 3 GiB; fechado com `stopped ok=true seconds=2`, 0 contêineres, volumes iguais. |
| 7. Restaurar | **Feito:** app instalado, MATRIX ligado em perfil leve (ClickHouse com 3 GiB), Prometheus, backup-status e RustFS religados, agendamento do backup ativo. |

## Tempos de abertura

| Abertura | `ready seconds` |
|---|---:|
| Tudo desligado, Docker Desktop fechado (o app abre o Docker) | 12 s |
| Docker já ligado, MATRIX desligado | 10 s |

## Memória e CPU com a tela parada (1 min depois de pronta, tela de login)

| Processo | Memória (`top`, footprint) | RSS (`ps`) | CPU |
|---|---:|---:|---:|
| MATRIX (o app) | 32 MB | 107 MB | 0,0 % |
| WebKit WebContent (página) | 36 MB | 50 MB | 0,0 % |
| WebKit WebContent (página) | 29 MB | 34 MB | 0,0 % |
| WebKit WebContent (outro) | 7,4 MB | 19 MB | 0,0 % |
| WebKit GPU | 12 MB | 25 MB | 0,0 % |
| WebKit Networking | 5,6 MB | 15 MB | 0,0 % |
| **Soma do app e do WebKit dele** | **cerca de 122 MB** | **cerca de 250 MB** | **0,0 %** |

Os cinco processos WebKit são os que nasceram junto com o app (cerca de 2 min de vida); os outros processos WebKit do Mac, de apps abertos há dias, ficaram de fora. O app e o WebKit não foram medidos fora da tela de login, porque o login é do André.

## O que não deu para fazer

- **Fotos** da abertura e da tela pronta: o macOS não deixou (`screencapture`: "could not create image from display").
- Ver o app depois do login: não digitei senha.
