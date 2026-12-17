# Auditoria de SEGURANCA - ciclo 3 (tudo local), tarefa C9a

- Base auditada: branch `ccr-9443eae6-fk5867`, HEAD `7d70e8c`, diff `a31bfa6..HEAD -- server`.
- Escopo: egress local, gateway, benchmarks reais, sandboxes Inspect, safety real, data-sets, correcoes de sweeps/lineage/webhooks, vetores (embeddings Ollama), migracao 0010.
- Fora de escopo (ja revisado, nao repetido): `reviews/C3-egress-local.md`, `C4-gateway.md`, `C6-sandboxes.md`.
- Metodo: leitura do codigo, inventario de rotas (171, via `effective_route_contexts()`), PoCs em pytest contra PostgreSQL `matrix_test_a` apenas, com Ollama real em `127.0.0.1:11434`. Nenhum arquivo de producao ou teste existente foi alterado; nada foi commitado. Os PoCs ficaram fora do repositorio (scratchpad da sessao).
- Comando base dos PoCs: `cd server && MATRIX_TEST_DATABASE_URL=postgresql+psycopg://matrix:matrix@localhost:5432/matrix_test_a uv run pytest <arquivo> -q -s -p no:cacheprovider`.

## Resumo por severidade

| Severidade | Qtde | IDs |
|---|---|---|
| CRITICAL | 0 | - |
| HIGH | 0 | - |
| MEDIUM | 4 | S-1, S-2, S-3, S-4 |
| LOW | 4 | S-5, S-6, S-7, S-8 |
| Informativo / nao verificado | 5 | I-1 a I-5 |

Nenhuma falha de autenticacao, RBAC ou isolamento entre projetos foi encontrada nas rotas novas. Os problemas reais sao de abuso de recursos (DoS, crescimento de armazenamento) por um MEMBER autenticado, e de inundacao da trilha de auditoria por leituras de VIEWER. O padrao comum: o ciclo 3 criou varios caminhos que consomem recurso compartilhado (fila global de jobs, modelo local unico, disco do PG, tabela de auditoria) sem cota por projeto, e a unica cota existente (safety) tem corrida.

---

## Achados

### S-1 [MEDIUM] Limite de scans abertos de safety e burlavel por corrida (TOCTOU)

- Local: `server/src/matrix_server/api/safety.py:63` (`MAX_OPEN_SCANS_PER_PROJECT = 3`) e `:312-340` (contagem e insert em seguida, sem trava).
- Descricao: `create_safety_scan` faz `SELECT count(*)` dos scans abertos do projeto e, se menor que 3, faz o `INSERT` e enfileira o job. Nao ha lock de linha, advisory lock, nem indice parcial unico. Requisicoes concorrentes leem todas a mesma contagem.
- Cenario:
  1. Um MEMBER legitimo de um projeto dispara N `POST /api/v1/safety/scans` em paralelo (max_probes 25, max_seconds 1800, max_tokens 512).
  2. Todas veem `open_scans < 3` e inserem.
  3. O projeto acumula N scans e N jobs `safety.scan`, todos disputando o mesmo Ollama e o mesmo worker. O cap que o comentario do codigo diz proteger ("eles dividem um modelo local") nao protege.
- Evidencia: PoC `test_poc_safety_race.py` (12 threads com barreira, MEMBER). Saida: 12 respostas 201, 12 scans `queued`, 12 jobs `safety.scan` (cap esperado: 3).
- Correcao sugerida: serializar a verificacao com `pg_advisory_xact_lock(hashtext(project_id))` ou `SELECT ... FOR UPDATE` na linha do projeto antes da contagem; ou insert condicional unico (`INSERT ... SELECT ... WHERE (SELECT count(*) ...) < 3`) em uma so instrucao. Adicionar teste de concorrencia.

### S-2 [MEDIUM] Sem cota de jobs por projeto e fila global FIFO: um projeto monopoliza o worker (inanicao entre projetos)

