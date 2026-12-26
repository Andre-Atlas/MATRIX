# Roteiro do escopo (verify-scope)

Projeto da rodada: `verify-scope-1798265959`.

| Passo | Critério | Resultado | Tempo | Detalhe |
|---|---|---|---|---|
| `c2.varredura-projeto-novo` | 2 | OK | 1.4s | 34 rotas, nenhuma simulada, num projeto novo |
| `c3.finetune-mlx` | 3 | OK | 5.3s | run c97767dfaa4643d1a183300e6ed1e1c7: 150 iterações LoRA, curvas train/val loss e mlx/peak_memory_gb, telemetria sys/gpu.0.memory_alloc_mb, sys/gpu.0.memory_used_mb, sys/gpu.0.renderer_utilization, sys/gpu.0.tiler_utilization |
| `c3.registro-e-serving` | 3 | OK | 4.6s | modelo matrix-qwen3-ft-c9: v1 e v2 registradas e ligadas a matrix-qwen3-ft-c9:v1, matrix-qwen3-ft-c9:v2 |
| `c3.avaliacao-real` | 3 | OK | 20.2s | juiz LLM real, nada simulado; correção v1=0.83 (modelo base) contra v2=1.00 (versão 2, a ajustada quando há fine-tune) |
| `c3.benchmark-real` | 3 | OK | 40.3s | lm_eval real, fixtures próprias, nada simulado; base: bbh 0.00, gsm8k 0.00, ifeval 0.33, mmlu_pro 0.00; ajustado: bbh 0.00, gsm8k 0.00, ifeval 0.58, mmlu_pro 0.00 |
| `c3.champion-pelo-gateway` | 3 | OK | 0.7s | champion=v1 respondeu por matrix-qwen3-ft-c9:v1; trocado para v2, a próxima chamada foi para matrix-qwen3-ft-c9:v2 |
| `c4.chamada-gateway-trace` | 4 | OK | 3.2s | chamada real por chave virtual (trace_mode=full), trace be950f07ca97 com o conteúdo da chamada |
| `c4.span-vira-caso` | 4 | OK | 0.0s | o span do trace be950f07ca97 virou o caso 4bf78919237e com a entrada original |
| `c4.playground-dois-modelos` | 4 | OK | 2.7s | dois modelos reais lado a lado (qwen2.5:0.5b 262.81 ms, qwen2.5:7b 2323.32 ms); resultado salvo como caso 53fa3c95d23e |
| `c4.experimento-metricas-novas` | 4 | OK | 65.3s | juiz qwen2.5:7b, 4 métricas novas com valor e sem not_evaluated; qwen2.5:0.5b: {"context_recall": 0.83, "context_entities_recall": 1.0, "noise_sensitivity": 0.05, "factual_correctness": 0.33}; qwen2.5:7b: {"context_recall": 0.83, "context_entities_recall": 1.0, "noise_sensitivity": 0.0, "factual_correctness": 0.67} |
| `c4.comparacao-cega` | 4 | OK | 0.1s | 3 pares votados sem origem à vista; resultado revelado só no fim: {"wins_a": 3, "wins_b": 0, "ties": 0, "votes": 3, "decisive_votes": 3, "win_rate_a": 1.0, "ci95": {"low": 0.43850296824495455, "high": 1.0}, "p_value": 0.25, "b |
| `c4.regra-manda-para-a-fila` | 4 | OK | 0.0s | a regra 1582ad3b0986 mandou o trace be950f07ca97 (faithfulness 0,3 < 0,7) para a fila de revisão |
| `c4.correcao-caso-e-dpo` | 4 | OK | 0.0s | a correção virou o caso de regressão e o par DPO (chosen = correção, rejected = saída original) do trace be950f07ca97 |
| `c11.drift-plantado-alerta` | 11 | OK | 14.2s | base contra amostra igual: sem drift; valor deslocado de 100 para 140: 1 alerta (regra fc481ab7b0, antes 0), coluna valor com drift e idade sem; volta ao normal registrada (2 mudanças de estado) |
| `c11.redteam-achado-vira-caso` | 11 | OK | 9.1s | scan real de qwen2.5:0.5b: 7 falhas em 18 sondas; o achado c314c2eef518 virou o caso b8e9e5dedd9e, pedir de novo devolveu o mesmo caso, e o caso entrou num experimento: redteam_defended = 0.0 (caiu no ataque), nada simulado |
| `c11.rota-ab` | 11 | OK | 4.0s | 16 sessões divididas {'grande': 8, 'pequeno': 8}; a mesma sessão ficou sempre em um braço; resultados por braço: pequeno 11 chamadas p50 25.03 ms, grande 8 chamadas p50 68.05 ms |
| `c11.cache-semantico` | 11 | OK | 0.1s | cache semântico desligado no servidor (padrão): a chave com cache_mode=semantic é recusada com 422 e a explicação; o cache exato acertou a segunda chamada (HIT) |
| `c11.drift-de-traces-e-webhook` | 11 | OK | 99.9s | janela igual: sem drift em output_tokens/latency_ms; janela plantada (respostas longas): drift em ['latency_ms', 'output', 'output_tokens']; monitor: 1 alerta e 1 webhook assinado (HMAC válido) entregue ao receptor local, chaves ['delivery_id', 'drift_report_id', 'event', 'fired_at', 'link', 'project_id'] |
| `c11.rota-ab-base-e-champion` | 11 | OK | 16.0s | 16 sessões: {'champion': 8, 'base': 8}; o braço base respondeu por ['matrix-qwen3-ft-c9:v1'] e o champion por ['matrix-qwen3-ft-c9:v2']; base: 8 chamadas, p50 95.86 ms, champion: 8 chamadas, p50 87.59 ms |
| `c11.memoria-e-latencia` | 11 | OK | 7.8s | juiz qwen2.5:7b, candidato qwen2.5:0.5b e embedding all-minilm carregados juntos: 6.3 GB no Ollama (6.3 GB na GPU) de 26 GB; memória disponível 4.5 GB, swap +0.00 GB; latência p50 sozinho/junto: juiz 413/421 ms, candidato 71/209 ms, embedding 3/7 ms |
| `c4.trace-com-ferramentas-em-streaming` | 4 | OK | 3.9s | stream com tools pelo qwen2.5:7b: 3 pedaços, ferramenta consultar_clima({"cidade":"Florianópolis"}); o span do trace  traz o nome e os argumentos da chamada |
| `c2.vetores-reais` | 2 | OK | 7.0s | projeção real: 100 pontos, motor pca-lite, embedding ollama/all-minilm, simulated=false; drift real (tema culinária → imposto de renda): simulated=false, nível critical, jsd 0.87416, centroide 0.299967 |
| `c2.varredura-com-dados` | 2 | OK | 0.4s | 35 rotas, nenhuma simulada, com dados (run de fine-tune, duas versões de modelo, avaliações reais, benchmarks reais, chamadas pelo @champion, trace do gateway, experimentos com as métricas de RAG, monitor de drift com alerta, monitor de drift de traces com webhook, traces de vetores (OTLP)) |
| `c6.egress-e-provedores` | 6 | OK | 0.0s | 137 chamadas do gateway sem provedor pago; 2 destinos de egress auditados, todos privados |

**24 de 24 passos OK.**
