# I1 (AND-123): transcrição do sandbox como trace — evidência no Mac

Execução **real**, sem simulação: Inspect AI 0.3.293 em container Docker endurecido (`matrix-sandbox-inspect:0.3.293`),
modelo `qwen2.5:7b` no Ollama nativo (Metal), `sync_exec` pela API, armazenamento de spans em memória.

```
run completed 1.0 sha256:034fea8460e0 model qwen2.5:7b None

transcript add passed trace_id <hex>
   AGENT sandbox.sample add 483ms ok  in=0 out=0 '42'
     LLM llm.generate 181ms ok qwen2.5:7b in=18 out=3 '42'
     EVALUATOR scorer.includes 302ms ok  in=0 out=0 '{"value": 1.0, "answer": "42", "explanation": "42"'

transcript capital passed trace_id <hex>
   AGENT sandbox.sample capital 906ms ok  in=0 out=0 'Paris'
     LLM llm.generate 413ms ok qwen2.5:7b in=15 out=2 'Paris'
     EVALUATOR scorer.includes 493ms ok  in=0 out=0 '{"value": 1.0, "answer": "paris", "explanation": "'
```

Mais o teste `docker` `test_live_inspect_eval_with_ollama` (agora também confere a árvore do trace). Detalhes de
desenho em `docs/sandbox-trace.md`. A linha do `EVALUATOR` cobre o intervalo entre o fim da última chamada ao modelo e o
fim da amostra (pontuação mais a sobrecarga do Inspect).
