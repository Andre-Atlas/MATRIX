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

## Testes
- Vitest: `src/lib/blind-comparison.test.ts`, `src/components/blind/blind.test.tsx`.
- Playwright e axe (incluindo `moderate`): `e2e/blind-comparison.spec.ts`, no job `e2e` do CI.
