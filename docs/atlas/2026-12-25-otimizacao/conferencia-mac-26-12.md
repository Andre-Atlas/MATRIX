# Conferências do Mac depois do PR #151 (26/12)

Stack completa de pé (compose do `main` reconstruído, worker do host com `sandbox.run`, Ollama nativo).

1. **Drift de traces** (`c11.drift-de-traces-e-webhook`): OK em 80 s. Janelas iguais sem drift (inclusive na coluna `input`, que agora tem dados); janela plantada com drift em `latency_ms`, `output` e `output_tokens`; 1 alerta e 1 webhook com HMAC válido. Saída: `conferencia-pr151.md`.
2. **Ferramentas em streaming** (`c4.trace-com-ferramentas-em-streaming`): OK. A chamada `consultar_clima({"cidade":"Florianópolis"})` está na saída do span, não só no texto do pedido.
3. **Tela do sandbox com execução real** (run Docker `c10-sandbox`, 233 ms, `exit 0`): o cartão diz "one Docker container per task" e o subtítulo "Agent evaluations isolated in Docker containers (Inspect AI)"; nada de Kubernetes. Texto em `conferencia-sandbox-texto.txt`, capturas em `screenshots/`.
   **Achado, corrigido no PR #154:** a coluna Scorer mostrava "pytest" numa run cujo avaliador era `file_exists` (a tela lia `scorer_config.type`, que não existe, com "pytest" fixo). Agora lê `scorer_config.name`. O filtro de runtime também oferecia "Local Sandbox", recusado pela API; saiu.
