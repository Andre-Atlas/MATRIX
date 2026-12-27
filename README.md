# MATRIX

Plataforma local para desenvolver **com** modelos (apps, prompts e agentes que usam LLMs) e **de** modelos (treino, fine-tune e avaliação): traces OTLP/OpenInference, prompts versionados, experimentos com juiz local, fila de anotação, registry, benchmarks, drift, red-team e gateway, num só lugar. De uso pessoal: roda inteira num MacBook, com o Ollama, sem serviço pago.

Escopo e critério de pronto: [docs/atlas/2026-12-19-escopo/escopo-e-ciclos-restantes.md](docs/atlas/2026-12-19-escopo/escopo-e-ciclos-restantes.md). Spec do MVP: [docs/atlas/2026-11-09-plataforma-mvp/spec.md](docs/atlas/2026-11-09-plataforma-mvp/spec.md)

## Estrutura

- `server/` — pacote `matrix_server` (FastAPI, SQLAlchemy, uv). Processos `matrix-api` e `matrix-worker`.
- `sdk/python/` — pacote `matrix_sdk`.
- `apps/web/` — interface Next.js (App Router, Tailwind).
- `deploy/compose.yaml` — ClickHouse, PostgreSQL, API, worker e web (artefatos no volume local; S3 com RustFS só no perfil `dev`; veja `deploy/.env.example`).

## Módulos

| Módulo | API | Web | Guia |
|---|---|---|---|
| Traces, sessões, prompts, experimentos e anotação | `/v1/traces`, `/api/v1/*` | `/traces`, `/prompts`, `/experiments`, `/annotations` | [spec do MVP](docs/atlas/2026-11-09-plataforma-mvp/spec.md) |
| MLOps: treino, sweeps, artefatos, linhagem, registry e versão servida no Ollama | `/api/v1/mlops/*` | `/training`, `/models` | [serving](docs/serving.md), [ADR-014](docs/adr/014-mlops-tracking-e-model-registry.md) |
| Versionamento de datasets (branches, commits, diff, merge) | `/api/v1/datasets/{id}/branches…` | `/datasets` | [ADR-015](docs/adr/015-benchmarks-sandboxes-e-data-versioning.md) |
| Benchmarks (motor real por padrão; `local_sim` só se pedido) | `/api/v1/benchmarks/*` | `/benchmarks` | [ADR-017](docs/adr/017-benchmarks-reais-locais.md) |
| Sandboxes de agente (Docker obrigatório, falha fechada) | `/api/v1/sandboxes/*` | `/sandboxes` | [trace do sandbox](docs/sandbox-trace.md) |
| Mapa de vetores (embedding local; sem dados ou sem Ollama a API diz o que falta, a demo é `?demo=true`) | `/api/v1/vectors/*` | `/vectors` | [local](docs/local.md) |
| Drift de tabelas, textos e embeddings, com monitores | `/api/v1/drift/*` | `/drift` | [drift](docs/drift.md) |
| Red-team de modelos e agentes | `/api/v1/safety/*` | `/safety` | [ciclo 11](docs/atlas/2026-12-24-ciclo11/r2-redteam-agentes.md) |
| AI Gateway: chaves virtuais, trace das chamadas, rotas A/B e cache semântico (desligado por padrão) | `/api/v1/gateway/*` | `/gateway` | [trace](docs/gateway-trace.md), [rotas](docs/gateway-routes.md), [cache](docs/semantic-cache.md) |
| MCP: Claude, Antigravity e ChatGPT consultam e operam o MATRIX deste Mac | `apps/mcp` (stdio) | — | [mcp](docs/mcp.md), [ADR-023](docs/adr/023-servidor-mcp-local.md) |

## Execução

O caminho de uso é o do [guia local](docs/local.md): compose mais o Ollama nativo no Mac. `make verify-local` roda a
suíte inteira contra PostgreSQL, ClickHouse, RustFS, Docker e Ollama de verdade, e o job `deploy` do CI sobe o compose,
faz backup, apaga tudo e restaura a cada push.

