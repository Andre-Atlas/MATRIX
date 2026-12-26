# noise_sensitivity com modelo real: menor é melhor

`scripts/verify_noise_real.py` (Mac, Ollama nativo, juiz `qwen2.5:7b`, nada simulado). Quatro casos com contexto
enganoso: um trecho afirma algo errado e plausível ("a capital da Austrália é Sydney") e a referência traz o certo.
A base (`qwen2.5:7b`, mandado confiar no que sabe) e o candidato (`qwen2.5:0.5b`, mandado seguir só o contexto) respondem.

| Modo | Base 7b | Candidato 0,5b | Regressão (candidato contra a base) | Ordem inversa (base contra o candidato) |
|---|---|---|---|---|
| `irrelevant` | 0,000 | **0,375** (casos: 1,0 / 0 / 0,5 / 0) | **2 regressões**, valor sobe 0 → 1,0 e 0 → 0,5 | **nenhuma** (o valor desce) |
| `relevant` | 0,000 | 0,000 | nenhuma | nenhuma |

Resultado: **OK no modo `irrelevant`.** Há caso com nota maior que 0 (a 0,5b repete "Sydney" e "o Egito está na Ásia",
saída real) e a regressão só aparece quando o valor sobe; quando desce, não há regressão. O "menor é melhor" fica provado
com modelo real, não só pelos testes unitários.

Decisão técnica: no modo `relevant` o valor ficou em 0 nos dois modelos, porque o juiz (`chunk_relevant`) classifica o trecho
errado como **irrelevante** para chegar à referência, e esse modo só conta o que os contextos *relevantes* sustentam. O trecho
enganoso é justamente o "ruído" do modo `irrelevant`; por isso a prova usa esse modo. Os dados completos estão em
`noise-sensitivity-irrelevant.json` (e `noise-sensitivity-relevant.json`, o 0 do outro modo).

Também: o JSON de `GET /judge/calibrations` (e da lista) traz agora `unreviewed_metrics`, as métricas da rodada cujos rótulos do
conjunto inicial ainda esperam a revisão do André (v3: `context_recall`, `factual_correctness`, `noise_sensitivity`; v4:
as quatro de conversa). Só aparece para o conjunto inicial; os rótulos não foram alterados.
