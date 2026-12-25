# W1 · Web: tela de drift (AND-142)

`ATLAS · feature · design · C3 → execução, testes, PR`

Entra em dois PRs: os relatórios depois da D1 (AND-133), os monitores depois da D2 (AND-140) e do formulário de regras da W2 do Ciclo 10 (AND-127).

## PR 1: relatórios
- **`/drift`:** lista com estado, veredito, colunas com drift, problemas de qualidade e as duas fontes. Em cima, "Drift over time": uma linha para cada par de fontes com dois ou mais relatórios prontos.
- **`/drift/new`:** referência e atual, cada uma uma janela de traces, uma versão de data set ou um golden dataset. Três botões preenchem as janelas (24 horas, 7 dias, 30 dias) contra o período anterior.
- **`/drift/{id}`:** veredito em palavras, fontes fixadas, tabela por coluna (teste, estatística com o limite, p-valor, veredito), histograma de referência contra atual, descritores de texto e qualidade de dados.

### Decisões
- **O veredito é ícone e palavra,** com quatro estados: `Drift`, `No drift`, `Insufficient data` e `Not tested`. Os dois últimos mostram o motivo na própria linha. Campo que o servidor não mandou aparece como "—", inclusive a fração quando nenhuma coluna foi testada.
- **No histograma, a referência é contorno e a atual é preenchida:** a forma distingue os lados, e não só a cor. As barras são a parte de cada lado, para comparar amostras de tamanhos diferentes. Os valores estão numa tabela que abre embaixo.
- **O p-valor da tabela é o ajustado,** que é o que decide. O valor cru aparece ao abrir a linha.
- **A linha do tempo junta relatórios pelas fontes, sem a versão nem a janela,** e só com os da página atual da lista. Relatório sem dados suficientes vira "—", não zero.
- **`alpha` e os limites não estão no formulário:** ficam na API e no SDK. O formulário tem colunas, colunas de texto, padrões proibidos e linhas por lado.
- **Os horários são em UTC,** como no resto da web.

### Testes
- Vitest: `src/lib/drift.test.ts` e `src/components/drift/drift.test.tsx`.
- Playwright e axe (incluindo `moderate`): `e2e/drift.spec.ts`, no job `e2e` do CI. As quatro telas entram no job `visual`.
- Conferido contra a API de verdade (SQLite, com o worker): data set com drift plantado, amostra pequena, golden dataset e janela sem traces.

## PR 2: monitores
- **`/drift`:** tabela de monitores em cima dos relatórios, com estado, última fração, linha das últimas 30 execuções, intervalo e próxima execução.
- **`/drift/monitors/new` (admin):** fontes, janela que anda a cada execução ou fixa, intervalo e comparação do significado dos textos com o modelo local.
- **`/drift/monitors/{id}`:** estado e desde quando, fontes, linha do tempo, mudanças de estado (de qual regra ou do próprio monitor) com link para o relatório, últimas execuções; ligar, desligar e apagar.
- **Relatório de um monitor:** link para o monitor e o resultado do embedding por coluna de texto, ou o motivo de não ter sido medido.
- **`/alerts`:** o alerta de drift leva ao relatório (ou ao monitor, se o relatório já foi apagado) e diz quando o drift acabou.

### Decisões
- **Monitor sem veredito tem estado próprio, "No verdict yet",** e nunca "Normal".
- **O formulário começa com o último dia contra os 7 dias anteriores a ele,** todo dia: as janelas se tocam e não se misturam.
- **Janela fixa exige o fim:** sem ele a janela cresceria a cada execução. A API recusa também.
- **Apagar pede confirmação na própria página** e diz o que vai junto: os relatórios somem, as regras do monitor desligam e os alertas ficam.
- **Editar um monitor fica na API e no SDK.** Na tela, cria-se outro.
- **As execuções não entram na lista de relatórios,** que só tem os pedidos por alguém, como na API.

## PR 3: condição de drift nas regras
- O formulário de regras ganha "Drift monitor finds drift": o monitor e, se quiser, a menor parte das colunas com drift, em porcento. Em branco vale qualquer coluna.
- Essa condição fica sozinha e só oferece "Raise alert" e "Call a local webhook": uma regra de drift dispara por um relatório, e não há trace para revisar ou guardar.
- A tela de entregas do webhook leva ao relatório de drift.