A web tem login próprio (usuários e sessões, cookie HttpOnly; [`docs/entrar.md`](docs/entrar.md) mostra como não digitar a senha toda vez) e **não** guarda chave de API. O compose
publica todas as portas só em `127.0.0.1`; para expor, ponha um proxy reverso com TLS na frente
(e defina `MATRIX_WEB_ORIGIN` com a origem pública `https://...`). A API (8000) fala HTTP puro: exponha-a
só atrás de TLS.

### Desenvolvimento

Pré-requisitos: Python 3.12+, uv, Node 22.

```bash
make dev-api   # API em :8000 (store em memória + SQLite)
make dev-web   # web em :3000
```

### Stack completa via docker compose

1. Copie `deploy/.env.example` para `deploy/.env` (o compose lê esse arquivo sozinho; ele não deve ir
   para o git) e troque todo `change-me`. As senhas entram em URLs: use só caracteres seguros para URL,
   por exemplo `openssl rand -hex 24`. Obrigatórias: `POSTGRES_PASSWORD`, `CLICKHOUSE_PASSWORD` e
   `MATRIX_WEB_ORIGIN` (origem pública da web, ex. `https://matrix.exemplo.com`; o `Origin` de login,
   logout e escritas tem de ser exatamente esta). **Uso local** em HTTP puro: `MATRIX_WEB_ORIGIN=http://localhost:3000`
   e `MATRIX_INSECURE_COOKIES=1` (já repassada ao serviço `web`). `MATRIX_ADMIN_TOKEN`
   (rotas `/api/v1/admin/*`) é opcional: o CLI `matrix-admin` funciona sem ele.

2. Suba a stack (o serviço `migrate` aplica `alembic upgrade head` e acerta a role `matrix_app` antes de a API iniciar):

   ```bash
   make up   # docker compose -f deploy/compose.yaml up --build
   ```

   No dia a dia, `make start` liga tudo em segundo plano sem refazer as imagens, e `make stop` desliga tudo sem apagar
   dados e devolve a memória do Docker ([docs/local.md](docs/local.md), 2.3.1). Para a stack pesar menos ligada,
   há um perfil leve opcional, `MATRIX_LIGHT=1` (2.3.2).

3. Crie o primeiro usuário e o projeto (o CLI lê a senha do terminal; ela não vai na linha de comando):

   ```bash
   docker compose -f deploy/compose.yaml exec api matrix-admin create-user voce@exemplo.com --name "Voce"
   # user_id: ...
   docker compose -f deploy/compose.yaml exec api matrix-admin create-project demo --owner-email voce@exemplo.com
   # project_id: ...
   # api_key: mx_...   (guarde: não é mostrada de novo)
   ```

4. Abra a web exatamente no endereço de `MATRIX_WEB_ORIGIN` (local: `http://localhost:3000`) e entre com
   esse e-mail e senha. Por outro endereço, como `http://127.0.0.1:3000`, o login responde 403: o navegador
   trata os dois como origens diferentes. Outros membros entram por Settings > Members (o usuário precisa existir:
   `matrix-admin create-user`).

5. A chave `mx_...` é só para o SDK e a ingestão: `MATRIX_API_KEY=mx_... MATRIX_ENDPOINT=http://127.0.0.1:8000`.
   Chaves de API nunca têm papel de admin; regras, avaliações online e configurações do projeto exigem
   uma sessão de usuário admin/owner.

Artefatos de runs ficam no volume `artifacts-data` (`MATRIX_ARTIFACT_BACKEND=local`). O S3 é opcional: o perfil
`dev` do compose sobe um RustFS, usado pelos testes do store S3 ([docs/local.md](docs/local.md), 2.4).

### Modelos locais

Os motores reais (benchmarks, sandboxes, vetores, safety) usam um servidor de modelo **local**, sem
custo e sem GPU NVIDIA: o Ollama ([ADR-016](docs/adr/016-tudo-local-ollama.md)). No macOS o padrão é o Ollama
nativo, que usa o Metal (`MATRIX_OLLAMA=native`, com `deploy/compose.ollama-native.yaml`); no Linux, o serviço
`ollama` do perfil `llm` do compose.
Guia completo passo a passo (macOS e Linux, `make verify-local`, RustFS e solução de problemas):
[docs/local.md](docs/local.md).

