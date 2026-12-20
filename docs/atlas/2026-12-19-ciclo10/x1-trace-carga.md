# X1 · Latência do gateway com o trace automático

Issue AND-125. O teste de carga do Ciclo 7 (`scripts/load_gateway_otlp.py`, `docs/atlas/2026-12-19-ciclo7/c1-carga.md`)
rodado duas vezes no mesmo commit, com `MATRIX_GATEWAY_TRACE=false` (o comportamento de antes da X1) e `true`.

Máquina: nuvem, 4 CPUs, Python 3.13.18, SQLite + spans em memória (a configuração de dev), provedor mock sem latência,
10 s por cenário depois de 2 s de aquecimento. Os números servem para comparar as duas rodadas; os de referência saem
do Mac na V1 (AND-128).

```
uv run --project server python scripts/load_gateway_otlp.py --concurrency 1,16 --duration 10 \
  --scenarios chat-miss,chat-hit,stream
```

| Cenário | Conc. | Req/s sem trace | Req/s com trace | p50 sem / com (ms) | p99 sem / com (ms) |
|---|---:|---:|---:|---:|---:|
| chat-miss | 1 | 125.8 | 125.2 | 7.71 / 7.76 | 10.98 / 12.36 |
| chat-miss | 16 | 154.6 | 156.8 | 27.43 / 25.76 | 1245.76 / 1052.50 |
| chat-hit | 1 | 124.8 | 129.5 | 7.82 / 7.36 | 11.21 / 12.45 |
| chat-hit | 16 | 151.2 | 163.1 | 26.35 / 24.29 | 1243.95 / 1045.56 |
| stream | 1 | 120.7 | 128.7 | 7.92 / 7.48 | 12.78 / 12.51 |
| stream | 16 | 150.5 | 150.3 | 29.36 / 25.68 | 1157.09 / 1250.72 |

Sem piora relevante: as diferenças ficam dentro da variação entre rodadas (o p99 com 16 clientes oscila centenas de
milissegundos de uma rodada para outra nos dois modos). O caminho da resposta só enfileira um registro; a montagem do
span, a redação e a gravação ficam na thread do trace.

Fica para a V1 no Mac: a mesma comparação com PostgreSQL + ClickHouse e com o Ollama nativo (`--provider ollama
--model local`), e conferir os spans no inspector.
