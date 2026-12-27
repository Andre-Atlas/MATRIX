# Entrar no MATRIX sem digitar a senha toda vez

Duas opções, desligadas por padrão. Ficam em **Settings > Sign-in on this device**. A senha funciona sempre. A decisão está no
[ADR-025](adr/025-manter-conectado-e-touch-id.md).

## Manter conectado (Keep me signed in)

Vale no navegador e no app, para o aparelho em que você ligou.

| | Sem usar por | No total |
|---|---|---|
| Desligado (padrão) | 7 dias | 30 dias |
| Ligado | 90 dias | 1 ano |

- **Ligar:** marque **Keep me signed in** na tela de login. Se já entrou, vá em Settings, **Turn on**, e digite a senha.
- **Desligar:** Settings, **Turn off**. Sair (**Sign out**) também encerra.
- Use só num computador seu: quem abrir o navegador na sua conta do Mac entra direto.

Os prazos são `MATRIX_SESSION_REMEMBER_IDLE_TTL_SECONDS` e `MATRIX_SESSION_REMEMBER_ABSOLUTE_TTL_SECONDS`.

## Entrar com a digital (Touch ID)

Só no [app do Mac](app-mac.md), num Mac com Touch ID e pelo menos uma digital cadastrada.

- **Ligar:** no app, entre com a senha, abra Settings e clique em **Turn on** ao lado de Touch ID. Digite a senha e encoste o dedo.
- **Daí em diante:** ao abrir, o app pede a digital e entra. Fechou, abriu, pede de novo.
- **Se falhar:** cancele e use a senha. O botão **Sign in with Touch ID** tenta outra vez.
- **Desligar:** Settings, **Turn off**.

Com as duas ligadas, o app pede a digital, e o navegador continua conectado.

O Touch ID precisa ser ligado de novo quando você muda as digitais do Mac, e quando troca a senha pelo navegador ou por outro
aparelho. Trocar a senha dentro do app, depois de entrar com a digital, mantém o Touch ID dele e remove o dos outros Macs.

O MATRIX não guarda a sua senha nem a sua digital. O chip do Mac guarda uma chave que só funciona com o dedo, e o servidor
tem a metade pública dela.

## Se não aparecer

| O que você vê | O que fazer |
|---|---|
| "Works in the MATRIX app for the Mac" dentro do app | o app é de antes desta opção: feche-o e rode `make mac-app-install` |
| "This Mac has no fingerprint ready to use" | cadastre uma em Ajustes do Sistema, Touch ID e Senha; com a tampa fechada, só um teclado com Touch ID serve |
| "Touch ID is off for this Mac" | a chave foi removida ou a senha mudou: entre com a senha e ligue de novo |

Para conferir se este Mac consegue criar a chave, sem encostar o dedo, rode isto com o Mac desbloqueado:
`/Applications/MATRIX.app/Contents/MacOS/MATRIX --check-touch-id`. O motivo de uma falha fica em `~/Library/Logs/MATRIX/app.log`.
