# Roteiro do escopo (verify-scope)

Projeto da rodada: `verify-scope-1798298066`.

| Passo | Critério | Resultado | Tempo | Detalhe |
|---|---|---|---|---|
| `c11.drift-de-traces-e-webhook` | 11 | OK | 80.2s | janela igual: sem drift em output_tokens/latency_ms; janela plantada (respostas longas): drift em ['latency_ms', 'output', 'output_tokens']; monitor: 1 alerta e 1 webhook assinado (HMAC válido) entregue ao receptor local, chaves ['delivery_id', 'drift_report_id', 'event', 'fired_at', 'link', 'project_id'] |
| `c4.trace-com-ferramentas-em-streaming` | 4 | OK | 5.9s | stream com tools pelo qwen2.5:7b: 3 pedaços, ferramenta consultar_clima({"cidade":"Florianópolis"}); o span do trace bca55d177707 traz o nome e os argumentos da chamada |

**2 de 2 passos OK.**
