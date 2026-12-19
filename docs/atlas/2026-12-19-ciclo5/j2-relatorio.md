# J2 (AND-79) — calibração real do juiz no Mac

> **Números provisórios.** As 24 notas humanas do conjunto inicial da J1 (`judge-calibration-starter`, versão 1) foram escritas pelo Claude e **ainda não foram revisadas pelo André**: o conjunto está marcado como rascunho (`draft: true`). Toda concordância abaixo mede o juiz contra essas notas de rascunho, não contra um rótulo humano revisado. Com 24 pares por métrica a incerteza também é grande: uma diferença de poucas centésimas não separa dois modelos. Reler esta tabela depois da revisão do André.

Executado em 2026-12-19 no Mac, com o Ollama nativo em `127.0.0.1:11434`, pelo `scripts/judge_calibrate_local.py` (mesma função `calibrate` do job `judge.calibrate`, sem banco nem API), CPU, juiz sequencial. Resultado bruto por modelo em [`j2-resultados/`](j2-resultados/). Os três modelos já estavam no Ollama do Mac: **nenhum download foi necessário**.

| Métrica | Modelo | Spearman | Kappa ponderado | Erro absoluto médio | Não avaliados | Tempo por caso |
|---|---|---|---|---|---|---|
| faithfulness | qwen2.5:1.5b | 0.38 | 0.21 | 0.47 | 0 de 24 | 0.5 s |
| faithfulness | qwen2.5:7b | 0.83 | 0.77 | 0.16 | 0 de 24 | 1.8 s |
| faithfulness | qwen2.5:14b | 0.77 | 0.76 | 0.13 | 0 de 24 | 4.3 s |
| answer_relevancy | qwen2.5:1.5b | 0.07 | -0.03 | 0.62 | 0 de 24 | 0.3 s |
| answer_relevancy | qwen2.5:7b | 0.54 | 0.34 | 0.28 | 0 de 24 | 0.8 s |
| answer_relevancy | qwen2.5:14b | 0.43 | 0.32 | 0.23 | 0 de 24 | 2.6 s |
| context_precision | qwen2.5:1.5b | 0.28 | 0.12 | 0.41 | 0 de 24 | 0.4 s |
| context_precision | qwen2.5:7b | 0.71 | 0.45 | 0.12 | 0 de 24 | 1.0 s |
| context_precision | qwen2.5:14b | 0.44 | 0.22 | 0.28 | 0 de 24 | 2.7 s |
| g_eval | qwen2.5:1.5b | 0.34 | 0.19 | 0.38 | 0 de 24 | 0.6 s |
| g_eval | qwen2.5:7b | 0.92 | 0.93 | 0.09 | 0 de 24 | 2.1 s |
| g_eval | qwen2.5:14b | 0.93 | 0.94 | 0.08 | 0 de 24 | 5.1 s |

| Modelo | Tempo total (96 pares) | `prompt_hash` |
|---|---|---|
| qwen2.5:1.5b | 44 s | `77b1e96f8c84` |
| qwen2.5:7b | 138 s | `77b1e96f8c84` |
| qwen2.5:14b | 353 s | `77b1e96f8c84` |

Embedder: `{'type': 'OllamaEmbedder', 'model': 'all-minilm'}`

`not_evaluated` foi 0 nos três modelos e nas quatro métricas, e nenhum par deu erro.

## Leitura

- **7b contra 1.5b:** ganho grande e consistente nas quatro métricas. Faithfulness vai de 0,38 para 0,83 (Spearman) e G-Eval de 0,34 para 0,92. O 1.5b quase não separa relevância da resposta (0,07). O custo é cerca de 3x o tempo (44 s para 138 s no conjunto inteiro).
- **14b contra 7b:** sem ganho que valha o custo. Empata em G-Eval (0,93 contra 0,92) e piora em relevância da resposta e precisão de contexto, com 2,5x o tempo do 7b (353 s). O erro absoluto médio é um pouco menor em três métricas, mas a ordenação (Spearman) é pior ou igual.
- **Fraco em todos os modelos:** `answer_relevancy` (kappa de 0,32 a 0,34 nos dois maiores), que depende também do embedder `all-minilm`. Vale reavaliar depois da revisão das notas, antes de culpar o juiz.

## Recomendação

Trocar o juiz padrão de `qwen2.5:1.5b` para **`qwen2.5:7b`** é o que os dados sustentam: ganho grande, 2 s por caso. **O padrão não foi alterado nesta fase**, porque o ganho está medido sobre notas de rascunho. Para trocar, depois que o André revisar as notas e a calibração repetir o ganho: (1) `qwen2.5:7b` entra na lista do operador (`MATRIX_GATEWAY_LOCAL_MODELS`) e em `DEFAULT_LOCAL_JUDGE_MODEL`; (2) o `make llm-pull` passa a baixá-lo (4,7 GB). O 14b não é recomendado.

## Como repetir

```bash
MATRIX_GATEWAY_LOCAL_MODELS=qwen2.5:7b,qwen2.5:14b \
  uv run --project server python scripts/judge_calibrate_local.py OUT_DIR qwen2.5:1.5b qwen2.5:7b qwen2.5:14b
```

Modelo que o servidor não aprova não é pontuado: o script recusa gravar um resultado vazio. Na primeira tentativa o 7b e o 14b foram recusados por não estarem na lista do operador, e esses resultados vazios foram descartados.
