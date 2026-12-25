# V1 no Mac · fine-tune MLX real e telas com dados reais (AND-116)

Máquina: MacBook M5 Pro, 24 GB de memória unificada, Ollama nativo 0.40.25 (Metal), compose rebuildado do `main`.
Tudo local; só foram baixados os dois modelos base autorizados (`~/matrix-models`): `Qwen2.5-0.5B-Instruct-bf16`
(959 MB) e `Qwen3-0.6B-bf16` (1,1 GB). Nenhum dataset oficial de benchmark foi baixado.

## 1. `pytest -m mlx_live` (transformers 5.27.1)
`MATRIX_MLX_MODEL=.../Qwen2.5-0.5B-Instruct-bf16 pytest -m mlx_live sdk/python/tests/test_mlx_live.py`: **1 passou (11 s)**
com `transformers 5.27.1`, `mlx 0.33`. O `sdk/python/uv.lock` agora traz o extra `mlx` (pendência da AND-117).

## 2. Fine-tune pelo roteiro (`make verify-scope`, passo `c3.finetune-mlx`)
Base `Qwen3-0.6B-bf16`, LoRA rank 8, 8 camadas, batch 2, **150 iterações em ~5–10 s**, run próprio com
`system_interval=1.0`.

| Curva | Valor |
|---|---|
| `train/loss` | 3,89 (it. 10) → 1,11 → 0,32 → 0,09 (it. 150) |
| `val/loss` | 6,62 (it. 0) → 0,12 → 0,086 → 0,083 (it. 149) |
| `train/tokens_per_second` | 108 a 2762 |
| `mlx/peak_memory_gb` | 1,38 |

Telemetria do Metal no mesmo run (8 amostras): `sys/gpu.0.memory_alloc_mb` 3600–3792, `sys/gpu.0.memory_used_mb`
1285–1785, `sys/gpu.0.utilization` até 84 %, `sys/metal.peak_mb` até 1320, `sys/unified_memory.percent` ~60 %,
`sys/proc.rss_mb` ~1,5 GB. Ressalva: o dataset de ajuste é pequeno (fixtures do roteiro), então a perda de 0,09 é
memorização, não generalização; serve para provar o laço, não a qualidade do modelo.

## 3. Registro, serving, avaliação, benchmark e @champion (mesmo roteiro, **8 de 8 passos OK**)
Relatório completo: [`verify-scope-ft.md`](verify-scope-ft.md) / `.json`.

* v1 = base (`FROM` a pasta MLX) e v2 = fine-tune fundido (`export_for_ollama`), tags `matrix-qwen3-ft:v1/v2` no Ollama nativo.
* **Limite achado:** o Ollama 0.40 só importa safetensors das arquiteturas do motor MLX dele. `Qwen2.5-0.5B` falha com
  `unsupported MLX architecture` (mesmo reescrevendo o formato); `Qwen3-0.6B` importa. `mlx_lm fuse --export-gguf` só
  cobre llama/mixtral/mistral. Por isso o roteiro usa Qwen3 (documentado em `docs/local.md`).
* Avaliação com o juiz `qwen2.5:7b` (correção): base 0,50 contra ajustado 1,00 (rodada anterior: 0,75 contra 1,00).
  Fixture própria, o selo "não comparável" aparece na tela.
* Benchmark real (`lm_eval`, host worker, fixtures próprias, limite 20): base bbh 0,00, gsm8k 0,00, ifeval 0,33,
  mmlu_pro 0,00; ajustado bbh 0,00, gsm8k 0,00, ifeval 0,58, mmlu_pro 0,00. Os zeros são do formato (o Qwen3 pensa
  antes de responder) e o ifeval com 20 itens tem ruído de ±0,1: não é evidência de ganho do fine-tune.
* `@champion`: v1 respondeu pelo gateway, troca do alias levou a chamada para v2. Duas chamadas, nenhum provedor
  pago, destinos de egress privados.

## 4. Telas com dados reais (`apps/web/e2e/real-data.cjs`, compose real, não o demo)
Rodada final: **28 verificações, todas passam** (projeto, modelos, versões com tag e digest, painel de avaliação
com o selo, **Leaderboard base × fine-tune** na página do modelo, benchmarks com o radar, experimentos, comparações
cegas, playground, drift, gateway, segurança, sandboxes, datasets, linhagem, operations, run do fine-tune com a
telemetria da GPU) com **axe sem violação** e sem erro no navegador. Capturas em `screenshots/real-*.png`.

Na primeira rodada achou e corrigiu (commit desta branch):

| Achado | Correção |
|---|---|
| React #418 (hidratação) em `/benchmarks`: `Math.sin/cos` do radar dava dígitos diferentes no servidor e no navegador; `<title>` com texto misto | coordenadas arredondadas a 2 casas (`lib/benchmarks.ts`), `<title>` com um só texto |
| axe `color-contrast` (serious) em `/runs`, detalhe do run (36 nós), `/traces` | `text-zinc-500/600` → `text-zinc-400` nas telas de runs e traces, no `ConfirmButton` e na legenda dos gráficos |
| axe `definition-list`: `<div>` solto dentro de `<dl>` (Git e Environment) | remoto e plataforma saem da `<dl>` |
| axe `scrollable-region-focusable`: lista de pacotes com rolagem sem foco | `tabIndex=0` e `aria-label` |

`npx tsc --noEmit` limpo, `vitest` 949 testes passam.

## 5. `make verify-local` completo
**10 de 10 passos OK**: compose, saúde dos 4 serviços, modelos do Ollama e imagem do sandbox, chat e embedding,
banco isolado, **pytest do servidor com PG + ClickHouse + RustFS + Docker + Ollama: 4461 passaram, 2 puladas
(permitidas, `check_skips --strict-local` sem inesperadas), 19 min**, ruff.

## 6. Roteiro: ajustes feitos
`scripts/verify_scope.py` ganhou: limpeza de projetos `verify-scope-*` antigos no limite de 5, run de fine-tune com
telemetria a 1 s, base real como v1 e fine-tune fundido como v2, passo `c3.benchmark-real` (exige `matrix-worker` no
host com o extra `engines`; sem ele sai FALHOU), `MATRIX_SCOPE_MODEL_NAME`, e o Makefile traz `mlx`/`mlx-lm[train]`.
