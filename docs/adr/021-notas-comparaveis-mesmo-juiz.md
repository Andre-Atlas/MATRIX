# ADR-021: regressão só entre notas do mesmo juiz, e rejulgar um experimento

Status: aceito · 2026-12-19

## Contexto
O ADR-018 (§3) fez toda nota com juiz dizer quem julgou (`judge_kind`, `judge_model`, `simulated`) e marcou como incomparável (`regressions_incomparable`) só a mistura de nota real com nota da heurística. O ADR-020 trocou o juiz padrão do `qwen2.5:1.5b` para o `qwen2.5:7b`, e a calibração mostrou que os dois discordam muito (Spearman 0,36 contra 0,82 em faithfulness). Um experimento novo, julgado pelo 7b, comparado com um baseline julgado pelo 1.5b ainda tinha as regressões calculadas: uma queda ou uma melhora podia ser só a troca de juiz (ADR-020, Consequências).

## Decisão
1. **Mesmo juiz ou nada.** Uma métrica de uma célula só é comparada com o baseline quando os dois lados têm o mesmo `judge_kind` e o mesmo `judge_model` (`evals/runner.py`, `incomparable_reason`). Senão a célula vai para `regressions_incomparable` com um motivo:
   - `simulated_mixed`: um lado é a heurística e o outro um modelo (o caso que já existia);
   - `judge_changed`: os dois reais (ou os dois simulados), mas outro juiz ou outro modelo.
   Uma nota com juiz gravada antes da E2, que não guardou o modelo, não se compara com uma que diz o modelo. Métricas sem juiz (`contains`, `latency`, ...) se comparam sempre. Uma célula cuja chamada falhou continua sendo regressão, quem quer que tenha julgado o baseline.
2. **Rejulgar.** `POST /api/v1/experiments/{id}/rejudge` (papel member) pega um experimento terminado e cria outro, na fila do mesmo job `experiment.run`, que dá nota de novo às saídas guardadas com o juiz configurado agora. As variantes não são chamadas de novo (mesma saída, latência, custo e tokens); uma célula que falhou continua falhada. O experimento novo copia variantes e métricas, aponta para a origem em `rejudged_from_experiment_id` (migração 0016, fragmento `j1c8_rejudge.py`) e, por padrão, herda o baseline da origem (`baseline_experiment_id: null` tira o baseline; outro id troca). A origem fica como estava. Itens apagados do dataset desde a rodada original ficam de fora.
3. **SDKs.** Python: `IncomparableCell.reason` (e `judge_changed`), `Experiment.rejudged_from_experiment_id`, `client.experiments.rejudge(...)`. TypeScript: `IncomparableCell.reason`, `rejudged_from_experiment_id`, `experiments.rejudge(...)`.

## Alternativas consideradas
- **Rodar o experimento inteiro de novo com o juiz novo:** já era possível, mas chama as variantes de novo e muda as saídas, então não separa o efeito do juiz do efeito do modelo.
- **Reescrever as notas do experimento antigo:** perde o registro do que o juiz antigo disse e quebra a proveniência.
- **Comparar só por `judge_kind`:** deixaria passar a troca 1.5b → 7b, que é justamente o caso.

## Consequências
- Depois desta mudança, experimentos novos julgados pelo 7b contra baselines do 1.5b mostram `judge_changed` nas métricas com juiz em vez de regressões. O caminho é rejulgar o baseline com o 7b e usar o rejulgado como baseline (V1 do ciclo 8 faz isso no Mac com um baseline real).
- A web já lista `regressions_incomparable`; um texto próprio para `judge_changed` fica para depois da W1.
