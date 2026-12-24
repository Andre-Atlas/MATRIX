# W1 · Web: comparação cega e playground lado a lado (AND-126)

`ATLAS · feature · design · C3 → execução, testes, PR`

Entra em dois PRs: a comparação cega primeiro, o playground depois da API da P1 (AND-122).

## Comparação cega
- **`/blind-comparisons`:** lista e formulário. O lado B só oferece variantes que rodaram no mesmo dataset do lado A. O botão "Compare blind" de um experimento terminado abre o formulário com ele no lado A.
- **`/blind-comparisons/{id}/vote`:** votação. ← vota X, → vota Y, ↓ vota empate; os botões fazem o mesmo.
- **`/blind-comparisons/{id}`:** progresso enquanto a votação está aberta; depois, vencedor em palavras, taxa de vitória de A com IC 95% (Wilson), p-valor do teste do sinal e cada item com o lado que X era.

### Decisões
- **O lado não chega à tela de votação.** A página passa só o id ao componente; nome da comparação, experimentos, variantes e modelos ficam fora do HTML e do payload. Vitest e Playwright conferem.
- **Sem link para os experimentos enquanto a votação está aberta** (o limite da cegueira documentado na C1): os links aparecem com o resultado.
- **A seta vota na hora e o voto é final**, porque a API não tem desfazer. Contra voto por engano: tecla segurada não conta, um segundo toque nos primeiros 350 ms do par novo não conta, e as setas param enquanto o foco está num campo de texto ou fora da área de votação.
- **As respostas não têm rolagem própria.** Uma caixa com rolagem usaria ↓ para rolar e brigaria com o atalho; a página rola e a barra de voto fica fixa embaixo.
- **O `?reveal=1` do admin ficou fora da tela:** a issue pede o resultado depois de concluir.

## Playground lado a lado
- **`/playground`:** abre a partir de um span do inspector ("Open in playground"), de uma versão de prompt ("Run vN in playground") ou em branco. Substitui a prévia que só renderizava o template; o texto final do prompt continua visível em "What the models receive".
- **Até 4 modelos locais:** os aliases do registry que estão servidos (`matrix/<modelo>@champion` primeiro), os modelos de chat do Ollama e os provedores simulados, com selo. Provedor pago e modelo de embedding não aparecem. Dá para digitar outro nome local.
- **Cada resposta numa coluna:** saída, latência, primeiro token, tokens de entrada e de saída. Um modelo que falha mostra o erro dele e não afeta os outros. Campo ausente aparece como "—"; contagem estimada pelo gateway leva "≈".
- **"Save as case":** a resposta escolhida vira o esperado de um item de dataset, ligado ao span de origem, e pode ser editada antes.

### Decisões
- **Uma chamada só para a rodada inteira**, porque a P1 grava a rodada como uma unidade. O servidor web desiste de uma resposta que demora 300 s para começar, então a tela pede um limite de tempo por modelo que cabe nisso: 280 s divididos pelo número de modelos (70 s com quatro). O limite do operador (`MATRIX_PLAYGROUND_TIMEOUT_SECONDS`, padrão 120 s) continua valendo.
- **O span sem edição vai por referência;** editado, vai com as mensagens e continua ligado ao span.
- **Tool calls do span não são reenviadas** (a API só aceita texto) e a tela avisa.
- **Correção na API da P1:** as variáveis agora aceitam os mesmos nomes que um template (`user.name`, `order-id`); antes davam 422.

## Testes
- Vitest: `src/lib/blind-comparison.test.ts`, `src/components/blind/blind.test.tsx`, `src/lib/playground.test.ts`, `src/components/playground/playground.test.tsx`.
- Playwright e axe (incluindo `moderate`): `e2e/blind-comparison.spec.ts` e `e2e/playground.spec.ts`, no job `e2e` do CI.
- Conferido contra a API de verdade (SQLite, provedores `fake` e `mock`): criar a comparação, votar até o fim, ver o resultado, rodar o playground e salvar um caso.

## Fica para o Mac (V1, AND-128)
- Votar numa comparação de dois modelos reais com as setas do teclado.
- Rodar o playground a partir de um span real com `@champion` e `qwen2.5:7b`, e conferir se 70 s por modelo bastam com quatro modelos frios.