- Local: `server/src/matrix_server/storage/jobs.py:130-136` (`_claim_postgres`, `ORDER BY created_at LIMIT 1 ... SKIP LOCKED`, sem filtro ou justica por projeto); criacao sem limite em `api/benchmarks.py:226` (`create_run`) e `api/sandboxes.py:217` (`create_sandbox_run`).
- Descricao: so safety tem cap de itens abertos (e burlavel, S-1). Benchmarks e execucoes de sandbox aceitam qualquer quantidade e cada uma pode pedir ate 3600 s. O worker roda um job por vez e a fila e uma unica FIFO global. C6 listou "recursos/filas por projeto" como LOW em aberto para sandboxes; aqui a interacao e mais ampla: uma unica fila serve benchmark, sandbox, safety e demais, entao o efeito atinge todos os tipos e todos os projetos.
- Cenario:
  1. MEMBER do projeto A cria 60 runs de benchmark `lm_eval` (max_seconds 3600) e 60 runs de sandbox docker (timeout 3600). Todas retornam 201.
  2. Um membro do projeto B cria um unico job logo depois.
  3. O job de B so e reivindicado depois de todos os jobs de A (posicao 120 de 121 no PoC), ou seja, horas ou dias de espera. Nao ha como o admin de B reverter isso.
- Evidencia: PoC `test_poc_queue.py`: 120 criacoes com 201; `jobs.claim` em sequencia devolveu o job da vitima na posicao 120 de 121.
- Correcao sugerida: (a) cota de runs abertos por projeto e por tipo (como `MAX_OPEN_SCANS_PER_PROJECT`, mas atomica); (b) claim justo: round-robin por `project_id` (por exemplo `DISTINCT ON (project_id)` pelo menor `created_at`, ordenando por ultimo servido); (c) teto de tempo total agendado por projeto.

### S-3 [MEDIUM] Manifestos de data-sets crescem fora de qualquer cota (enchimento do disco do PG)

- Local: `server/src/matrix_server/api/data_sets.py:328-360` (`create_version`), `data_sets/service.py:28` (`DEFAULT_MAX_FILES_PER_VERSION = 100_000`, limite so por versao); `limits.py:25` (corpo de manifesto ate 10 MB).
- Descricao: o limite e de 100 mil arquivos por versao, mas nao ha limite de versoes por data-set, de data-sets por projeto, nem de linhas totais em `data_set_files`. As linhas apontam para artefatos ja existentes (podem referenciar o mesmo artefato de 1 byte repetidamente com caminhos diferentes), entao `project_quota_bytes` nao e afetada. O teste existente `test_data_sets.py` (~linha 372) registra que isso "nao custa nada" como decisao de projeto; o efeito sobre o disco do PG nao foi considerado.
- Cenario:
  1. MEMBER sobe um artefato de 1 byte.
  2. Cria versoes sucessivas, cada uma com 20 mil caminhos distintos apontando para o mesmo artefato (corpo de ~1,5 MB, dentro do limite de 10 MB).
  3. Repete ate encher o volume do Postgres; o servidor inteiro (todos os projetos) passa a falhar em escrita.
- Evidencia: PoC `test_poc_datasets_growth.py`: 6 versoes x 20.000 caminhos criadas em 3,2 s, 120.000 linhas em `data_set_files` = 44,7 MB, com a cota de bytes do projeto inalterada. Extrapolacao linear (nao executada): ~1 GB em cerca de 2 minutos.
- Correcao sugerida: cota por projeto de linhas em `data_set_files` (ou de versoes), contar o custo de linhas na cota de armazenamento, rate limit na criacao de versoes, e politica de retencao para versoes sem tag.

### S-4 [MEDIUM] GET /vectors/projection e /vectors/drift (VIEWER) sao caros, sem cache nem limite, e inundam a trilha de auditoria

