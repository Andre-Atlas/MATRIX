# ADR-020: juiz local padrão passa a ser o `qwen2.5:7b`

Status: aceito · 2026-12-19

## Contexto
O ADR-018 escolheu o `qwen2.5:1.5b` como juiz local padrão porque era o menor modelo que seguia JSON estrito, e deixou registrado que as notas dele provam o caminho real, mas não substituem um juiz forte. O ADR-019 criou a calibração contra rótulos humanos, e o plano do ciclo 5 (decisão 3) disse que o padrão só mudaria com dado.

A J2 (AND-79, [relatório](../atlas/2026-12-19-ciclo5/j2-relatorio.md)) trouxe esse dado. No Mac, com o Ollama nativo em CPU, o `scripts/judge_calibrate_local.py` rodou os dois modelos sobre o conjunto de calibração versão 2 (24 casos, notas revisadas e aprovadas pelo André, `draft: false`):

| Métrica | Spearman 1.5b | Spearman 7b | Kappa ponderado 1.5b | Kappa ponderado 7b | Erro absoluto médio 1.5b | Erro absoluto médio 7b |
|---|---|---|---|---|---|---|
| faithfulness (23 pares) | 0,36 | 0,82 | 0,18 | 0,75 | 0,49 | 0,17 |
| answer_relevancy | −0,03 | 0,48 | −0,04 | 0,30 | 0,65 | 0,31 |
| context_precision | 0,28 | 0,71 | 0,12 | 0,45 | 0,41 | 0,12 |
| g_eval | 0,36 | 0,91 | 0,21 | 0,91 | 0,35 | 0,11 |

Nenhum par ficou `not_evaluated` e nenhum deu erro nos dois modelos. O 7b leva de 0,8 s a 2,1 s por caso (o 1.5b, de 0,3 s a 0,6 s), 137 s contra 44 s na calibração inteira. Numa rodada anterior, com as notas ainda em rascunho, o `qwen2.5:14b` não pagou o custo: 2,5 vezes o tempo do 7b e pior em relevância e precisão de contexto.

## Decisão
1. **O padrão é `qwen2.5:7b`.** Vale em `DEFAULT_LOCAL_JUDGE_MODEL` (`evals/providers.py`), usado por experimentos, avaliações online e calibrações quando `MATRIX_JUDGE_MODEL` está vazio, e em `LOCAL_JUDGE_MODEL` do `Makefile`, que o `make llm-pull` baixa (~4,7 GB).
2. **O `make verify-local` também baixa o juiz** quando o provedor do juiz é o local (vazio ou `ollama`), com o mesmo `MATRIX_JUDGE_MODEL`/`LOCAL_JUDGE_MODEL`. Assim o teste do juiz contra o Ollama real (`engines`) roda em vez de ser pulado por falta do modelo.
3. **Nada muda na lista de modelos aprovados.** `allowed_local_judge_models` já inclui o juiz configurado (ou o padrão), então o 7b passa sem entrar em `MATRIX_GATEWAY_LOCAL_MODELS`. Quem quiser continuar com o 1.5b define `MATRIX_JUDGE_MODEL=qwen2.5:1.5b`; o 1.5b deixa de ser aprovado se não estiver nem ali nem nos modelos locais do operador.
4. **Proveniência não muda.** Cada resultado continua dizendo qual modelo julgou (`judge_model`, ADR-018 §3), então notas antigas do 1.5b e novas do 7b continuam distinguíveis.

## Alternativas consideradas
- **Manter o `qwen2.5:1.5b`**: rápido, mas não acompanha uma pessoa (Spearman de −0,03 a 0,36). Notas desse nível enganam mais do que ajudam.
- **`qwen2.5:14b`**: mais lento e não melhor que o 7b na rodada com notas em rascunho. Não foi repetido com as notas versão 2.
- **Provedor pago (`openai`/`anthropic`)**: continua possível por configuração, mas o ciclo 3 em diante é tudo local e sem custo (ADR-016).

## Consequências
- Primeira instalação: o `make llm-pull` passa de ~2,2 GB para ~6,9 GB. Uma máquina que já tem os outros modelos baixa só o 7b.
- Cada caso julgado leva cerca de 3 vezes mais tempo. Os prazos do ADR-018 (`MATRIX_JUDGE_CELL_TIMEOUT_S` 300 s, `MATRIX_JUDGE_JOB_TIMEOUT_S` 7200 s) continuam folgados para os tempos medidos.
- Um experimento julgado pelo 7b comparado com um baseline julgado pelo 1.5b ainda tem as regressões calculadas: hoje só a mistura de nota real com simulada é marcada como incomparável (`regressions_incomparable`). Rodar o baseline de novo com o 7b evita uma regressão ou melhora aparente que é só troca de juiz. Marcar juízes diferentes como incomparáveis fica para um próximo ciclo. (Feito: dois modelos de juiz dão `judge_model` desde o Z1 do ciclo 6, e o ciclo 8 trouxe o rejulgar, [ADR-021](021-notas-comparaveis-mesmo-juiz.md).)
- `answer_relevancy` continua fraca também no 7b (kappa 0,30). Ela depende do embedder `all-minilm`, que vale olhar antes de trocar de juiz de novo.
- **Métricas novas do Ciclo 10 (medido em 25/12/2026, conjunto v3, no Mac).** Spearman do 7b: `context_recall` 0,41, `factual_correctness` 0,36, `noise_sensitivity` 0,26, `agent_goal_accuracy` 0,35, `knowledge_retention` 0,30, `role_adherence` 0,38, `conversation_completeness` 0,62. São fracas, e os rótulos dessas sete ainda esperam a revisão do André (`unreviewed_metrics` no JSON da calibração). Até lá, não usar nenhuma delas sozinha para aprovar um modelo. `faithfulness`, `g_eval` e `context_precision` seguem confiáveis (0,82, 0,91 e 0,71).
