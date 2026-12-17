# Auditoria de PERFORMANCE - ciclo 3 (tudo local), tarefa C9a

- Base auditada: branch `ccr-9443eae6-fk5867`, HEAD `7d70e8c`, diff `9a1693d..HEAD -- server` (66 arquivos).
- Escopo: gateway (router, SSE, reserva de orcamento, pool httpx, cache, rate limiter), benchmarks reais, sandboxes Inspect, safety, data-sets (manifestos de ate 100k arquivos), vetores (A1), lineage/sweeps/modelos, workers (claim e leases), indices da migracao 0010.
- Fora de escopo (ja registrado, nao repetido): S-4 (projecao/drift sem cache) em `seguranca.md`; achados de `falhas-silenciosas.md`.
- Nenhum arquivo de producao ou teste existente foi alterado; nada foi commitado. Scripts, seeds e saidas ficaram no scratchpad da sessao, fora do repositorio.

## Metodo e ambiente

- Maquina unica: 4 cores, 16 GB; PostgreSQL 16.15 (`shared_buffers` 128 MB, `work_mem` 4 MB). Cliente de carga, modelo falso e API competem pelo mesmo CPU, entao as latencias absolutas sob concorrencia sao pessimistas; o que vale e a comparacao antes/depois dentro da mesma medicao.
- Banco descartavel `matrix_c9_perf` (criado e removido por mim). Dados sinteticos por `generate_series`: 90k `data_set_files` em 3 versoes (mais 2,2 M de linhas de ruido de outros projetos), 200k `artifacts`, 60k `runs` (5k no projeto medido), 30k `benchmark_runs`, 30k `sandbox_runs`, 15k `safety_scans` (5k no projeto medido, 25 findings de ~4 KB cada, ~108 KB por scan), 220k `jobs` (20k `queued`), 300k `gateway_requests` e `audit_log`, 10k `gateway_virtual_keys`, 100k arestas de lineage. `ANALYZE` rodado antes dos EXPLAIN.
- Rotas cronometradas com `TestClient` (minimo de 3 repeticoes) e, para concorrencia, com `uvicorn` real em subprocesso + modelo OpenAI-compativel falso com atraso configuravel (`/chat/completions`, stream e `/embeddings`), e uma sonda de `/health` e `GET /api/v1/runs` em paralelo. O Ollama real nao recebeu carga; so o falso.
- Contagem de SQL por requisicao via `before_cursor_execute`.
- Limites de leitura: `lm-eval` nao esta instalado (a imagem do servidor nao instala o extra `engines`) e nao ha Docker para o Inspect; esses dois caminhos foram auditados so por leitura (secao "Nao verificado").

## Resumo por severidade

| Severidade | Qtde | IDs |
|---|---|---|
| CRITICAL | 0 | - |
| HIGH | 1 | R-1 |
| MEDIUM | 4 | R-2, R-3, R-4, R-5 |
| LOW | 5 | R-6, R-7, R-8, R-9, R-10 |
| Nao verificado | 4 | N-1 a N-4 |

Padrao comum: o ciclo 3 trouxe chamadas lentas (modelo local, manifestos grandes, calculo em Python puro) para dentro de rotas sincronas que dividem o mesmo pool de threads (40) e o mesmo pool de conexoes (5+10), e para dentro de travas de projeto. Os indices da migracao 0010 estao corretos para as consultas quentes medidas; nenhum achado e de indice faltando.

---

## Achados

### R-1 [HIGH] Chat/embeddings local nao-stream prendem uma thread por chamada e esgotam o pool compartilhado (atinge `/health` e a API toda)

- Local: `server/src/matrix_server/gateway/ollama.py:86` (`_post_sync`), `:141` e `:198` (`run_in_threadpool(self._post_sync, ...)` em `complete` e `embed`); timeout total `gateway/local_catalog.py:36` (`local_timeout_seconds = 300`); `app.py:65-67` (`/health` e `def` sincrona); `deploy/compose.yaml:116-120` (healthcheck da api, `timeout: 3s`).
- Descricao: toda chamada nao-stream ao provedor local ocupa uma thread do pool padrao do anyio (40 threads) durante a chamada inteira ao modelo, que em CPU leva segundos e pode chegar a 300 s. O mesmo pool atende todas as rotas `def` (incluindo `/health`), as dependencias sincronas e todos os `run_in_threadpool` do proprio gateway (`_admit`, `_settle`, `_record_log`). Com 40 chamadas lentas em voo, qualquer outra rota espera uma thread. O modelo local e unico, entao 40 requisicoes simultaneas de um MEMBER bastam. O caminho de stream (`gateway/local_stream.py`, httpx assincrono) nao tem o problema.
- Medicao (API real em subprocesso, modelo falso respondendo em 3 s, chat nao-stream concorrente; sondas em paralelo):

