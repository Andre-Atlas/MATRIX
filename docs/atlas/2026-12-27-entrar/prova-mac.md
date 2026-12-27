# Prova no Mac: manter conectado e Touch ID no app (27/12/2026)

Guia: `docs/entrar.md`. Decisão: ADR-025. PR #186, já no `main`. Mac M5 Pro, macOS 27.3, Xcode 27.3. Não entrei com a conta do André, não usei senha e não toquei no Touch ID.

## Resultado com o dono

Em 27/12, de manhã, o André ligou o Touch ID no app e reabriu: **o app pediu a digital e entrou**. A chave funciona, então, com a
assinatura ad hoc. O erro `-25308` do passo 6 veio da forma como o teste rodou, sem ninguém no Mac; o mais provável é a tela
bloqueada, porque a chave só pode ser criada com o Mac desbloqueado. Essa causa não foi provada.

## Resumo

| Passo | Resultado |
|---|---|
| 1. Fechar o app | **Feito.** Estava aberto; `osascript quit` respondeu "Cancelado pelo usuário" (normal), sem aviso de trabalho em andamento, e o log registrou `stopped ok=true seconds=2`. |
| 2. `main` e volumes | **Feito.** `main` no merge do #186. 20 volumes do Docker anotados. |
| 3. `make start` e `make backup` | **Passou.** `make start` em 10 s. Backup `backups/20261227T063011Z` em 8,7 s, 652 KB, `make backup-verify`: "4 arquivos conferem com o manifesto". O backup não tem `rustfs.tar.gz` (o RustFS estava desligado depois do `make stop` do app; o anterior, com ele ligado, tinha). |
| 4. `make start BUILD=1` e migração 0029 | **Passou.** Em 17 s. `alembic_version`: `0028` antes, **`0029`** depois (`20261227_0029_login_mac.py`). Perfil leve valendo: ClickHouse com 3 GiB. |
| 5. `make mac-app-test` e `make mac-app-install` | **Passaram.** "testes ok"; app montado (512 KB, assinatura ad hoc) e instalado em `/Applications/MATRIX.app` em 3,2 s. |
| 6. `MATRIX --check-touch-id` | **Falhou** (abaixo). |
| 7. Abrir o app | **Passou.** `ready seconds=9`, `models ok=true`, `page /login Sign in · MATRIX true true`. A página `/login` de `http://localhost:3000` tem **"Keep me signed in"**. |
| 8. Restaurar | **Feito.** Prometheus, backup-status e RustFS religados, perfil leve, os 20 volumes iguais aos de antes, MATRIX no ar e o app aberto. |

## Passo 6: a saída

```
$ /Applications/MATRIX.app/Contents/MacOS/MATRIX --check-touch-id
touch-id: falhou ao criar a chave: NSOSStatusErrorDomain=-25308
```

O esperado era `touch-id: ok`. O código `-25308` é `errSecInteractionNotAllowed` (a Segurança do macOS recusou criar a chave porque não pôde interagir). A chamada levou 0,2 s e não pediu dedo.

O que se sabe:

- O app está assinado **ad hoc** (`codesign`: `Signature=adhoc`, `flags=0x2(adhoc)`, `TeamIdentifier=not set`); não há identidade de assinatura neste Mac (`security find-identity`: 0).
- A chave é criada em `apps/mac/Sources/TouchID.swift` com `SecAccessControlCreateWithFlags(… kSecAttrAccessibleWhenUnlockedThisDeviceOnly, [.privateKeyUsage, .biometryCurrentSet])`.
- Rodei o comando a partir do shell do assistente (uma sessão do Claude), não do Terminal do André ou do próprio ícone do app. O `-25308` costuma sair quando o processo não está numa sessão de tela em primeiro plano; **não** testei isso (seria só repetir de outro lugar), então não sei se a causa é essa ou a assinatura ad hoc.
- O arquivo da chave (`~/Library/Application Support/MATRIX/touch-id.json`) não existe: nenhuma chave foi criada.

Não contornei: não mudei o código, a assinatura nem a forma de rodar. **Falta:** o André rodar a mesma linha no Terminal dele (e, se der o mesmo erro, o problema é a assinatura ad hoc com este macOS).

## Tempos

| O quê | Tempo |
|---|---:|
| `make start` (stack ligada, sem build) | 10 s |
| `make backup` | 8,7 s |
| `make start BUILD=1` (com a migração 0029) | 17 s |
| `make mac-app-install` | 3,2 s |
| Abertura do app (`ready seconds`) | 9 s |

## O que não fiz (é do André)

Entrar na conta, ligar "manter conectado", ligar o Touch ID, e conferir o login com o dedo.
