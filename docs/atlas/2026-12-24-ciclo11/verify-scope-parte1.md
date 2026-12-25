# Roteiro do escopo (verify-scope, parte 1)

Projeto da rodada: `verify-scope-1798160793`.

| Passo | Critério | Resultado | Tempo | Detalhe |
|---|---|---|---|---|
| `c2.varredura-projeto-novo` | 2 | OK | 1.0s | 32 rotas, nenhuma simulada, num projeto novo |
| `c3.finetune-mlx` | 3 | FALHOU | 0.0s | sem MATRIX_FINETUNE_BASE: o modelo base do fine-tune (formato MLX, pasta local) não está baixado; nada é baixado pelo roteiro |
| `c3.registro-e-serving` | 3 | OK | 0.3s | modelo verify-scope-1798160794: v1 e v2 registradas e ligadas a verify-scope-1798160794:v1, verify-scope-1798160794:v2 |
| `c3.avaliacao-real` | 3 | OK | 20.1s | juiz LLM real, nada simulado; correção v1=0.67 (base de teste) contra v2=0.33 (ajustado de teste) |
| `c3.champion-pelo-gateway` | 3 | OK | 0.2s | champion=v1 respondeu por verify-scope-1798160794:v1; trocado para v2, a próxima chamada foi para verify-scope-1798160794:v2 |
| `c2.varredura-com-dados` | 2 | OK | 0.3s | 32 rotas, nenhuma simulada, com dados (duas versões de modelo, avaliações reais, chamadas pelo @champion) |
| `c6.egress-e-provedores` | 6 | OK | 0.0s | 2 chamadas do gateway sem provedor pago; 1 destinos de egress auditados, todos privados |

**6 de 7 passos OK.** Falharam: c3.finetune-mlx