| Chats simultaneos | Latencia do chat | `/health` | `GET /api/v1/runs` |
|---|---|---|---|
| 10 | 3,3 s | p50 5 ms | p50 11 ms |
| 40 | p50 3,3 s | p50 1142 ms, max 2142 ms | p50 1193 ms |
| 80 | p50 6,3 s, max 6,8 s (fila atras das 40 threads) | p50 1484 ms, max 2718 ms | p50 2575 ms, max 5286 ms |

  Com 80 chats o limitador de threads ficou em 40/40 em uso e 40 esperando. Com 80 streams simultaneos o `/health` ficou em p50 5 ms e `/runs` em p50 13 ms (streams nao seguram thread). Com 200 streams, o excesso de saltos `run_in_threadpool` por requisicao ja degrada: chat p50 6,8 s, `/health` max 4687 ms, `/runs` max 5404 ms (acima dos 3 s do healthcheck; o compose so marca `unhealthy`, mas qualquer `depends_on: service_healthy` ou balanceador que use essa sonda passa a ver a api como fora).
- Fix sugerido: (a) caminho nao-stream assincrono com `httpx.AsyncClient` (como `local_stream` ja faz) em vez de `run_in_threadpool`; (b) enquanto isso, um limitador dedicado (semaforo por projeto e global, menor que 40) na entrada de `complete`/`embed`, devolvendo 429 em vez de enfileirar; (c) tornar `/health` `async def` (nao usa I/O) para que nao dependa do pool; (d) reduzir os saltos `run_in_threadpool` por requisicao (ver R-10).

### R-2 [MEDIUM] `next_trial` de sweeps: retentativa otimista refaz leitura de historico e sugestao; vazao despenca e falha com agentes simultaneos

- Local: `server/src/matrix_server/sweeps/service.py:229-336` (laco `for attempt in range(MAX_NEXT_RETRIES)`, `MAX_NEXT_RETRIES = 64`, `:32`); `:257` (`_scored_trials_for_tpe`, O(n) do historico, antes do `FOR UPDATE`); CAS em `next_index` em `:293-300`; `time.sleep` na retentativa `:334`.
- Descricao: cada chamada le o sweep sem trava, le todo o historico (TPE/bayes), calcula a sugestao e so entao trava e faz o compare-and-swap em `next_index`. Quem perde a corrida faz `rollback` e `continue`, repetindo a leitura do historico e a sugestao inteiras. Com N agentes pedindo o proximo trial ao mesmo tempo (partida sincronizada de um sweep), o trabalho total cresce de forma superlinear e cada tentativa perdida e desperdicio puro.
- Medicao (API em processo, `TestClient` por thread, sweep TPE com 300 trials ja pontuados; mesma sequencia com `method: random` e 100 trials):

| Chamadores simultaneos | Vazao (TPE) | p50 / p95 / max | SQL por chamada |
|---|---|---|---|
| 1 | 26,4/s | 36 / 47 / 47 ms | 15,0 |
| 4 | 10,0/s | 355 / 949 / 1203 ms | 35,4 |
| 8 | 5,1/s | 1232 / 3133 / 4224 ms | 60,8 |
| 16 | 3,1/s | 2628 / 12838 / 18567 ms | 91,6 |

  `random`: 1 chamador 43,7/s e 13 SQL; 16 chamadores 14,0/s, p95 2474 ms e 72,3 SQL por chamada (a retentativa em si, sem custo do TPE, ja custa 5,5x consultas). Com 32 chamadores simultaneos no TPE: 6 de 156 chamadas falharam com 409 e houve `QueuePool limit of size 5 overflow 10 reached` (cada tentativa segura uma conexao), com vazao de 1,4/s e p50 de 14,4 s. Sequencial (1 chamador) o custo e baixo e quase constante: 16-59 ms em 1000 trials.