- Local: `server/src/matrix_server/api/vectors.py:193-225` (projection), `:260` (drift), ambos com `require(Role.VIEWER)`; `server/src/matrix_server/egress/client.py:172-185` (`_audit`: uma linha `egress.request` com commit por chamada local); `vectors/projection.py` (`run_vector_projection`).
- Descricao: quando o projeto tem 6 ou mais itens de trace reais, cada GET executa, dentro da requisicao, embeddings via Ollama, UMAP e HDBSCAN. Nao ha cache, nao ha rate limit, e o papel exigido e o mais baixo. Cada chamada de embedding local grava uma linha de auditoria com commit proprio; nao existe retencao ou agregacao dessas linhas (nao ha prune de AuditLog no codigo).
- Cenario:
  1. Qualquer VIEWER (leitura apenas) faz GET em loop de `/api/v1/vectors/projection?limit=1000` e `/drift`.
  2. Cada GET ocupa uma thread do servidor e o Ollama por segundos, e grava 3 linhas (projection) ou 2 (drift) em `audit_log`.
  3. A tabela de auditoria cresce sem limite e as linhas relevantes (acoes de admin) ficam afogadas no ruido. O mesmo vale para a CPU do servidor (UMAP/HDBSCAN).
- Evidencia: PoCs `test_poc_audit_flood.py`, `test_poc_vec_dos.py`, `test_poc_vec_dos2.py` com 60+60 traces ingeridos: projecao `simulated=False`, 11,9 s a frio (32 s na primeira execucao de outro teste), 1,4 a 1,8 s a quente; 10 GETs de drift geraram 20 linhas de auditoria; 16 projecoes paralelas levaram 26,6 s no total, 48 paralelas 99 s.
- Nao verificado: inanicao do threadpool para outras rotas. Medi um GET `/runs` de outro projeto durante a carga e ele continuou em 0,03 s, entao nao demonstrei degradacao cruzada. O custo de CPU e Ollama e real; o impacto sobre o resto da API depende do deploy.
- Correcao sugerida: exigir MEMBER ou mover a projecao para job com resultado cacheado por hash dos dados; cache com TTL por projeto; semaforo por projeto; agregar ou amostrar a auditoria de chamadas locais de alta frequencia (ou registrar `egress.request` local so em nivel de job) e criar retencao para `audit_log`.

### S-5 [LOW] Cache do gateway ignora parametros que mudam a resposta (envenenamento intra-projeto por chamador menos privilegiado)

- Local: `server/src/matrix_server/gateway/cache.py:52-76` (`compute_cache_key` usa so projeto, modelo, mensagens e temperatura), `gateway/router.py:1277-1283` (get) e `:1385` (set); `api/gateway.py:128,147` (`extra="allow"` repassa `max_tokens`, `stop`, `tools`, `response_format`, `seed` ao roteador).
- Descricao: duas chamadas com as mesmas mensagens e temperatura, mas `max_tokens` ou `stop` diferentes, compartilham a mesma entrada. C4 notou a omissao de `max_tokens` como questao de consistencia. A implicacao de seguranca: quem tem uma chave virtual `mxv_` (credencial emitida para apps, de menor confianca que um membro) pode escrever no cache compartilhado do projeto com `max_tokens=1` e fazer os demais chamadores do projeto receberem a resposta truncada por ate o TTL (3600 s por padrao), inclusive resultados de safety/benchmark que passem pelo gateway.
- Cenario: (1) detentor da chave `mxv_` envia a mensagem M com `max_tokens=1` e `temperature=0`; (2) a resposta truncada e cacheada; (3) um membro envia M sem `max_tokens` e recebe `x_matrix.cache=HIT` com o texto truncado.
- Status: evidente no codigo, nao demonstrado em execucao (a reproducao com `qwen2.5:0.5b` real ficou planejada e nao foi feita). Impacto limitado ao proprio projeto.
- Correcao sugerida: incluir `max_tokens`, `stop`, `seed`, `response_format`, `tools` e `top_p` na chave, ou nao cachear quando houver parametros fora do conjunto canonico.