Nos contêineres do compose, gateway, safety, dados e vetores usam o modelo local (o mapa de vetores com PCA e
k-means). Benchmarks reais, sandboxes e o mapa com UMAP e HDBSCAN exigem API e worker no host (`uv sync --extra engines --extra vectors-engines`, com Docker
local): a imagem não traz esses pacotes nem acesso ao socket do Docker.

```bash
cp deploy/.env.example deploy/.env   # se ainda não existir (o compose exige as senhas)
make llm-up     # Mac: Ollama nativo em 127.0.0.1:11434 (Metal); Linux: só o serviço ollama (volume ollama-data)
make llm-pull   # baixa qwen2.5:0.5b (chat), all-minilm (embeddings), moondream (visão) e qwen2.5:7b (juiz), ~6,9 GB
make verify-local   # sobe infra + Ollama + RustFS e roda a suíte completa sem skips
```

A API e o worker chegam ao Ollama só pelos endpoints que o operador lista em
`MATRIX_LOCAL_MODEL_ENDPOINTS` (no compose, `http://ollama:11434` no Linux e `http://host.docker.internal:11434`
no Mac). Esses hosts podem ser privados ou
loopback, mas só para chamadas de modelo e embedding; webhooks e outras URLs de usuário continuam
bloqueados para eles. Fora do compose (ex. `make dev-api` com o Ollama em `127.0.0.1`), use
`MATRIX_LOCAL_MODEL_ENDPOINTS=http://127.0.0.1:11434`. Para usar llama.cpp ou vLLM, liste a URL do
servidor e aponte `MATRIX_LOCAL_LLM_URL` para ela. Sem servidor configurado, os motores respondem
"indisponível" em vez de resultado falso.

### Variáveis de ambiente

Servidor (`matrix-api`, `matrix-worker`, `matrix-admin`); a marca *ciclo N* diz em qual ciclo a variável entrou.

No compose (`deploy/`), o ambiente de `api` e `worker` é uma lista fechada: só chega ao contêiner o que
está em `deploy/compose.yaml`. **Não repassadas pelo compose** (valem os padrões do código): `MATRIX_HOST`,
`MATRIX_PORT`, `MATRIX_CLICKHOUSE_DATABASE`, `MATRIX_S3_*`, `MATRIX_MAX_BODY_BYTES`,
`MATRIX_MAX_JSON_BODY_BYTES`, `MATRIX_MAX_ATTRIBUTE_CHARS`, `MATRIX_MAX_NORMALIZED_FACTOR`,
`MATRIX_MAX_POINTS_PER_RUN`, `MATRIX_MAX_POINTS_PER_KEY`, `MATRIX_SESSION_IDLE_TTL_SECONDS`,
`MATRIX_SESSION_ABSOLUTE_TTL_SECONDS`, `MATRIX_SESSION_REMEMBER_*_TTL_SECONDS`, `MATRIX_VERIFY_HASH_MAX_BYTES`, `MATRIX_ARTIFACT_URL_TTL_SECONDS`,
`MATRIX_EGRESS_MAX_REQUEST_BYTES`, `MATRIX_EGRESS_CONNECT_TIMEOUT`; para mudar uma delas no compose,
acrescente-a ao `server-env`. A lista com os motivos fica em `NOT_PASSED` de `scripts/check_compose.py`,
que falha quando o código passa a ler uma variável `MATRIX_*` que não está em nenhum dos dois lugares.

