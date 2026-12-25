# Roteiro do escopo (verify-scope, parte 1)

Projeto da rodada: `verify-scope-1798177359`.

| Passo | Critério | Resultado | Tempo | Detalhe |
|---|---|---|---|---|
| `c3.finetune-mlx` | 3 | OK | 6.2s | run a9ed2ba6f7be4ff58e888aaafea57470: 150 iterações LoRA, curvas train/val loss e mlx/peak_memory_gb, telemetria sys/gpu.0.memory_alloc_mb, sys/gpu.0.memory_used_mb, sys/gpu.0.renderer_utilization, sys/gpu.0.tiler_utilization |
| `c3.registro-e-serving` | 3 | OK | 3.4s | modelo verify-scope-1798177364: v1 e v2 registradas e ligadas a verify-scope-1798177364:v1, verify-scope-1798177364:v2 |
| `c3.avaliacao-real` | 3 | OK | 25.2s | juiz LLM real, nada simulado; correção v1=0.75 (base de teste) contra v2=1.00 (ajustado de teste) |
| `c3.champion-pelo-gateway` | 3 | OK | 0.7s | champion=v1 respondeu por verify-scope-1798177364:v1; trocado para v2, a próxima chamada foi para verify-scope-1798177364:v2 |

**4 de 4 passos OK.**