### S-6 [LOW] Postgres publicado na interface local com senha de exemplo fraca e usuario superusuario

- Local: `deploy/compose.yaml:32-33` (`127.0.0.1:${POSTGRES_PORT:-5432}:5432`, novo no ciclo 3), `deploy/.env.example:5` (`POSTGRES_PASSWORD=change-me`), `deploy/compose.yaml:85` (`${POSTGRES_PASSWORD:?...}` exige apenas valor nao vazio).
- Descricao: a porta so escuta em loopback (bom), mas qualquer processo local ou container em rede de host ganha acesso ao PG como superusuario do cluster se o operador copiar `.env.example` sem trocar a senha, e o compose nao recusa `change-me`. ClickHouse ja era publicado do mesmo jeito (pre-existente).
- Correcao sugerida: recusar `change-me` na subida (checagem no entrypoint ou `:?` com padrao rejeitado), usar role nao superusuario para a aplicacao, e deixar a publicacao da porta atras de um profile opt-in.

### S-7 [LOW] Imagens sem pin de digest no compose

- Local: `deploy/compose.yaml:50` (`rustfs/rustfs:latest`, profile dev); Ollama fixado por tag, nao por digest. Complementa o item "tag mutavel" de C6 (que cobre a imagem do sandbox).
- Descricao: `latest` torna a cadeia de suprimento nao reprodutivel; um push malicioso ou acidental no registro muda o servico sem alteracao no repositorio.
- Correcao sugerida: fixar `@sha256:` para rustfs e Ollama.

### S-8 [LOW] Documentacao da API publica sem autenticacao (pre-existente, mantida no ciclo 3)

- Local: `server/src/matrix_server/app.py` (`FastAPI(title="MATRIX")` sem `docs_url=None`/`openapi_url=None`). O inventario de rotas mostra apenas `GET /health` e `POST /api/v1/auth/login` sem guarda, alem do `/docs` e `/openapi.json` do proprio FastAPI.
- Descricao: o esquema OpenAPI expoe todas as rotas novas (gateway, sandboxes, safety, data-sets) a qualquer cliente que alcance o servidor, facilitando reconhecimento. Nao e um vazamento de dados.
- Status: confirmado pela leitura do codigo; nao testei com requisicao HTTP real.
- Correcao sugerida: desabilitar em producao ou proteger com `require_user`.

---

## Itens informativos / nao verificado

- I-1 (nao verificado) Dependencias novas. Extras opcionais `engines` (`lm-eval==0.4.13` e cerca de 70 transitivas) e `vectors-engines` (umap-learn, scikit-learn) estao no `uv.lock` com hashes. `huggingface-hub 2.5.0` depende de `httpx2 2.16.2`, `httpcore2 2.16.2` e `httpx2-jsfetch 1.0`; nao consegui confirmar a legitimidade desses pacotes (posteriores ao que conheco). Vem de dependente legitimo e estao travados com hash. O `server/Dockerfile` usa `uv sync --frozen --no-dev` e nao instala os extras. Sugestao: conferir esses tres pacotes manualmente no PyPI antes de liberar o extra `engines`.
- I-2 `lm_eval_engine._offline_environment()` altera `os.environ` do processo (variaveis `HF_*` offline) e restaura depois. Isso e condicao de corrida entre threads, mas nao encontrei exploracao com ganho de seguranca (apenas efeito em outro uso de HF concorrente).
- I-3 (nao verificado) `ChatCompletionRequest` com `extra="allow"` repassa chaves extras como kwargs ao roteador (`api/gateway.py:298-326`). Chaves que colidam com argumentos nomeados (`project_id`, `virtual_key`) provavelmente causam `TypeError` e resposta 500; nao reproduzi, e nao ha bypass visivel porque `project_id` e passado de forma explicita pelo servidor.
- I-4 `GET /benchmarks/engines` (VIEWER) dispara sondagem ao servidor local de modelos. Custo baixo, mas e outra leitura de VIEWER que gera linha de auditoria local (mesma natureza de S-4).
- I-5 Existe um oraculo de existencia desprezivel: para ids de 32 hex de outros projetos, `dataset_ref_kind` devolve 422 "data-set version not found" versus "dataset commit not found". Os ids sao aleatorios; sem impacto pratico.
- Observacoes de robustez (nao sao falhas de seguranca): `import matrix_server.egress` como primeiro import falha por import circular com `EgressClient`; a migracao 0010 em downgrade seguido de upgrade reetiqueta scans L6 como `simulated` com mensagem legada (documentado no docstring da migracao) e o downgrade descarta chaves virtuais e data-sets (deliberado, sem exposicao de dados).

