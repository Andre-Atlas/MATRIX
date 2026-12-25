# Roteiro do escopo (verify-scope)

Projeto da rodada: `verify-scope-1798233718`.

| Passo | Critério | Resultado | Tempo | Detalhe |
|---|---|---|---|---|
| `c2.varredura-projeto-novo` | 2 | OK | 1.4s | 34 rotas, nenhuma simulada, num projeto novo |
| `c3.finetune-mlx` | 3 | OK | 5.5s | run 1fb7485fb7484875a7e34a9f6201ca53: 150 iterações LoRA, curvas train/val loss e mlx/peak_memory_gb, telemetria sys/gpu.0.memory_alloc_mb, sys/gpu.0.memory_used_mb, sys/gpu.0.renderer_utilization, sys/gpu.0.tiler_utilization |
| `c3.registro-e-serving` | 3 | OK | 3.7s | modelo matrix-qwen3-ft-c9: v1 e v2 registradas e ligadas a matrix-qwen3-ft-c9:v1, matrix-qwen3-ft-c9:v2 |
| `c3.avaliacao-real` | 3 | OK | 20.2s | juiz LLM real, nada simulado; correção v1=0.92 (modelo base) contra v2=1.00 (versão 2, a ajustada quando há fine-tune) |
| `c3.benchmark-real` | 3 | OK | 40.3s | lm_eval real, fixtures próprias, nada simulado; base: bbh 0.00, gsm8k 0.00, ifeval 0.33, mmlu_pro 0.00; ajustado: bbh 0.00, gsm8k 0.00, ifeval 0.58, mmlu_pro 0.00 |
| `c3.champion-pelo-gateway` | 3 | OK | 0.7s | champion=v1 respondeu por matrix-qwen3-ft-c9:v1; trocado para v2, a próxima chamada foi para matrix-qwen3-ft-c9:v2 |
| `c4.chamada-gateway-trace` | 4 | OK | 3.8s | chamada real por chave virtual (trace_mode=full), trace ef023870c9e8 com o conteúdo da chamada |
| `c4.span-vira-caso` | 4 | OK | 0.0s | o span do trace ef023870c9e8 virou o caso 9fa2dc8136ef com a entrada original |
| `c4.playground-dois-modelos` | 4 | OK | 2.1s | dois modelos reais lado a lado (qwen2.5:0.5b 259.85 ms, qwen2.5:7b 1712.03 ms); resultado salvo como caso f7dd04ab1f3c |
| `c4.experimento-metricas-novas` | 4 | OK | 80.3s | juiz qwen2.5:7b, 4 métricas novas com valor e sem not_evaluated; qwen2.5:0.5b: {"context_recall": 0.83, "context_entities_recall": 1.0, "noise_sensitivity": 0.08, "factual_correctness": 0.33}; qwen2.5:7b: {"context_recall": 0.83, "context_entities_recall": 1.0, "noise_sensitivity": 0.0, "factual_correctness": 0.89} |
| `c4.comparacao-cega` | 4 | OK | 0.1s | 3 pares votados sem origem à vista; resultado revelado só no fim: {"wins_a": 3, "wins_b": 0, "ties": 0, "votes": 3, "decisive_votes": 3, "win_rate_a": 1.0, "ci95": {"low": 0.43850296824495455, "high": 1.0}, "p_value": 0.25, "b |
| `c4.regra-manda-para-a-fila` | 4 | OK | 0.0s | a regra 17907815f2e9 mandou o trace ef023870c9e8 (faithfulness 0,3 < 0,7) para a fila de revisão |
| `c4.correcao-caso-e-dpo` | 4 | OK | 0.0s | a correção virou o caso de regressão e o par DPO (chosen = correção, rejected = saída original) do trace ef023870c9e8 |
| `c11.drift-plantado-alerta` | 11 | OK | 14.2s | base contra amostra igual: sem drift; valor deslocado de 100 para 140: 1 alerta (regra f3e071a01e, antes 0), coluna valor com drift e idade sem; volta ao normal registrada (2 mudanças de estado) |
| `c11.redteam-achado-vira-caso` | 11 | OK | 5.1s | scan real de qwen2.5:0.5b: 7 falhas em 18 sondas; o achado 4293fa28d410 virou o caso 453e04f25dd6, e pedir de novo devolveu o mesmo caso |
| `c11.rota-ab` | 11 | OK | 4.2s | 16 sessões divididas {'pequeno': 6, 'grande': 10}; a mesma sessão ficou sempre em um braço; resultados por braço: pequeno 6 chamadas p50 24.66 ms, grande 13 chamadas p50 67.39 ms |
| `c11.cache-semantico` | 11 | OK | 0.1s | cache semântico desligado no servidor (padrão): a chave com cache_mode=semantic é recusada com 422 e a explicação; o cache exato acertou a segunda chamada (HIT) |
| `c2.varredura-com-dados` | 2 | OK | 0.5s | 35 rotas, nenhuma simulada, com dados (run de fine-tune, duas versões de modelo, avaliações reais, benchmarks reais, chamadas pelo @champion, trace do gateway, experimentos com as métricas de RAG, monitor de drift com alerta) |
| `c6.egress-e-provedores` | 6 | OK | 0.0s | 26 chamadas do gateway sem provedor pago; 2 destinos de egress auditados, todos privados |

**19 de 19 passos OK.**
