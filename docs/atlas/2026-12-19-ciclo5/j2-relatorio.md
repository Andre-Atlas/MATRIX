# J2 (AND-79) — calibração real do juiz no Mac

> **Notas revisadas.** Estes números usam o conjunto de calibração **v2** (`judge-calibration-starter`, 24 casos, `draft: false`): as notas humanas foram revisadas e aprovadas pelo André (PR #35; os casos 9, 10, 16 e 17 mudaram, e o caso `evasiva` ficou sem nota de fidelidade, por isso 23 pares nessa métrica). **Eles substituem os da primeira rodada**, feita com as notas em rascunho escritas pelo Claude. Com 24 pares por métrica a incerteza ainda é grande: diferenças de poucas centésimas não separam dois modelos.

Executado em 2026-12-19 no Mac, com o Ollama nativo em `127.0.0.1:11434`, pelo `scripts/judge_calibrate_local.py` (mesma função `calibrate` do job `judge.calibrate`, sem banco nem API), CPU, juiz sequencial. Resultado bruto em [`j2-resultados/`](j2-resultados/). Os dois modelos já estavam no Ollama do Mac: nenhum download foi necessário.

| Métrica | Modelo | Pares | Spearman | Kappa ponderado | Erro absoluto médio | Não avaliados | Tempo por caso |
|---|---|---|---|---|---|---|---|
| faithfulness | qwen2.5:1.5b | 23 | 0.36 | 0.18 | 0.49 | 0 | 0.5 s |
| faithfulness | qwen2.5:7b | 23 | 0.82 | 0.75 | 0.17 | 0 | 1.8 s |
| answer_relevancy | qwen2.5:1.5b | 24 | -0.03 | -0.04 | 0.65 | 0 | 0.3 s |
| answer_relevancy | qwen2.5:7b | 24 | 0.48 | 0.30 | 0.31 | 0 | 0.8 s |
| context_precision | qwen2.5:1.5b | 24 | 0.28 | 0.12 | 0.41 | 0 | 0.4 s |
| context_precision | qwen2.5:7b | 24 | 0.71 | 0.45 | 0.12 | 0 | 1.0 s |
| g_eval | qwen2.5:1.5b | 24 | 0.36 | 0.21 | 0.35 | 0 | 0.6 s |
| g_eval | qwen2.5:7b | 24 | 0.91 | 0.91 | 0.11 | 0 | 2.1 s |

| Modelo | Tempo total |
|---|---|
| qwen2.5:1.5b | 44 s |
| qwen2.5:7b | 137 s |

`not_evaluated` foi 0 nos dois modelos e nas quatro métricas, e nenhum par deu erro.

## Leitura

- **7b contra 1.5b:** ganho grande e consistente nas quatro métricas. Faithfulness vai de 0,36 para 0,82 (Spearman) e G-Eval de 0,36 para 0,91, com o erro absoluto médio caindo de 0,49 para 0,17 e de 0,35 para 0,11. O 1.5b não separa a relevância da resposta (Spearman de −0,03). O custo é cerca de 3x o tempo por caso, ainda em torno de 2 s.
- **Fraco nos dois:** `answer_relevancy` (kappa de 0,30 no 7b), que depende também do embedder `all-minilm`. Vale olhar o embedder antes de culpar o juiz.
- **Rodada anterior (notas em rascunho):** o 7b e o 14b ficaram parecidos entre si (o 14b não pagou o custo: 2,5x o tempo do 7b e pior em relevância e precisão de contexto), e o desenho da conclusão é o mesmo. O 14b não foi repetido com as notas v2.

## Recomendação

Trocar o juiz padrão de `qwen2.5:1.5b` para **`qwen2.5:7b`**: o ganho se repete com as notas revisadas pelo André. **O padrão não foi alterado nesta fase.** Para trocar: (1) `qwen2.5:7b` entra em `DEFAULT_LOCAL_JUDGE_MODEL` e na lista do operador (`MATRIX_GATEWAY_LOCAL_MODELS`); (2) o `make llm-pull` passa a baixá-lo (4,7 GB). Fica para decisão do André.

## Como repetir

```bash
MATRIX_GATEWAY_LOCAL_MODELS=qwen2.5:7b \
  uv run --project server python scripts/judge_calibrate_local.py OUT_DIR qwen2.5:1.5b qwen2.5:7b
```

Modelo que o servidor não aprova não é pontuado: o script recusa gravar um resultado vazio.