---

## Tentativas sem falha (o que foi testado e esta correto)

- Inventario de 171 rotas: todas exceto `GET /health` e `POST /api/v1/auth/login` tem `require`/`require_user`/`require_admin`. Rotas novas de gateway (chat/embeddings via `gateway_caller`, CRUD de chaves so ADMIN), safety, benchmarks, sandboxes, data-sets e vectors estao com papel adequado. Chaves `mxv_` so passam em `gateway_caller`; `parse_prefix` as recusa em qualquer outro lugar com 401. Chaves de API `mx_` nunca passam de ADMIN.
- IDOR / isolamento por projeto: `dataset_id`, `dataset_commit_id`, `model_version_id` em benchmarks e sandboxes; `run_id`, `eval_experiment_id`, `safety_scan_id`, `artifact_id` em mlops/lineage; `dataset_version_id` em sweeps (correcao 3454fb6, via `dataset_ref_kind`); `data_set_version` na linhagem; consultas e downloads de data-sets. Todos escopados por `project_id`. O `delete_project` varre tabelas genericamente por `project_id`.
- Data-sets: validacao de NUL, normalizacao de caminhos, `media_type` validado, download com `nosniff`, CSP sandbox e `attachment`.
- Chaves virtuais: so o hash e armazenado, comparacao em tempo constante, segredo exibido uma vez.
- Injecao: sem `shell=True`, `eval`, `pickle` ou SQL por f-string em `src`; a migracao 0010 e os fragmentos l2/l4/l6 nao interpolam SQL.
- SSRF/egress: safety, benchmarks e vectors so usam `local_model_client` (nenhum `httpx` direto). Provedores remotos do gateway usam o pool compartilhado com `follow_redirects=False` e `trust_env=False`; as URLs base sao definidas pelo operador (ADR-011).
- Sandboxes: operacoes de arquivo no host usam `resolve()` mais `is_relative_to`, resistentes a symlink; flags do container endurecidas.
- Safety evaluator, ReDoS: payloads de ~1,9 MB (espacos, `password ` x200 mil, digitos, `sk-...`) levaram 0,05 a 0,24 s. Sem ReDoS.
- Segredos em logs/erros/auditoria: nao encontrei vazamento de chave ou segredo nas rotas auditadas. `Job.error` guarda traceback, mas nao vi exposicao por API.
- Nenhum middleware CORS adicionado; sem cookies novos.

## Resumo por severidade (final)

- CRITICAL: 0
- HIGH: 0
- MEDIUM: 4 (S-1 corrida no cap de safety; S-2 fila global sem cota por projeto; S-3 manifestos de data-sets fora de cota; S-4 projection/drift de VIEWER caros e inundando a auditoria)
- LOW: 4 (S-5 cache ignora parametros; S-6 Postgres publicado com senha de exemplo; S-7 imagens sem digest; S-8 /docs publico)
- Informativo / nao verificado: 5 (I-1 a I-5)
