# V1 do Ciclo 9 e partes da V1 do Ciclo 10 no Mac (AND-116, AND-128)

MacBook Pro M5 Pro (24 GB de memória unificada), Ollama nativo 0.40.25 com Metal, compose do main 791f647. Nenhum modelo
base nem dataset oficial foi baixado.

## AND-116 (Ciclo 9)

| Passo | Resultado |
|---|---|
| M0: endpoints do `.env` vazios, `llm-up`/`llm-pull`, chamada pelo contêiner via `host.docker.internal`, `ollama ps` | passou: 100% GPU (ver AND-112) |
| `ollama create` real a partir de modelo instalado | `matrix-v1ciclo9:v1` (FROM qwen2.5:0.5b) e `:v2` (FROM qwen2.5:1.5b), cada um com um SYSTEM |
| Registrar versões (`log_model`) e ligar à tag (`registry.serve`) | v1 e v2 do modelo `assistente-v1`, digest conferido pelo servidor |
| `@champion` pelo gateway (`matrix/assistente-v1@champion`) | champion=v1 → resposta de `matrix-v1ciclo9:v1`; `PUT` do alias para v2 → a **próxima** chamada já foi para `:v2`, sem mudar o app. Cada chamada gerou trace |
| Avaliação real da versão (A1) | experimento com golden dataset de 3 itens: juiz `qwen2.5:7b`, `judge_kind=llm`, `simulated=false`; correctness 0,33 (0.5b, esperado) |
| Benchmark real da versão | **não rodou no compose**: `lm-eval is not installed`. É por desenho (docs/local.md: benchmarks reais rodam no servidor do host com `uv sync --extra engines`); a avaliação recusou virar simulação (`require_real`). Fica para uma rodada com o servidor no host |
| Telemetria do Apple Silicon (H1) | `AppleSiliconBackend` real: chip `Apple M5 Pro`, 16 núcleos de GPU; durante uma geração do 7b: GPU 98%, memória da GPU 6,5 GB, memória unificada 83,5% de 24 GB, swap 1,7 GB, pressão 2. Nada pediu `sudo`. Saída real do `ioreg` gravada em `sdk/python/tests/fixtures/ioreg/agx_m5_pro.plist` com teste |
| `make verify-local` | 9 de 10 passos OK; o pytest do servidor deu 3886 passed e 2 failed, os dois no mesmo teste (`test_n2_items_and_runs`, corrigido neste PR: esperava o juiz simulado, mas com o Ollama no ar o juiz padrão é real); ruff e skips permitidos OK. Não repeti a rodada de 17 min depois da correção |
| Telas de L1 (versão servida, painel Evaluation, leaderboard) e axe | **não conferidas nesta rodada** |
| Fine-tune LoRA com MLX-LM | **não feito**: precisa baixar o modelo base (espera o OK). `mlx` nem está instalado. O run com `sys/metal.*` e o relatório `system_telemetry` ficam para depois do OK |

## AND-128 (Ciclo 10), partes do main

- **X1, trace do gateway:** chamada normal e `stream:true` pelo gateway local: span `gateway.chat_completions` com modelo,
  tokens, custo zero; no streaming TTFT de 326 ms. Com `traceparent` o span ficou filho do span do app, no mesmo trace.
  `trace_mode` por chave (PATCH) pede papel admin e não foi exercitado; a carga com trace ligado/desligado não foi rodada.
- **N1, RAG:** `pytest -m engines tests/test_evals_ollama_judge_live.py -k rag` passou com o juiz local. Experimento com
  as quatro métricas, tempo por caso e calibração v3 **não foram feitos**.
- **C1, comparação cega:** 0.5b contra 7b em 6 prompts; voto só pela API; ao concluir (status `done`) o resultado traz
  vitórias A/B, taxa de vitória 1,0, IC95 [0,61; 1,0] e p = 0,03125 (= 2·0,5⁶, coerente). `qwen2.5:1.5b` foi recusado
  nos experimentos por não estar na lista de modelos aprovados do operador (comportamento correto).
- **D1, dataset sintético:** teste ao vivo `-m engines tests/test_d1c10_synthetic_live.py` passou. Job pela API com
  `dry_run` e 10 pares: não feito.
- **I1:** ver `docs/atlas/2026-12-19-ciclo10/i1-trace-sandbox.md`.
- Medir memória com juiz e candidato juntos: o `ollama ps` mostrou `qwen2.5:7b` 5,6 GB + `matrix-v1ciclo9:v1` 693 MB
  carregados ao mesmo tempo, ambos 100% GPU.
