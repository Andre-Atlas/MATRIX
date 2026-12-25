# W2 · Web: métricas novas, dataset sintético, trace do sandbox e rejulgar (AND-127)

`ATLAS · feature · design · C3 → execução, testes, PR`

Entrou em dois PRs: o primeiro com tudo menos o webhook das regras, que veio depois da API da U1 (AND-124).

## Detalhes das métricas novas no experimento
O painel de uma célula mostra o que o servidor guarda em `details`:
- **N1:** afirmações e vereditos de `context_recall`, `noise_sensitivity` e `factual_correctness` (os dois sentidos, com precisão e recall), e as entidades de `context_entities_recall`.
- **N2:** pares de chamadas esperadas e feitas de `tool_call_accuracy`, caminho da `dag` nó a nó, e as linhas das métricas de conversa com o número do turno.

### Decisões
- **Veredito de juiz simulado não é listado**, a mesma regra da E3 para a `faithfulness`; a tela diz por quê.
- **`noise_sensitivity` é melhor quando menor.** A matriz marcava a maior média como a melhor em qualquer métrica. Agora a menor ganha nela, na matriz e na lista de experimentos, e a coluna diz "lower is better".
- **O formulário de experimento oferece as dez métricas**, porque sem isso só a API as usava. A `dag` recebe a lista de nós em JSON.

## Rejulgar um experimento
Botão "Judge again" num experimento terminado (`POST /experiments/{id}/rejudge`, resíduo J1-01 do Z1 do Ciclo 8). Pergunta uma vez, porque gasta tempo do juiz, e abre o experimento novo, que mostra de qual veio.

## Dataset sintético
- **`/datasets/synthetic`:** formulário e lista de jobs. O botão de começar só aparece depois da estimativa (`dry_run`), com chamadas esperadas, no máximo, e tempo. Mudar o formulário pede outra estimativa. O job usa a mesma semente que a estimativa sorteou.
- **`/datasets/synthetic/{id}`:** progresso, estimativa, pares guardados por tipo de pergunta, descartes por motivo e cada descarte com o que a crítica disse.

### Decisões
- **Progresso é o tempo decorrido ao lado da estimativa.** A API da D1 só grava as contagens quando o job termina; até lá elas aparecem como "—", e a tela diz isso em vez de estimar uma porcentagem.
- **O gerador simulado não tem tempo estimado** ("—"): ele não chama modelo.

## Trace do sandbox
A transcrição tem o link "Open in the trace inspector" (`trace_id` da I1); sem trace gravado, "—".

**Achado, fora desta fase:** a lista de transcrições da API não traz os passos, e a tela de sandboxes nunca busca o detalhe. Com a API de verdade, a linha do tempo diz que não há passos. O link para o trace funciona. Anotado na AND-129.

## Webhook nas regras
- **Formulário de regra:** a ação "Call a local webhook" pede receptor, nome da variável do segredo e formato (`generic`, `slack`, `pagerduty`). O receptor já vem com o endereço local da documentação.
- **`/annotations/rules/{id}`:** entregas da regra, com filtro por status, cada tentativa e o erro em palavras.

### Decisões
- **Quem recusa um destino de fora é o servidor** (`MATRIX_RULE_WEBHOOK_ENDPOINTS`), e a tela mostra a recusa. Uma segunda lista na web poderia discordar da do operador.
- **Uma regra de drift dispara por um relatório, não por um trace** (D2 do Ciclo 11). A entrega mostra o relatório no lugar do link do trace.
- **A tela só aceita o nome de uma variável** (`MATRIX_RULE_SECRET_*`), confere antes de enviar e nunca repete o valor digitado no erro, porque pode ser um segredo colado.

## Testes
- Vitest: `src/lib/metric-details.test.ts`, `src/components/evals/metric-details.test.tsx`, `src/lib/synthetic.test.ts`, `src/components/synthetic/synthetic.test.tsx`, `src/lib/rule-webhook.test.ts`, `src/components/annotations/rule-webhook.test.tsx` e o caso novo em `src/components/sandboxes/sandboxes.test.tsx`.
- Playwright e axe (incluindo `moderate`): `e2e/new-metrics-synthetic.spec.ts`, no job `e2e` do CI.
- Tudo rodou só no CI do GitHub, com a API simulada da web.

## Fica para o Mac (V1, AND-128)
- Abrir um experimento real com as métricas da N1 e da N2, juiz `qwen2.5:7b`, e conferir as linhas de cada uma.
- Rejulgar esse experimento pelo botão.
- Gerar um dataset pequeno pela tela e comparar o tempo real com a estimativa.
- Abrir o trace a partir de um sandbox real.
- Criar uma regra com webhook pela tela, com o receptor da `docs/rule-webhooks.md` na porta 9099, e ver a entrega chegar na lista. Parar o receptor e ver as 5 tentativas.