| Variável | Padrão | Efeito |
|---|---|---|
| `MATRIX_DATABASE_URL` | `sqlite:///./matrix.db` (na imagem do servidor: `sqlite:////app/data/matrix.db`) | Banco relacional (PostgreSQL em produção: `postgresql+psycopg://...`). No PostgreSQL, a role da aplicação, sem superusuário |
| `MATRIX_MIGRATION_DATABASE_URL` | — | Dona do schema, usada só pelo Alembic e por `matrix-db-roles` (Ciclo 6, B1). Vazia: o Alembic usa `MATRIX_DATABASE_URL`. Veja `docs/local.md`, "PostgreSQL sem superusuário" |
| `MATRIX_SPAN_STORE` | `memory` | `memory` (dev/teste) ou `clickhouse` |
| `MATRIX_CLICKHOUSE_URL` | `http://localhost:8123` | ClickHouse dos spans; credenciais na URL (`http://usuario:senha@host:8123`) |
| `MATRIX_CLICKHOUSE_DATABASE` | `matrix` | Banco do ClickHouse |
| `MATRIX_ADMIN_TOKEN` | — | Token das rotas `/api/v1/admin/*`; vazio = 403 nelas |
| `MATRIX_HOST`, `MATRIX_PORT` | `0.0.0.0`, `8000` | Endereço do `matrix-api` |
| `MATRIX_MAX_BODY_BYTES` | `10000000` | Corpo máximo de qualquer requisição (413 acima) |
| `MATRIX_MAX_JSON_BODY_BYTES` | `2000000` | Corpo máximo em `/api/v1/*` |
| `MATRIX_MAX_ATTRIBUTE_CHARS` | `100000` | Tamanho máximo de um atributo de span |
| `MATRIX_MAX_NORMALIZED_FACTOR` | `4` | Atributos decodificados de uma requisição ≤ fator × `MAX_BODY_BYTES` |
| `MATRIX_MAX_POINTS_PER_RUN`, `MATRIX_MAX_POINTS_PER_KEY` | `50000000`, `10000000` | Pontos de métrica aceitos por run e por chave (*ciclo 2*) |
| `MATRIX_SESSION_IDLE_TTL_SECONDS`, `MATRIX_SESSION_ABSOLUTE_TTL_SECONDS` | 7 dias, 30 dias | Validade das sessões web: sem uso e no total (*ciclo 2*) |
| `MATRIX_SESSION_REMEMBER_IDLE_TTL_SECONDS`, `MATRIX_SESSION_REMEMBER_ABSOLUTE_TTL_SECONDS` | 90 dias, 365 dias | O mesmo para a sessão com "Keep me signed in" ligado ([`docs/entrar.md`](docs/entrar.md)) |
| `MATRIX_ALLOW_PROJECT_CREATION` | `true` | Qualquer usuário logado pode criar projeto (*ciclo 2*) |
| `MATRIX_MAX_PROJECTS_PER_USER` | `5` | Projetos que um usuário pode ter como dono, entre os criados por usuários em `POST /api/v1/projects`; acima disso, 403 `project_limit_reached`. Projetos criados pelo admin (API de admin e CLI) não contam; quem passa a ser dono de um projeto passa a contá-lo, e quem criou o projeto continua a contá-lo enquanto for membro, em qualquer papel. Fecha o contorno das cotas por projeto criando projetos novos (*ciclo 6*, K2) |
| `MATRIX_TRUSTED_PROXY_HEADER` | — | Cabeçalho com o IP real, sobrescrito por um proxy confiável (entrada mais à direita). Só vale para conexões vindas de `MATRIX_TRUSTED_PROXIES`. Server e web devem usar o mesmo valor (no compose, a mesma variável vai aos dois) |
| `MATRIX_TRUSTED_PROXIES` | — (nunca confia no cabeçalho) | CIDRs/endereços, separados por vírgula, dos proxies cujo `MATRIX_TRUSTED_PROXY_HEADER` é aceito; de qualquer outro peer o cabeçalho é ignorado. No compose, liste a rede interna de onde a web chama a API, por exemplo `172.16.0.0/12,10.0.0.0/8,192.168.0.0/16` (exemplo: restrinja à sua rede). A trava de login por IP só vale com IP real do cliente (cabeçalho aceito ou conexão direta de endereço público); quando a API só vê o IP do proxy (loopback, privado ou da lista), ficam as travas por e-mail+IP e por e-mail |
| `MATRIX_MAX_RUNS_PER_PROJECT`, `MATRIX_MAX_ACTIVE_RUNS_PER_PROJECT` | `100000`, `1000` | Runs por projeto (409 acima) e runs `running` por projeto (429 acima) |
| `MATRIX_PASSWORD_HASH_CONCURRENCY` | `4` | Operações argon2 simultâneas por processo (*ciclo 2*) |
| `MATRIX_ARTIFACT_BACKEND` | `local` | `local` ou `s3` |
| `MATRIX_ARTIFACT_LOCAL_DIR` | `./artifacts` | Diretório do store local (no compose, `/app/artifacts`, volume `artifacts-data`) |
| `MATRIX_S3_ENDPOINT`, `MATRIX_S3_PUBLIC_ENDPOINT`, `MATRIX_S3_BUCKET`, `MATRIX_S3_REGION`, `MATRIX_S3_ACCESS_KEY`, `MATRIX_S3_SECRET_KEY`, `MATRIX_S3_AUTO_CREATE_BUCKET`, `MATRIX_S3_TRUST_CHECKSUM` | —, —, `matrix-artifacts`, `us-east-1`, —, —, `false`, `false` | Store S3, opcional; testado com o RustFS do perfil `dev`, e não repassado à API pelo compose |
| `MATRIX_MAX_ARTIFACT_BYTES`, `MATRIX_PROJECT_QUOTA_BYTES` | 5 GiB, 50 GiB | Tamanho máximo de artefato e cota por projeto (*ciclo 2*) |
| `MATRIX_VERIFY_HASH_MAX_BYTES` | 256 MiB | Acima disso o SHA-256 do upload não é recalculado (*ciclo 2*) |
| `MATRIX_ARTIFACT_URL_TTL_SECONDS` | `3600` | Validade das URLs assinadas (*ciclo 2*) |
| `MATRIX_EGRESS_MODE` | `allowlist` | Chamadas de saída: só hosts cadastrados (`allowlist`) ou qualquer host público (`public`) (*ciclo 2*) |
| `MATRIX_EGRESS_ALLOW_PRIVATE` | `false` | Só dev/teste: permite redes privadas e loopback (*ciclo 2*) |
| `MATRIX_RULE_WEBHOOK_ENDPOINTS` | `http://127.0.0.1:9099,http://localhost:9099` (compose: `http://host.docker.internal:9099`) | Receptores locais dos webhooks das regras; nunca um host público ([docs/rule-webhooks.md](docs/rule-webhooks.md)) (*ciclo 10*) |
| `MATRIX_RULE_SECRET_*` | — | Segredos que assinam esses webhooks, só no worker; a regra guarda o nome da variável (*ciclo 10*) |
| `MATRIX_EGRESS_ALLOWED_PORTS`, `MATRIX_EGRESS_MAX_REQUEST_BYTES`, `MATRIX_EGRESS_CONNECT_TIMEOUT` | `80,443`, `1000000`, `5.0` | Limites das chamadas de saída (*ciclo 2*) |
| `MATRIX_LOCAL_MODEL_ENDPOINTS` | vazio (nada liberado) | URLs base, separadas por vírgula, dos servidores de modelo locais confiáveis (`http://ollama:11434,http://127.0.0.1:11434`). Só elas podem ser IP privado/loopback, só para fins `model`/`embedding`; esquema, host e porta precisam bater; redirect para fora da lista é bloqueado ([ADR-016](docs/adr/016-tudo-local-ollama.md)) |
| `MATRIX_LOCAL_LLM_URL` | `http://127.0.0.1:11434` | Servidor que os motores usam; ignorado se não estiver em `MATRIX_LOCAL_MODEL_ENDPOINTS` |
| `MATRIX_LOCAL_CHAT_MODEL`, `MATRIX_LOCAL_EMBED_MODEL`, `MATRIX_LOCAL_VISION_MODEL` | `qwen2.5:0.5b`, `all-minilm`, `moondream` | Modelos locais padrão de chat, embedding e visão |
| `MATRIX_JUDGE_PROVIDER` | vazio (`ollama` se `MATRIX_LOCAL_LLM_URL` estiver em `MATRIX_LOCAL_MODEL_ENDPOINTS`; senão `fake`) | Juiz de experimentos e avaliações online ([ADR-018](docs/adr/018-juiz-local-ollama.md)). `ollama`: juiz local. `fake`: juiz heurístico offline, **só para teste/demo** (o worker avisa no log e os scores saem marcados `heuristic`). `openai` ou `anthropic`: juiz por LLM |
| `MATRIX_JUDGE_MODEL` | `qwen2.5:7b` com o juiz local ([ADR-020](docs/adr/020-juiz-padrao-qwen2.5-7b.md)) | Modelo do juiz; obrigatório com `openai` ou `anthropic` |
| `MATRIX_EMBEDDING_MODEL` | `text-embedding-3-small` | Embedder quando o juiz é `openai` |
| `MATRIX_OPENAI_BASE_URL` | API da OpenAI | Endpoint compatível com OpenAI (variantes, juiz e embedder) |
| `MATRIX_JUDGE_BASE_URL` | `MATRIX_OPENAI_BASE_URL` | Endpoint só do juiz/embedder |
| `MATRIX_EXPERIMENT_CONCURRENCY` | `4` | Chamadas simultâneas por experimento (1 a 32) |
| `MATRIX_MAX_EXPERIMENT_CELLS` | `5000` | Máximo de itens × variantes por experimento |
| `MATRIX_JUDGE_CELL_TIMEOUT_S`, `MATRIX_JUDGE_JOB_TIMEOUT_S` | `300`, `7200` | Tempo do juiz por célula (ou avaliação online) e por execução de experimento |
| `MATRIX_SYNTHETIC_MODEL`, `MATRIX_SYNTHETIC_JOB_TIMEOUT_S` | vazio (`qwen2.5:7b`), `14400` | Modelo local que gera o dataset sintético (precisa ser um modelo local aprovado) e tempo máximo de um job, depois do qual ele guarda os pares que já tem |
| `MATRIX_PRICES_FILE` | tabela embutida | JSON com preços por 1M tokens para o cálculo de custo |
| `MATRIX_BENCHMARK_ALLOWED_ENV_VARS` | vazio | Nomes de variáveis de ambiente que um benchmark pode repassar ao alvo (separados por vírgula) |
| `MATRIX_API_DOCS` | `false` (`make dev-api` liga) | Serve `/docs`, `/redoc` e `/openapi.json`. Desligado, as três respondem 404 (o esquema lista todas as rotas e não exige sessão). No compose, `MATRIX_API_DOCS=true` em `deploy/.env` liga; só atrás do seu controle de acesso |
| `MATRIX_SANDBOX_IMAGES` | `python:3.12-slim,matrix-sandbox-inspect:0.3.293` | Imagens de sandbox aceitas, por igualdade exata (a primeira é a do backend `docker`). A segunda é a do Inspect, construída por `make sandbox-image`; sem ela o backend `inspect` responde 422 |
| `MATRIX_SANDBOX_CPUS`, `MATRIX_SANDBOX_MEMORY`, `MATRIX_SANDBOX_PIDS_LIMIT` | `1.0`, `512m`, `128` | Limites padrão do contêiner de sandbox |
| `MATRIX_SANDBOX_INSPECT_IMAGE` | `matrix-sandbox-inspect:0.3.293` | Só se você construiu a imagem do Inspect com outra tag (e a listou em `MATRIX_SANDBOX_IMAGES`) |
| `MATRIX_GATEWAY_LOCAL_MODELS` | vazio | Modelos locais extras do gateway (separados por vírgula; `*-cloud` é sempre recusado) |
| `MATRIX_GATEWAY_LOCAL_TIMEOUT_SECONDS`, `MATRIX_GATEWAY_LOCAL_STREAM_IDLE_SECONDS` | `300`, `120` | Prazo total de uma chamada ao modelo local e espera máxima entre dois trechos de um stream |
| `MATRIX_GATEWAY_SERVED_REF_CACHE_SECONDS` | `2` | Quanto tempo o gateway guarda a resolução de `matrix/<modelo>@<alias>` (limpa em toda promoção; `0` desliga). Ver `docs/serving.md` |
| `MATRIX_PLAYGROUND_MAX_PARALLEL`, `MATRIX_PLAYGROUND_TIMEOUT_SECONDS` | `1`, `120` | Modelos chamados ao mesmo tempo no playground lado a lado (o Ollama no Mac atende um por vez) e o limite de tempo de cada modelo (o pedido pode pedir menos, nunca mais; máximo 600). Ver `docs/atlas/2026-12-19-ciclo10/p1-playground.md` |
| `MATRIX_LOCAL_BENCHMARK_MODELS` | vazio | Modelos extras que um benchmark local pode usar (precisam estar baixados no servidor de modelo) |
| `MATRIX_BENCHMARK_DATA_DIR` | vazio | Desligado. Diretório com dados no formato das fixtures (`<fixture>/test.jsonl`) para os benchmarks reais; o servidor nunca baixa datasets (ADR-017, adendo B1) |
| `MATRIX_DATA_SET_MAX_FILES`, `MATRIX_DATA_SET_MAX_PROJECT_FILES` | `100000`, `500000` | Arquivos por versão de data-set e linhas de manifesto por projeto somando todas as versões (413 acima; apagar data-sets libera) |
| `MATRIX_VECTOR_CACHE_SECONDS` | `30` | `/vectors/projection` e `/vectors/drift` reaproveitam o resultado por projeto e parâmetros por esse tempo (`0` desliga); traces novos aparecem em até esse tempo |
| `OPENAI_API_KEY`, `ANTHROPIC_API_KEY` | — | Chaves dos providers (só por ambiente, nunca gravadas) |