- Fix sugerido: alocar o indice primeiro, de forma atomica e curta (`UPDATE sweeps SET next_index = next_index + 1 ... RETURNING` ou `SELECT ... FOR UPDATE` no inicio), e so depois ler o historico e sugerir para aquele `trial_index` (a sugestao e deterministica por indice e semente). Se precisar manter o CAS, nao refazer a leitura do historico a cada tentativa (reusar `scored`).

### R-3 [MEDIUM] `POST /data-sets/{name}/versions` com manifesto grande: ~7 s, +320 MiB de RSS, e segura a trava de cota do projeto (bloqueia uploads de artefatos)

- Local: `server/src/matrix_server/api/data_sets.py:329-347`; `data_sets/service.py:133-210` (`resolve_manifest`, carrega objetos ORM `Artifact` completos em blocos de 500), `:278-327` (`create_version`, `executemany` de uma linha por arquivo), `:333-335` (`lock_for_new_version` -> `lock_quota`); `artifacts/service.py:135`; `api/artifacts.py:247,474`.
- Descricao: a rota trava a linha do data-set (`FOR UPDATE`) e a trava consultiva de cota do projeto (`pg_advisory_xact_lock`) do comeco ao commit. Dentro dela roda tudo: validacao de caminhos, 170 consultas `IN` carregando entidades `Artifact` inteiras, hash do manifesto e o insert de 85k linhas. A mesma trava de cota e usada por upload de artefato, exclusao de artefato e outras versoes do projeto, entao o projeto inteiro fica serializado enquanto dura.
- Medicao (manifesto por `artifact_id`, `TestClient`):

| Arquivos | Corpo | Tempo | SQL | RSS maximo |
|---|---|---|---|---|
| 1 000 | - | 221 ms | 12 | - |
| 20 000 | - | 1371 ms | 49 | 194 MiB |
| 85 000 | ~8 MB | 7317 ms | 179 | 114 -> 433 MiB (+~320 MiB) |

  Divisao do caso de 85k: parse pydantic 214 ms; `resolve_manifest` 2687 ms (RSS 329 MiB); `create_version` (hash + insert) 2882 ms; commit 5 ms; ~5,6 s sob as duas travas.
  Efeito na trava: com um POST de 85k em andamento, um upload de artefato de 2 KB iniciado 2 s depois levou 5237 ms (baseline sem concorrencia: 250 ms) e so terminou quando a versao fez commit. Nova repeticao: criacao 7200 ms, upload bloqueado 5238 ms.
- Fix sugerido: selecionar so as colunas necessarias (`id, sha256, size, media_type`) em vez de entidades ORM; `INSERT ... SELECT` ou `COPY` a partir de uma tabela temporaria em vez de `executemany` de 85k dicionarios; adquirir a trava de cota so depois da validacao e do resolve (ou resolver sem a trava e revalidar `status='ready'` em um unico `INSERT ... SELECT ... WHERE EXISTS` sob a trava); considerar limite de 100k linhas com corpo de 10 MB (`limits.py`, `LARGE_JSON_ROUTES`) combinado com o limite de concorrencia por projeto.

### R-4 [MEDIUM] `identify_knowledge_gaps` e PCA-lite/k-means em Python puro dentro da requisicao: 1,6 s com 400 itens de 384 dimensoes, e disputa o GIL com o event loop

- Local: `server/src/matrix_server/vectors/projection.py:160-161` (`cosine_distance` recalcula as duas normas a cada par), `:362-399` (`identify_knowledge_gaps`, O(consultas x documentos x dim)), chamado em `:475` e `:589` (este ultimo no caminho real com Ollama); `:171-250` (`project_embeddings`) e `:253-324` (`cluster_embeddings`) no caminho simulado; `api/vectors.py:72` (`max_items = 400`), `:193-240` (`limit` so corta depois da projecao inteira).
- Descricao: mesmo no caminho real (embeddings do Ollama + UMAP/HDBSCAN), a deteccao de lacunas e um laco Python de pares sem vetorizar, e o `limit` do cliente nao reduz o calculo. S-4 ja cobre a falta de cache e o custo de embeddings; este achado e o custo de CPU do calculo em si, que se repete a cada chamada.
- Medicao (microbenchmark do proprio modulo, vetores aleatorios; 400 itens = o teto de `max_items`):

