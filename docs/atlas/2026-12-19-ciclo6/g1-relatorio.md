# G1 · Gateway: menos idas ao banco por requisição e teto em bytes do cache

Issue AND-86 (Ciclo 6). Cobre o resto do R-10 e o resto do Z1-L11.

## Benchmark: idas ao banco por requisição

`scripts/bench_gateway_roundtrips.py` manda `POST /api/v1/gateway/chat/completions` em processo (provedor
mock, sem rede) e conta, por requisição, o que o engine envia ao banco: pings do pool, transações abertas,
comandos e commits/rollbacks. No PostgreSQL cada um é uma ida (o psycopg manda `BEGIN` no primeiro comando
da transação). Mediana de 50 requisições, PostgreSQL 16 local (loopback), após aquecimento.

| Cenário | Antes (idas) | Depois (idas) | Antes (ms) | Depois (ms) |
|---|---|---|---|---|
| Chave do projeto, cache miss | 16 | 10 | 11,3 | 10,0 |
| Chave virtual com RPM/TPM e orçamento, miss | 33 | 14 | 18,3 | 12,8 |
| Mesma chave, cache hit | 33 | 14 | 18,3 | 11,8 |

Detalhe do caso da chave virtual: antes eram 8 transações (autenticação, janela da chave, janela do
projeto, reserva do orçamento, acerto da janela do projeto, acerto da janela da chave, acerto do gasto com
um `SELECT` a mais, linha de log), cada uma com um ping do `pool_pre_ping`. Depois são 3: autenticação,
admissão e acerto com log. Os milissegundos são de um banco no mesmo host; com o banco na rede, cada ida a
menos economiza a latência da rede.

Para repetir:

```
MATRIX_DATABASE_URL=postgresql+psycopg://... uv run --project server python scripts/bench_gateway_roundtrips.py
```

## O que mudou

- **Admissão em uma transação** (`GatewayRouter._admit_db`): janela da chave, janela do projeto e reserva
  do orçamento. Uma recusa em qualquer passo desfaz os anteriores. Antes, a janela da chave e a do projeto
  ficavam com a requisição contada mesmo quando o orçamento recusava; agora uma requisição recusada não
  conta em janela nenhuma. A ordem das recusas é a mesma de antes (chave, projeto, orçamento).
- **Acerto e log em uma transação** (`GatewayRouter._settle_db`): janelas, gasto da chave e a linha de
  `gateway_requests`. Vale para chat, cache hit, stream e embeddings. Se a transação conjunta falhar depois
  de o provedor responder, o acerto e o log são tentados de novo em separado, para um não derrubar o outro
  (como antes).
- **Ordem dos bloqueios**: admissão e acerto tocam as linhas na mesma ordem (janela da chave, janela do
  projeto, chave). Teste com 24 requisições simultâneas da mesma chave no PostgreSQL, sem deadlock e sem
  perder contagem.
- **Gasto devolvido em um comando** (`virtual_keys.record_usage_in`): o `UPDATE` com a guarda "não fica
  abaixo de zero" vem primeiro; o `SELECT` do aviso F-17 só roda quando a guarda falha.
- **Sem `pool_pre_ping` no caminho quente** (`storage/db.install_idle_ping`): só uma conexão parada há 30 s
  ou mais (`POOL_PING_IDLE_SECONDS`) leva ping ao sair do pool. Um ping que acusa conexão perdida descarta
  a conexão e o pool abre outra, como antes. Uma conexão usada há pouco que morreu falha no próprio comando;
  o SQLAlchemy então invalida o pool, e os keepalives TCP do Z1 do Ciclo 5 percebem um par mudo em cerca de
  um minuto.
- **Teto em bytes no cache do gateway** (`GatewayCache.max_bytes`, 256 MiB, e `max_bytes_per_project`,
  64 MiB): cada entrada conta o tamanho do JSON da resposta mais 512 bytes. A remoção segue o LRU, primeiro
  do próprio projeto e depois global. Uma resposta maior que o teto não entra no cache e não tira nada.
  `stats()` passa a mostrar `cached_bytes`.

## Testes

`server/tests/test_g1_gateway_roundtrips.py`, em SQLite e PostgreSQL: 26 testes, 22 deles falhavam no
código anterior (contagem de transações, recusa sem contagem, acerto que sobrevive à falha do log, stream e
embeddings, gasto em um comando, ping só em conexão parada, tetos em bytes). Ajustados:
`test_ai_gateway.py` (o teste de execução fora do event loop olha os passos novos),
`test_v1_readiness.py` e `test_z1_cycle5_clients_ready.py` (não esperam mais `pool_pre_ping`).

## Fica para depois

- A autenticação da chave virtual ainda é uma transação própria (uma ida a mais por requisição). Juntá-la à
  admissão mexe na dependência do FastAPI; não entra nesta fase.
- O caminho de erro (todos os provedores falharam) ainda acerta e registra em duas transações; é o caminho
  frio.