Web (`apps/web`):

| Variável | Padrão | Efeito |
|---|---|---|
| `MATRIX_API_URL` | `http://localhost:8000` | URL da API vista pelo servidor Next |
| `MATRIX_MOCK` | — | `1` = dados de exemplo, sem API (desenvolvimento e screenshots) |
| `MATRIX_WEB_ORIGIN` | — (**obrigatória em produção**; no compose, sem ela a stack não sobe) | Origem pública da web (`https://matrix.exemplo.com`, com porta se não for a padrão; local: `http://localhost:3000`). Definida, o `Origin` das mutações (login, logout, troca de projeto, escritas pelo proxy) precisa ser exatamente ela. Vazia: compara esquema + `Host` (esquema do `X-Forwarded-Proto` só com `MATRIX_WEB_TRUST_FORWARDED_FOR=1`; em produção com cookies Secure o esquema esperado é sempre `https`). Recomendada atrás de proxy reverso |
| `MATRIX_TRUSTED_PROXY_HEADER` | — | Nome do cabeçalho que a web sobrescreve com o IP do cliente ao chamar a API (ex. `X-Real-IP`); só com `MATRIX_WEB_TRUST_FORWARDED_FOR=1`. Igual ao do servidor |
| `MATRIX_MOCK_LATENCY_MS` | — | Com `MATRIX_MOCK=1`, atraso artificial por chamada (testes de latência) |
| `MATRIX_WEB_TRUST_FORWARDED_FOR` | — | `1` = há um proxy reverso confiável na frente do Next: usa o último `X-Forwarded-For` como IP do cliente e o `X-Forwarded-Proto` como esquema |
| `MATRIX_INSECURE_COOKIES` | — | `1` = cookies sem `Secure` em produção (só HTTP local). Com Secure os cookies se chamam `__Host-matrix_session` e `__Host-matrix_project`; sem, `matrix_session` e `matrix_project` |