| dim | consultas x docs | gaps | pca-lite | k-means |
|---|---|---|---|---|
| 64 | 200 x 200 | 372 ms | 300 ms | 335 ms |
| 384 | 100 x 100 | 266 ms | 565 ms | 241 ms |
| 384 | 200 x 200 | 1618 ms | 1157 ms | 487 ms |
| 384 | 300 x 100 | 1005 ms | 1332 ms | 522 ms |
| 768 | 200 x 200 | 2997 ms | 3068 ms | 1541 ms |

  Efeito no event loop (200 x 200, 384 dim, uma thread do pool rodando `identify_knowledge_gaps`): latencia de um ticker assincrono passou de p50 0,14 ms para p50 5,3 ms (max 11 ms); com 4 requisicoes simultaneas, p50 20,6 ms, p99 82 ms, max 143 ms (as 4 serializam pelo GIL).
- Fix sugerido: vetorizar com numpy (ja e dependencia transitiva do caminho real) ou pre-normalizar uma vez e usar produto escalar; limitar os pares (top-k por ANN ou amostragem) e cachear o resultado por (projeto, hash dos textos); aplicar `limit` antes do calculo quando o parametro permitir.

### R-5 [MEDIUM] Prompts grandes custam ~160 ms de CPU no event loop por requisicao (contagem de tokens, chaves de cache sob trava global)

- Local: `server/src/matrix_server/gateway/tokens.py:23-29` (`estimate_text_tokens`, laco Python por caractere); `gateway/router.py:1262` e `:1542` (chamado dentro de `async def route_chat_completion` / `open_chat_stream`, sem sair do event loop); `gateway/cache.py:139-182` (`get`: chave semantica calculada **dentro** de `with self._lock`, `:150-158`) e `:184` (`set`).
- Descricao: o corpo JSON aceita ate 2 MB; para um prompt desse tamanho a requisicao faz, de forma sincrona no event loop: contagem de tokens, normalizacao por regex + JSON + SHA para a chave semantica (dentro da trava global do cache), e de novo no `set`. Enquanto isso nenhuma outra requisicao e atendida (nem `/health`).
- Medicao (prompt de 1,9 MB): `estimate_messages_tokens` 38,5 ms; `cache.get` (miss) 57,9 ms (chave semantica 56,7 ms; exata 4,7 ms); `cache.set` 59,8 ms; total ~160 ms de CPU bloqueando o loop. Prompt de 200 KB: 4 / 5,6 / 5,6 ms. Prompt de 10 KB: 0,2-0,3 ms. Cache cheio (10k entradas): `set` com varredura de evicao 0,9 ms e `stats` 0,3 ms (sem problema).
- Fix sugerido: contar com `text.isascii()` + `len(text.encode())` em vez de laco por caractere; calcular a chave semantica fora da trava e so quando o cache esta habilitado e ha candidato; mover prompts acima de ~64 KB para `run_in_threadpool`; limitar o tamanho de entrada que e cacheado.

### R-6 [LOW] Diff de versoes recalcula contagens e a uniao inteira a cada pagina

- Local: `server/src/matrix_server/data_sets/service.py:364-390` (`diff_query`, `UNION ALL` com `NOT EXISTS`), `:393-410` (`diff_counts`); `api/data_sets.py:424-463` (a rota chama `diff_counts` em toda pagina).
- Descricao: a paginacao e por keyset, mas o plano ordena toda a uniao (top-N sobre anti-join paralelo) e `diff_counts` refaz duas agregacoes sobre as duas versoes em cada pagina.
- Medicao (versoes de ~90k arquivos, 5% alterados): EXPLAIN da pagina v1->v2 294 ms; `diff_counts` 83 ms; join de inalterados 31 ms. Rota: pagina 1 310 ms, pagina 2 573 ms, versoes disjuntas (v1..v4) 298 ms, `kind=added` 151 ms. Por comparacao, listar arquivos de uma versao: 16 ms (limit 200), 21 ms (limit 1000); prefixo: 50 ms (o `LIKE 'prefixo%'` nao usa faixa de indice porque a colagem do banco e `C.UTF-8` por libc, e faz bitmap scan da versao inteira, 16-18 ms com 90k).
- Fix sugerido: devolver `counts` so na primeira pagina (ou so quando pedido) e cacheavel por par de versoes (versoes sao imutaveis); `text_pattern_ops` ou `COLLATE "C"` no indice de `path` para o filtro de prefixo.

### R-7 [LOW] `GET /gateway/stats` agrega todas as linhas da janela de retencao do projeto a cada chamada

