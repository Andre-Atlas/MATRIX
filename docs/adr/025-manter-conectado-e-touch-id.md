# ADR-025: manter conectado e Touch ID no app do Mac

Status: aceito · 2026-12-27

## Contexto
O dono pediu duas opções para não digitar a senha toda vez: manter o perfil conectado e entrar com a digital do Mac. A sessão de hoje cai após 7 dias sem uso e dura no máximo 30 (ADR-006). O app do Mac (ADR-024) é uma janela do WebKit com assinatura ad hoc, sem conta de desenvolvedor da Apple.

## Decisão
1. **As duas são opções, e nascem desligadas.** Quem não liga nenhuma fica como antes. A senha entra sempre.
2. **Manter conectado** é uma sessão com limites próprios: 90 dias sem uso, 365 no total. O limite fica na linha da sessão (`web_sessions.idle_ttl_seconds`), então vale para aquele aparelho e não para os outros. Liga na caixa do login ou em Settings; ligar depois pede a senha, para uma sessão emprestada ou roubada não esticar a si mesma. Desligar não pede.
3. **Touch ID é uma chave, não uma tranca na janela.** O app cria no Secure Enclave uma chave P-256 que só assina depois de uma digital (`.biometryCurrentSet`). O servidor guarda a metade pública (`device_keys`) e, para entrar, manda um desafio de uso único que vale 2 minutos. A senha nunca é guardada, nem no Keychain.
4. **CryptoKit, e não o Keychain.** Um item do Keychain com controle biométrico exige um direito que só a conta de desenvolvedor dá. A chave do Secure Enclave pelo CryptoKit funciona num app com assinatura ad hoc. O arquivo que o app guarda (`~/Library/Application Support/MATRIX/touch-id.json`, só do dono) é a chave embrulhada pelo chip deste Mac: em outra máquina não serve.
5. **Com o Touch ID ligado, abrir o app pede a digital.** Os cookies da sessão do app ficam sem prazo (somem ao fechar e não vão para o disco), e o app apaga ao abrir qualquer um que tenha sobrado. Por isso, no app, o Touch ID vence o "manter conectado"; no navegador, a outra opção continua valendo.
6. **A página pede, o app decide.** A página da origem de `MATRIX_WEB_ORIGIN` pode pedir cinco ações ao app: estado, criar, guardar, assinar e esquecer. O texto assinado é montado pelo app e diz para que serve, então a página não consegue uma assinatura de outra coisa. Isto muda o item 5 do ADR-024, que não deixava a página pedir nada.

## O que encerra o quê

| Ação | Sessões | Chave do Touch ID |
|---|---|---|
| Sair | encerra a sessão em uso | fica: a próxima entrada pode ser com a digital |
| Fechar o app com Touch ID | o cookie some; a próxima entrada com a digital encerra a sessão antiga no servidor | fica |
| Trocar a senha | encerra as outras | remove as outras; fica só a que abriu a sessão em uso |
| Desligar o Touch ID ou remover a chave | encerra as que ela abriu, menos a em uso | removida |
| Mudar as digitais do Mac | nada | para de assinar; entra-se com a senha e liga-se de novo |

## Alternativas consideradas

| Forma | Por que não |
|---|---|
| Pedir a digital só para mostrar a janela (`LAContext`), com a sessão no disco | a sessão continuaria no disco, e bastaria copiar o cookie |
| Guardar a senha no Keychain com Touch ID | precisa da conta paga da Apple e guarda a senha |
| Passkey (WebAuthn) no WebKit | o `WKWebView` só aceita com um domínio associado ao app, que `localhost` não tem e que pede a conta da Apple |
| Sessão sem fim | um cookie copiado valeria para sempre |

## Consequências
- Migração `0029`: tabela `device_keys` e duas colunas opcionais em `web_sessions`. As sessões abertas seguem valendo.
- `POST /auth/device-keys/{id}/challenge` e `POST /auth/device-login` são públicas, como o login. O id é aleatório, e cada desafio compra uma tentativa só.
- Quem usa a conta do macOS do dono com a sessão aberta já podia usar o MATRIX aberto. O Touch ID protege a abertura do app, não uma janela que ficou aberta.
- Outro programa da mesma conta do macOS pode ler o arquivo da chave e pedir a digital em nome dele. Sem o dedo, não assina.
- O CI não tem digital: o teste do app usa uma chave em software, numa versão que o `build.sh` só monta no CI.
