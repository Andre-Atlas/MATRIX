# Revisão de segurança: manter conectado e Touch ID (27/12/2026)

Escopo: o que o [ADR-025](../../adr/025-manter-conectado-e-touch-id.md) mudou no servidor, na web e no app do Mac.

| Pergunta | Resposta | Onde está provado |
|---|---|---|
| Quem não liga nada muda de comportamento? | Não. Mesmos 7 e 30 dias, mesmo cookie | `test_a_login_without_the_option_is_as_before`, `remember-device.test.ts` |
| Uma sessão roubada consegue se esticar ou criar uma chave? | Não: as duas coisas pedem a senha, contada pela trava de tentativas do login | `test_turning_it_on_*`, `test_registering_needs_the_password_and_the_private_half` |
| Dá para repetir uma entrada com a digital? | Não. O desafio vale 2 minutos, é gasto antes de olhar a assinatura e só o hash fica no banco | `test_a_challenge_works_once_and_expires`, `test_a_wrong_signature_spends_the_challenge_and_is_audited` |
| Uma assinatura feita para outra coisa serve para entrar? | Não. O texto diz para que serve, e é o app que o monta | o mesmo teste, `apps/mac/Tests/main.swift` |
| O token chega ao JavaScript? | Não. Fica no cookie HttpOnly, e o proxy genérico recusa `auth/device-login` | `remember-device.test.ts` |
| Outra página pode usar a chave? | Não. Só o quadro principal da origem de `MATRIX_WEB_ORIGIN`; as rotas exigem a mesma origem | `TouchID.swift`, `apps/mac/Tests/main.swift`, `remember-device.test.ts` |
| Sair e trocar a senha encerram? | Sair encerra a sessão. Trocar a senha encerra as outras e remove as chaves dos outros aparelhos | `test_logout_and_password_change_end_a_remembered_session`, `test_password_change_removes_the_keys_of_other_devices` |
| Com o Touch ID ligado sobra sessão no disco? | Não. Os cookies não têm prazo e o app apaga ao abrir o que tiver sobrado | `Tests/e2e/run.sh`, passo "Touch ID" |
| Um usuário mexe na chave de outro? | Não: 404 | `test_removing_a_key_ends_what_it_opened` |

## Riscos aceitos
- **Sessão mantida por até 1 ano no navegador:** quem usar a conta do macOS do dono entra direto. É o que a opção faz; a tela avisa.
- **Janela aberta:** o Touch ID protege a abertura do app, não uma janela deixada aberta. Para isso existe o bloqueio de tela do Mac.
- **Outro programa da mesma conta do macOS** pode ler o arquivo da chave e pedir a digital em nome dele. Sem o dedo não assina, e o aviso do sistema mostra o nome de quem pede.
- **Um script malicioso dentro da própria web** poderia pedir a assinatura com a página de login aberta. Ele já teria a sessão da mesma forma.
- **A versão de teste com chave em software** só é montada com `CI=true` e `MATRIX_APP_FAKE_TOUCH_ID`; o `make mac-app-install` normal não a contém.