- Local: `server/src/matrix_server/gateway/router.py:1867-2010` (`get_stats`, uma agregacao com `percentile_cont` p50 e p99 sobre `gateway_requests` do projeto nos ultimos `retention_days`); `api/gateway.py:440-446`.
- Descricao: custo O(requisicoes do projeto na janela), recalculado a cada chamada de painel; o percentil exige ordenar as latencias.
- Medicao: projeto com 100k requisicoes em 30 dias: EXPLAIN 57 ms (Seq Scan de 300k linhas filtrando 100k); rota 77 ms. `GET /gateway/logs?limit=1000` 27 ms (indice `ix_gateway_requests_ts` em ordem inversa); limpeza por `ts` usa indice (0,08 ms); chave virtual por prefixo (indice unico) 0,1 ms. Cresce linearmente: nao medido acima de 100k.
- Fix sugerido: cache curto (5-10 s) por projeto, ou tabela de agregados por hora; percentis aproximados sobre amostra recente (o caminho SQLite ja usa `stats_percentile_sample_size`).

### R-8 [LOW] `GET /safety/scans` carrega o JSON `findings` de cada scan e o descarta

- Local: `server/src/matrix_server/api/safety.py:361-381` (`select(SafetyScan)` completo, `_scan_out(..., with_findings=False)`; contagem por subconsulta e paginacao por `OFFSET`).
- Descricao: a lista nao devolve `findings`, mas a coluna e carregada e decodificada por scan.
- Medicao (5k scans no projeto, ~108 KB de `findings` cada, sintetico): rota 38 ms (limit 50, 3 SQL, 37 KiB de resposta), 51 ms (limit 100), 44 ms com `offset=4900`. O EXPLAIN da pagina sem ler o JSON toasted e 2,7 ms (3,0 ms com offset 4000): os ~35 ms restantes sao leitura/decodificacao de ~5 MB de `findings` por pagina. `count(*)` 0,7 ms; contagem de scans abertos 0,7 ms; so existe `ix_safety_scans_project_id` e o top-N sobre 5k linhas e barato, entao nao ha problema de indice nessa escala. O tamanho real dos findings depende das sondas (25 por scan no maximo).
- Fix sugerido: `defer(SafetyScan.findings)` (ou selecionar colunas) na lista; `(project_id, created_at)` so se a escala de scans por projeto passar de dezenas de milhares.

### R-9 [LOW] `claim` de jobs ordena toda a fila `queued` a cada reivindicacao

- Local: `server/src/matrix_server/storage/jobs.py:53-64` (`_claimable`), `:126-143` (`_claim_postgres`: `ORDER BY created_at LIMIT 1 FOR UPDATE SKIP LOCKED`); indice `ix_jobs_status_run_after` (`storage/models.py:332`).
- Descricao: o indice cobre `(status, run_after)`, nao `created_at`; o plano faz bitmap scan de todos os `queued` + sort e so entao `LIMIT 1`. Com a lista de `kinds` do worker, linhas de outros tipos sao lidas e descartadas.
- Medicao (220k jobs: 20k `queued`, 3 `running`): claim 11,3 ms (20 000 linhas ordenadas); com filtro de `kinds` sem correspondencia 2,4 ms (20 003 linhas descartadas); `_expire_exhausted` 0,02 ms. Com fila vazia/curta o custo e desprezivel; cresce com o backlog (efeito pratico quando muitos scans/benchmarks sao enfileirados de uma vez, cf. S-1).
- Fix sugerido: indice parcial `(created_at) WHERE status = 'queued'` ou ordenar por `(run_after, created_at)` casando com o indice existente; `kind` no indice se houver varios workers especializados.

### R-10 [LOW] Custo fixo por requisicao do gateway: 5-10 idas ao banco com pre-ping e criacao de cliente/SSL por chamada local

