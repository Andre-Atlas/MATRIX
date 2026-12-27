# Prova do app do Mac (27/12/2026)

Guia: `docs/app-mac.md` (PR #178, já no main). Mac M5 Pro, macOS 27.3, `main` atualizado.

## Resultado: parou no passo 1

`make mac-app-test` falhou ao compilar, antes de montar o app:

```
swiftc -module-name MATRIXTests -o apps/mac/build/tests apps/mac/Sources/Core.swift apps/mac/Tests/main.swift
<unknown>:0: error: unable to load standard library for target 'arm64-apple-macosx27.3.0'
make: *** [mac-app-test] Error 1
```

O erro não vem do código do MATRIX: um `print(1)` de uma linha, compilado com `swiftc` fora do projeto, dá o mesmo erro. O ambiente é:

- `xcode-select -p` aponta para `/Applications/Xcode.app/Contents/Developer`; Xcode 27.3 (build 27C47), `swiftc` 6.4.4 (swift-driver 1.168.6), alvo `arm64-apple-macosx27.3.0`.
- O SDK do Xcode (`xcrun --show-sdk-path`) é o `MacOSX.sdk` dentro do Xcode. As ferramentas de linha de comando (`/Library/Developer/CommandLineTools`) também estão instaladas, com SDKs 26, 26.5 e 27.3.

Ou seja, o compilador do Xcode instalado não encontra a biblioteca padrão do Swift para o macOS 27.3. Não tentei contornar (trocar `DEVELOPER_DIR`, `SDKROOT` ou `xcode-select`), porque isso muda a máquina além do combinado.

## O que ficou sem prova

`make mac-app-install`, o desligar tudo, abrir e fechar o app, os tempos de abertura, a memória parada e a abertura com o Docker já ligado. Nada disso rodou.

## O que se sabe do estado

- O app **não foi instalado** (`/Applications/MATRIX.app` não existe) e nenhum arquivo do app foi criado em Aplicativos.
- O MATRIX continuou ligado como estava, com os mesmos 20 volumes (`docker volume ls`); nada foi parado, apagado ou reconstruído neste passo.

## O que falta

Alguém com o Xcode 27.3 em ordem (por exemplo reabrir o Xcode para ele terminar a instalação dos componentes, ou apontar `xcode-select` para as ferramentas de linha de comando) e repetir: `make mac-app-test` e `make mac-app-install`.
