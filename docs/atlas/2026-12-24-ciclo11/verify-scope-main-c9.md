# Roteiro do escopo (verify-scope, parte 1)

Projeto da rodada: `verify-scope-1798232797`.

| Passo | Critério | Resultado | Tempo | Detalhe |
|---|---|---|---|---|
| `c2.varredura-projeto-novo` | 2 | OK | 1.4s | 34 rotas, nenhuma simulada, num projeto novo |
| `c3.finetune-mlx` | 3 | OK | 4.7s | run 3e8d738ec2124402a81f5eb6692caa1c: 150 iterações LoRA, curvas train/val loss e mlx/peak_memory_gb, telemetria sys/gpu.0.memory_alloc_mb, sys/gpu.0.memory_used_mb, sys/gpu.0.renderer_utilization, sys/gpu.0.tiler_utilization |
| `c3.registro-e-serving` | 3 | OK | 3.4s | modelo matrix-qwen3-ft-c9: v1 e v2 registradas e ligadas a matrix-qwen3-ft-c9:v1, matrix-qwen3-ft-c9:v2 |
| `c3.avaliacao-real` | 3 | OK | 25.2s | juiz LLM real, nada simulado; correção v1=0.92 (modelo base) contra v2=1.00 (versão 2, a ajustada quando há fine-tune) |
| `c3.benchmark-real` | 3 | OK | 40.3s | lm_eval real, fixtures próprias, nada simulado; base: bbh 0.00, gsm8k 0.00, ifeval 0.33, mmlu_pro 0.00; ajustado: bbh 0.00, gsm8k 0.00, ifeval 0.58, mmlu_pro 0.00 |
| `c3.champion-pelo-gateway` | 3 | OK | 0.7s | champion=v1 respondeu por matrix-qwen3-ft-c9:v1; trocado para v2, a próxima chamada foi para matrix-qwen3-ft-c9:v2 |
| `c2.varredura-com-dados` | 2 | OK | 0.4s | 34 rotas, nenhuma simulada, com dados (run de fine-tune, duas versões de modelo, avaliações reais, benchmarks reais, chamadas pelo @champion) |
| `c6.egress-e-provedores` | 6 | OK | 0.0s | 2 chamadas do gateway sem provedor pago; 2 destinos de egress auditados, todos privados |

**8 de 8 passos OK.**