- Local: `server/src/matrix_server/gateway/router.py:1102` (`_admit`), `:1172` (`_settle`), `:1228-1446`, `:1511-1623`; `egress/local_models.py:238` (`local_model_client`, novo cliente por chamada); `egress/client.py` (contexto SSL novo); `gateway/local_stream.py:121` (`buf = buf[idx + 1:]` por linha).
- Descricao e medicao: para sessao de MEMBER, chat nao-stream: 5 SQL, 5 checkouts de conexao (cada um com `SELECT 1` do `pool_pre_ping`), 4 commits, mediana 24,3 ms de overhead com modelo instantaneo. Com chave virtual (rpm/tpm + orcamento): 9 SQL/checkouts/commits, 32,3 ms; chave virtual + stream: 10, 37,1 ms. Por chamada local: `httpx.create_ssl_context` 3,7-4,3 ms (mesmo para http loopback), `local_model_client()` 4,3-4,9 ms, uma conexao TCP nova (`max_keepalive_connections=0`) e uma linha em `audit_log` com commit; objetos de configuracao ~4-6 por requisicao (~1 ms). Vazao com modelo instantaneo (processos separados): membro 35 req/s (c=1), 48,6 (c=8), 40,2 (c=32); chave virtual 18,7 / 37,8 / 31,9; chave virtual stream 21,4 / 23,3 / 17,7 (p50 1657 ms em c=32). A vazao nao sobe (e cai) com a concorrencia: linhas quentes `gateway_rate_windows`/`gateway_virtual_keys` e saltos de thread. Sem exaustao do pool de banco nessa carga (`checkedout` <= 2). Irrelevante frente a um modelo de ~2 s, mas e ~4,3 ms de CPU dos ~24 ms de overhead e define o teto de vazao de caminhos rapidos (cache, modelos remotos).
- Fix sugerido: reusar um `ssl.SSLContext` e um cliente por provedor; agrupar `_admit`/`_settle`/log em menos transacoes; remover `pool_pre_ping` do caminho quente (usar `pool_recycle`) ou aceitar o custo conscientemente; trocar a fatia de `buf` por `bytearray`/`str.split`.

---

## Medido sem achado

- Indices da migracao 0010: `data_set_files` por versao (PK `(version_id, path)`) 0,06 ms; `blob_in_use` por `(project_id, sha256)` 0,05 ms; `referenced_by_runs` 0,3 ms; busca por `artifact_id` 0,04 ms; lista de chaves virtuais por projeto 0,1 ms; busca de chave virtual e feita por `prefix` (restricao unica), nao por hash; `benchmark_runs`/`sandbox_runs` por projeto e data (indices `*_project_created`) 13-16 ms na rota (limit 100-200).
- Listagens e rotas: `GET /data-sets`, `/versions` 17 ms; `/runs` 12 ms; `GET /gateway/keys` (100 chaves) 12 ms; `/gateway/providers` 36 ms; lineage de run (profundidade padrao) 28 ms, 19 SQL (limitado e indexado; `find_lca` nao mudou no ciclo 3).
- `check_capacity` (2 contagens por `next_trial`): 0,5 ms e 0,3 ms com 5k runs no projeto.
- Traces em lote do caminho de vetores (`get_traces_batch`) nao tem N+1.
- Inspect (`sandboxes/inspect_engine.py`): filas limitadas (`MAX_PENDING_FRAMES = 32`), leitor de stdout por linhas com limite de 2 MiB, polling de 0,25 s / 1 s sem espera ocupada, transcricao limitada a 8 MiB; um unico thread de relay de proposito (modelo local unico).
- Benchmarks reais: limites duros por execucao (`MAX_SAMPLES = 50`, `MAX_OUTPUT_TOKENS = 256`, `MAX_RUN_SECONDS = 3600`); fixtures pequenas; backend HTTP com no maximo 4 threads.

## Nao verificado (hipoteses, sem medicao)

- N-1: `benchmarks/lm_eval_engine.py:86-95` altera `os.environ` do processo inteiro (`_offline_environment`) e restaura depois. So causa efeito colateral se dois jobs de benchmark rodarem em threads do mesmo processo; o worker atual roda um job por vez, entao nao ha prova de impacto.
- N-2: `RunControl.check()` abre uma sessao de banco por chamada ao modelo e `LocalModelSession._post` cria um `local_model_client` por chamada; contra chamadas de ~2 s em CPU o custo e desprezivel, nao medido com modelo rapido.
- N-3: crescimento de memoria do `GatewayCache`: entrada sem limite de tamanho (ate 4 escolhas x 8192 tokens) com teto de 10k entradas; nao medi a memoria com respostas grandes.
- N-4: `safety` real (sondas sequenciais, `asyncio.run` por sonda, `save_progress` reescrevendo `findings` a cada sonda, ate 25 sondas) e Inspect em container nao foram executados contra o Ollama real para nao carregar o modelo; custo por chamada sequencial deriva da latencia do modelo, nao do servidor.

## Limpeza

- Banco `matrix_c9_perf` removido ao final; processos auxiliares (uvicorn, modelo falso) encerrados por PID. `matrix_test_d` nao foi usado; nenhum container foi parado.