Compose: `POSTGRES_PASSWORD`, `CLICKHOUSE_PASSWORD` e `MATRIX_WEB_ORIGIN` (obrigatórias);
`POSTGRES_APP_PASSWORD` liga a role `matrix_app`, sem superusuário, para API e worker (sem ela, eles usam o
superusuário `matrix`, com aviso). `MATRIX_DATABASE_URL`, `MATRIX_MIGRATION_DATABASE_URL` (só no serviço `migrate`)
e `MATRIX_CLICKHOUSE_URL` são montadas a partir das senhas. Exemplo completo em
[`deploy/.env.example`](deploy/.env.example). `make demo` usa o PostgreSQL e o ClickHouse do compose, no banco
`matrix_demo` (criado sozinho, com a `POSTGRES_PASSWORD` de `deploy/.env`), e não depende de nenhuma chave de API da web.

## Demo ponta a ponta

`examples/rag_demo.py` simula um agente de suporte com RAG (3 sessões, 8 turnos, com erro de ferramenta, resposta contraditória e feedback negativo) usando só o SDK:

```bash
MATRIX_API_KEY=... MATRIX_ENDPOINT=http://localhost:8000 uv run --project sdk/python python examples/rag_demo.py
```

`make demo` roda `scripts/verify_mvp.py`: sobe API e worker (ClickHouse e PostgreSQL locais, com `alembic upgrade head` já aplicado), cria usuário owner e projeto (token admin), cria regras e avaliação online com a sessão desse usuário (chave de API nunca é admin), executa o demo e confere cada critério do MVP pela API, imprimindo PASS/FAIL. Sai com código 0 só se todos passarem.

## Testes

```bash
make test   # server, sdk e web
make lint   # ruff nos dois pacotes Python e tsc na web
```
