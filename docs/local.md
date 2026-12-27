# Rodar o MATRIX localmente (macOS e Linux)

Guia para subir a plataforma completa sem gasto de deploy nem API paga: PostgreSQL, ClickHouse, API, worker, interface web, S3 opcional (RustFS) e modelos reais locais via **Ollama** em CPU ([ADR-016](adr/016-tudo-local-ollama.md)).

## 1. Pré-requisitos

### Hardware e portas

- **RAM:** mínimo 8 GB (16 GB recomendado quando rodando a stack completa + Ollama + Docker sandboxes).
- **Disco:** ~6 GB livres (imagens Docker base ~3,5 GB + 3 modelos Ollama ~2,2 GB).
- **Portas em `127.0.0.1`** (só a interface local da máquina; no navegador, abra a web por `http://localhost:3000`, a origem de `MATRIX_WEB_ORIGIN`): `3000` (web), `8000` (API), `5432` (PostgreSQL, configurável via `POSTGRES_PORT`), `8123` (ClickHouse), `9000`/`9001` (RustFS, perfil `dev`), `11434` (Ollama, perfil `llm`), `9090` (Prometheus, perfil `observability`).

### Linux

- Docker Engine + Docker Compose v2 (`docker compose version`)
- `uv` (`curl -LsSf https://astral.sh/uv/install.sh | sh`), Python 3.12+ e `openssl` (usado nos testes de egress/HMAC)
- Node.js 22+ e npm

### macOS (Apple Silicon ou Intel)

- **Docker:** [OrbStack](https://orbstack.dev/) (recomendado: mais leve, sobe em segundos) ou Docker Desktop (alocar pelo menos 6–8 GB de RAM nas configurações).
- **OpenMP (`libomp`):** obrigatório no Mac para o extra `vectors-engines` (`umap-learn` / `numba`) e para os testes do SDK (`lightgbm` / `xgboost`):

  ```bash
  brew install libomp
  ```

- `uv` (`brew install uv`), Python 3.12+ e Node.js 22+ (`brew install node@22`).

---

## 2. Passo a passo do zero

### 2.1 Configurar variáveis de ambiente

Copie o arquivo de exemplo (ele já está no `.gitignore` e nunca vai para o git):

```bash
cp deploy/.env.example deploy/.env
```

Edite `deploy/.env` e substitua todos os valores `change-me`:

- `POSTGRES_PASSWORD` e `CLICKHOUSE_PASSWORD`: senhas com caracteres seguros para URL (ex.: `openssl rand -hex 24`).
- `POSTGRES_APP_PASSWORD`: senha da role `matrix_app`, com que a API e o worker conectam ao PostgreSQL sem superusuário (mesmas regras, e diferente de `POSTGRES_PASSWORD`). Veja "PostgreSQL sem superusuário" abaixo.
- `MATRIX_WEB_ORIGIN=http://localhost:3000` e `MATRIX_INSECURE_COOKIES=1`: necessários para rodar localmente em HTTP puro. Abra sempre `http://localhost:3000`: o login só aceita a origem que está em `MATRIX_WEB_ORIGIN` (uma só) e por `http://127.0.0.1:3000` responde 403. Para usar `127.0.0.1`, ponha esse endereço em `MATRIX_WEB_ORIGIN`.
- `RUSTFS_ACCESS_KEY` e `RUSTFS_SECRET_KEY`: precisam estar preenchidas e diferentes de `change-me` no `deploy/.env` (o `deploy/compose.yaml` valida a presença delas na leitura, mesmo fora do perfil `dev` — ex.: gere com `openssl rand -hex 16`).
- *(Opcional)* `POSTGRES_PORT=5432` (altere se outro Postgres já estiver usando a porta `5432`).

### 2.2 Subir o Ollama e baixar os modelos locais

**Onde o Ollama roda (Ciclo 9, M0).** No macOS o Docker não usa o Metal, então o Ollama em contêiner roda só na CPU.
Por isso o padrão do `make` depende do sistema, pela variável `MATRIX_OLLAMA`:

| Sistema | `MATRIX_OLLAMA` padrão | Servidor de modelo | URL que API e worker usam |
|---|---|---|---|
| macOS (Apple Silicon) | `native` | Ollama nativo (app ou `ollama serve`), com Metal, em `127.0.0.1:11434` | `http://host.docker.internal:11434` |
| Linux | `container` | serviço `ollama` do perfil `llm` (CPU) | `http://ollama:11434` |

Com `native`, o `make` soma `deploy/compose.ollama-native.yaml` ao compose (em `up`, `backup` e `restore`), e esse
arquivo só troca o padrão das duas URLs do servidor de modelo para `http://host.docker.internal:11434`. A exceção
de saída do [ADR-016](adr/016-tudo-local-ollama.md) continua a mesma: só esse host e essa porta, só caminhos de
inferência, e o nome tem de resolver para endereço privado ou loopback (no Docker Desktop, `192.168.65.254`).
O Ollama nativo continua escutando só em `127.0.0.1`: não defina `OLLAMA_HOST=0.0.0.0`, porque a API dele não tem
autenticação, e o Docker Desktop já leva `host.docker.internal` ao `127.0.0.1` do Mac.

No Mac, instale o Ollama uma vez ([app](https://ollama.com/download) ou `brew install ollama`). Para usar o
contêiner mesmo assim, exporte `MATRIX_OLLAMA=container` antes do `make`. Em `deploy/.env`, deixe
`MATRIX_LOCAL_MODEL_ENDPOINTS` e `MATRIX_LOCAL_LLM_URL` vazias, como no `.env.example`: um valor ali vale nos dois
modos. Um `deploy/.env` antigo, copiado quando o exemplo trazia `http://ollama:11434`, faz o `make up` e o
`make llm-up` avisarem no modo nativo.

Os quatro modelos padrão ocupam ~6,9 GB (no Mac, em `~/.ollama`; no contêiner, no volume nomeado `ollama-data`):

| Papel | Variável | Modelo padrão | Uso |
|---|---|---|---|
| Chat / completions | `MATRIX_LOCAL_CHAT_MODEL` | `qwen2.5:0.5b` (~397 MB) | Gateway, Inspect AI, lm-eval, Safety |
| Embeddings (384d) | `MATRIX_LOCAL_EMBED_MODEL` | `all-minilm` (~45 MB) | Vetores (projeção UMAP/HDBSCAN e drift) |
| Visão | `MATRIX_LOCAL_VISION_MODEL` | `moondream` (~1,7 GB) | Benchmarks VLMEvalKit |
| Juiz | `MATRIX_JUDGE_MODEL` | `qwen2.5:7b` (~4,7 GB) | Métricas com LLM como juiz em experimentos, avaliações online e calibração ([ADR-020](adr/020-juiz-padrao-qwen2.5-7b.md)) |

```bash
make llm-up
make llm-pull
```

No modo nativo, `make llm-up` confere se o Ollama responde em `127.0.0.1:11434` e, se não, abre o app (ou roda
`ollama serve` em segundo plano) e espera até 30 s; `make llm-pull` roda `ollama pull` direto no Mac. No modo
contêiner, os dois sobem o serviço `ollama` e baixam os modelos dentro dele.

> **Nota:** `make llm-up` e `make llm-pull` também funcionam antes mesmo de copiar `deploy/.env`, usando placeholders temporários para os demais serviços. Quando `deploy/.env` existe, eles respeitam as variáveis configuradas nele.

### 2.3 Subir a stack completa com Docker Compose

Com a UI web, API, worker, PostgreSQL e ClickHouse, e o Ollama do passo 2.2:

```bash
make up   # no Mac já soma deploy/compose.ollama-native.yaml (Ollama nativo, Metal)
```

Chamando o compose direto, some o arquivo do Ollama nativo no Mac, ou o perfil `llm` no Linux:

```bash
docker compose -f deploy/compose.yaml -f deploy/compose.ollama-native.yaml up -d --build   # macOS
docker compose -f deploy/compose.yaml --profile llm up -d --build                          # Linux
```

### 2.3.1 Ligar e desligar no dia a dia (`make start` / `make stop`)

```bash
make start           # liga em segundo plano, sem refazer imagens, e volta quando a tela responde
make start BUILD=1   # o mesmo, refazendo as imagens: use depois de um git pull
make stop            # desliga tudo, inclusive Prometheus e RustFS, e mantém todos os dados
```

Com a stack ligada e sem uso, a máquina virtual do Docker Desktop prendia 8,25 GB no MacBook de 24 GB (medido em
26/12/2026), embora os serviços somem cerca de 2,7 GB. Ela só devolve a memória quando para, e o Docker Desktop a para
sozinho cerca de 5 minutos depois que o último contêiner desliga (Resource Saver, ligado por padrão). Um contêiner de
outro projeto ainda ligado impede isso, e o `make stop` avisa quantos há.

- **`make up` ou `make start`?** O `make up` refaz as imagens e mostra os logs no terminal, que fica preso. O
  `make start` usa as imagens que já existem (na primeira vez ele as constrói).
- **O que fica parado com `make stop`:** gateway, ingestão de traces, monitores e a fila. Um job em andamento tem até
  120 s para terminar; depois volta para a fila e continua no próximo `make start`.
- **Prometheus e RustFS** são opcionais e não voltam com o `make start`: use `make observability-up` ou o perfil `dev`.
- **No Mac**, se o Docker estiver fechado, o `make start` abre o Docker Desktop (ou o OrbStack, se for o contexto ativo).
- O Ollama do Mac fica de fora: ele já descarrega os modelos depois de 5 minutos sem uso.
- **No Mac dá para fazer tudo isso por um ícone:** `make mac-app-install` instala o app do MATRIX, que liga ao abrir e desliga
  ao fechar ([`docs/app-mac.md`](app-mac.md)).

### 2.3.2 Perfil leve, opcional (`MATRIX_LIGHT=1`)

Para o MATRIX pesar menos enquanto você usa a máquina para outra coisa, ponha `MATRIX_LIGHT=1` em `deploy/.env` e rode
`make start`. Para voltar, deixe `MATRIX_LIGHT=` vazia e rode `make start` de novo. Os dados são os mesmos nos dois
sentidos: só os contêineres são recriados, nenhum volume é tocado.

**Sem essa variável nada muda:** a stack completa continua com a configuração de sempre. Ligado, o `make` soma
`deploy/compose.light.yaml` (em `start`, `stop`, `up`, `backup` e `restore`), que muda só isto:

| O quê | Padrão | Perfil leve |
|---|---|---|
| Memória do ClickHouse | sem limite (ele usa até 90 % da memória do Docker) | 3 GB (`MATRIX_LIGHT_CLICKHOUSE_MEMORY`) |
| Threads de fundo do ClickHouse | 512 de agendamento e 16 de merge, entre outras | 32 de agendamento e 4 de merge |
| Núcleos por consulta do ClickHouse | todos | até 4 |
| Cache de marcas do ClickHouse | até 5 GB | até 512 MB |
| Tabelas de log internas do ClickHouse | gravam o tempo todo | desligadas, menos `query_log` e `crash_log` |
| Checagem de saúde do ClickHouse, PostgreSQL e API | a cada 5 s (worker: 15 s) | a cada 30 s |

O limite é um teto, não o uso: parado, o ClickHouse fica bem abaixo dele. Com 1,5 GB, a carga de gravação do `make perf`
no Mac passou do limite e a API respondeu 503 aos traces; por isso são 3 GB. Não baixe sem repetir essa medida.

O que se perde: uma consulta que varre muitos traces pode demorar mais, por usar menos núcleos, e uma muito grande pode
falhar com `MEMORY_LIMIT_EXCEEDED` (aumente `MATRIX_LIGHT_CLICKHOUSE_MEMORY` ou volte ao padrão). Um serviço que trava
leva até 2,5 min para aparecer como `unhealthy`. Para depurar o próprio ClickHouse, volte ao padrão: sem `trace_log` e
`text_log` há menos o que olhar. API, worker, web e PostgreSQL ficam sem limite de memória, porque um limite ali
derrubaria um job grande no meio. Para medir desempenho (`make perf`) contra os números já publicados, use o padrão.

O perfil precisa do Docker Engine 25 ou mais novo (`start_interval`). Sem o `make`, some
`-f deploy/compose.light.yaml` depois dos outros arquivos.

**O que o compose executa de verdade:** gateway, safety e dados. **Benchmarks reais e sandboxes não rodam nos contêineres, e o mapa de vetores usa PCA e k-means no lugar de UMAP e HDBSCAN:** a imagem não instala `lm-eval`, `umap-learn` nem `scikit-learn`, não traz o CLI do Docker e o socket do Docker não é montado no worker, por decisão de segurança. No compose, um run desses não vira número inventado: um benchmark que precisa do `lm-eval` fica **na fila** (job `benchmark.run.lm_eval`, que só o worker com o extra registra; a API mostra `waiting_reason`), um sandbox volta `sandbox_unavailable` e os vetores respondem "dados insuficientes" ou "modelo local fora do ar". Com textos e o Ollama no ar, o mapa e o drift saem dos embeddings reais, com `engine: "pca-lite"` e `simulated: false`.

**Nada simulado no caminho normal (AND-134).** `POST /benchmarks/runs` sem `runner_backend` usa o motor real (`lm_eval`, ou `vlmeval` para tarefas de visão) e falha com erro claro se ele não existe; a simulação só sai com `runner_backend: local_sim` ou `runner_config.allow_simulation: true`. Os backends `http` e `vllm` não têm quem corrija as respostas (a nota sai do hash), então também pedem `allow_simulation: true`. Na web, **Launch Benchmark** abre no motor real, e a simulação só roda na opção "Demo". `/vectors/projection` e `/vectors/drift` respondem `insufficient_data` (quantos faltam) quando o projeto tem poucos textos, e `unavailable` quando o Ollama não responde; o embedding por hash só aparece com `?demo=true`, rotulado. `scripts/scan_simulated.py` varre as rotas de leitura e acusa qualquer `simulated: true`.

Para os motores reais, rode API e worker no host (com o Docker local ligado):

```bash
docker compose -f deploy/compose.yaml stop api
```

Não precisa parar o worker do compose: a fila de jobs é única, mas um worker só pega os jobs que sabe executar (o run que precisa do `lm-eval` tem tipo próprio, que só o worker do host registra), então o do compose deixa o run real esperando o do host. Pare o `api` do compose para liberar a porta 8000. Com `postgres`, `clickhouse` e `ollama` no ar, rode em um terminal:

```bash
cd server && uv sync --frozen --extra engines --extra vectors-engines
set -a && . ../deploy/.env && set +a
export MATRIX_DATABASE_URL="postgresql+psycopg://matrix:${POSTGRES_PASSWORD}@127.0.0.1:${POSTGRES_PORT:-5432}/matrix"
export MATRIX_CLICKHOUSE_URL="http://default:${CLICKHOUSE_PASSWORD}@127.0.0.1:8123"
export MATRIX_LOCAL_MODEL_ENDPOINTS=http://127.0.0.1:11434 MATRIX_LOCAL_LLM_URL=http://127.0.0.1:11434
export MATRIX_SANDBOX_IMAGES=python:3.12-slim,matrix-sandbox-inspect:0.3.293  # já é o padrão
export MATRIX_API_DOCS=1  # opcional: serve /docs e /openapi.json (desligado por padrão)
uv run --no-sync matrix-api
```

E em outro terminal, com as mesmas variáveis, `uv run --no-sync matrix-worker`. A imagem do Inspect é construída com `make sandbox-image`.

O serviço `migrate` aplica as migrações Alembic (`alembic upgrade head`) e acerta a role da aplicação antes de a API subir. Crie o primeiro usuário e projeto via CLI:

```bash
docker compose -f deploy/compose.yaml exec api matrix-admin create-user voce@exemplo.com --name "Voce"
docker compose -f deploy/compose.yaml exec api matrix-admin create-project demo --owner-email voce@exemplo.com
```

Abra `http://localhost:3000` e entre com o e-mail e a senha criados. Para verificar a saúde da API diretamente:

```bash
curl -sf http://127.0.0.1:8000/health
```

### 2.4 S3 local opcional com RustFS (perfil `dev`)

Em produção o padrão é `MATRIX_ARTIFACT_BACKEND=local` (volume `artifacts-data`). Para validar o backend S3 localmente com RustFS:

```bash
docker compose -f deploy/compose.yaml --profile dev up -d rustfs
```

A API S3 fica em `http://127.0.0.1:9000` (console em `:9001`). Para rodar a suíte de artefatos contra o RustFS real:

```bash
cd server
MATRIX_TEST_S3_ENDPOINT=http://127.0.0.1:9000 \
MATRIX_TEST_S3_ACCESS_KEY=<seu_RUSTFS_ACCESS_KEY> \
MATRIX_TEST_S3_SECRET_KEY=<seu_RUSTFS_SECRET_KEY> \
uv run pytest -q -rxXs tests/test_artifacts.py
```

### 2.5 Verificação local completa (`make verify-local`)

Para instalar os motores reais de projeção/agrupamento (`umap-learn` + `scikit-learn`) e validar toda a infra + suíte completa do servidor sem skips de S3, Docker ou Ollama:

```bash
make verify-local
```

Para rodar apenas um subconjunto de testes dentro do mesmo harness (útil para iteração rápida):

```bash
PYTEST_ARGS="tests/test_vectors_drift.py tests/test_artifacts.py" make verify-local
```

O comando `make verify-local` executa [`scripts/verify_local.py`](../scripts/verify_local.py):

1. Valida `deploy/compose.yaml` (`scripts/check_compose.py`).
2. Garante os extras `engines` e `vectors-engines` no ambiente do servidor.
3. Sobe `postgres`, `clickhouse`, `rustfs` (`--profile dev`) e `ollama` (`--profile llm`), reaproveitando `deploy/.env` se existir ou um ambiente efêmero isolado (`-p matrix-verify`).
4. Aguarda saúde de todos os serviços, garante os 3 modelos no Ollama e a imagem `python:3.12-slim` para os sandboxes Docker.
5. Executa chamadas reais de chat (`qwen2.5:0.5b`) e embedding (`all-minilm`, 384 dimensões) no Ollama.
6. Cria um banco isolado (`matrix_test_c`, ou `MATRIX_VERIFY_DB`) e roda toda a suíte `pytest -q -rxXs` do servidor contra Postgres, ClickHouse, RustFS, Docker e Ollama reais (repassando `PYTEST_ARGS` opcionais).
7. Garante **zero skips inesperados** com `scripts/check_skips.py --strict-local` (aceita apenas o skip estrutural de performance em SQLite+ClickHouse).
8. Roda `ruff check src tests` e imprime o resumo PASS/FAIL.

### 2.6 Demo ponta a ponta (`make demo`)

Com o PostgreSQL e o ClickHouse do compose de pé (`make up`, ou ao menos esses dois serviços), `make demo` cria o banco `matrix_demo` no PostgreSQL (se faltar), aplica as migrações nele e roda `scripts/verify_mvp.py`, que usa o banco ClickHouse `matrix_demo`. A senha é a `POSTGRES_PASSWORD` do ambiente ou de `deploy/.env` (a mesma do compose); sem ela o alvo para com um aviso. `MATRIX_DEMO_DATABASE_URL` aponta outro banco já pronto (nada é criado):

```bash
make demo
```

### 2.7 Sandbox real (worker fora do compose + OrbStack/LinuxKit no Mac)

Por segurança, o serviço `worker` no `deploy/compose.yaml` **não** recebe o socket do Docker (montar `/var/run/docker.sock` equivaleria a acesso root ao host). Dentro do compose puro, o backend `inspect` responde `sandbox_unavailable` de propósito.

Para executar sandboxes reais (`inspect` e `docker`) localmente:

1. Construa a imagem endurecida do Inspect: `make sandbox-image` (atrás de proxy com CA própria: `make sandbox-image SANDBOX_BUILD_CA=/caminho/ca.crt`).
2. Garanta o Ollama de pé (`make llm-up llm-pull`) e `MATRIX_LOCAL_MODEL_ENDPOINTS=http://127.0.0.1:11434`.
3. Suba o worker diretamente no host: `make worker-host` (ou `cd server && MATRIX_SANDBOX_IMAGES=python:3.12-slim,matrix-sandbox-inspect:0.3.293 uv run matrix-worker`).

O `inspect` roda um agente com o modelo local. O `docker` não chama modelo: executa os passos que o pedido traz (`solver_config.steps`, `steps` de cada tarefa ou `solver_config.command`), e um pedido sem passos é recusado com 422.

**Nota sobre OrbStack / LinuxKit no macOS:** mesmo com `--network none`, o kernel do LinuxKit/OrbStack pode expor interfaces virtuais inativas (`operstate` diferente de `up`) em `/sys/class/net` além de `lo`. Os testes de isolamento verificam que nenhuma interface além de `lo` esteja ativa (`operstate != 'down'`).

### 2.8 Backup e restauração (`make backup` / `make restore`)

Os dados da stack vivem em volumes do Docker. `docker compose down -v`, apagar o volume ou trocar de máquina sem backup é perder tudo. `make backup` copia a stack inteira para uma pasta; `make restore` põe de volta. O script é [`scripts/backup.py`](../scripts/backup.py) (só Python da biblioteca padrão e `docker compose`; nada sai da máquina).

**O que entra num backup** (pasta `backups/<data UTC>/`, permissão 0700, ignorada pelo git):

| Parte | Como | Arquivo |
|---|---|---|
| PostgreSQL (banco `matrix`) | `pg_dump -Fc` feito pela role `matrix`, a dona do schema, dentro do contêiner | `postgres.dump` |
| ClickHouse (banco `matrix`: `spans`, `run_metrics`) | cada tabela em formato Native com gzip; o `CREATE TABLE` vai no manifesto | `clickhouse.<tabela>.native.gz` |
| Artefatos (volume `artifacts-data`, o armazenamento padrão) | tar com gzip | `artifacts.tar.gz` |
| RustFS (perfil `dev`), todos os buckets | tar com gzip do diretório de dados, com o RustFS parado durante a cópia; só se ele estiver rodando | `rustfs.tar.gz` |
| Manifesto | data, commit do git, versões do PostgreSQL e do ClickHouse, revisão do Alembic do banco e do código, linhas por tabela, arquivos por volume, sha256 e tamanho de cada arquivo | `manifest.json` |

Ficam de fora: o banco `matrix_demo` do `make demo`, os modelos do Ollama (`make llm-pull` baixa de novo), artefatos num S3 externo (`MATRIX_ARTIFACT_BACKEND=s3`) e o `deploy/.env`. Guarde o `deploy/.env` à parte, junto do backup: além das senhas, ele tem o `MATRIX_SECRET_KEY`, a única chave que abre os segredos de webhook gravados no banco. O manifesto leva uma impressão dela (nunca a chave), e a restauração avisa se a stack estiver com outra.

**Fazer um backup** (com a stack de pé, `make up`):

```bash
make backup                        # backups/20261219T140000Z/
make backup BACKUP=/caminho/novo   # outra pasta (precisa não existir)
make backup-verify BACKUP=backups/20261219T140000Z          # confere sha256 e tamanho
make backup-verify BACKUP=backups/20261219T140000Z LIVE=1   # e compara as contagens com a stack de agora
```

A `api` e o `worker` param durante o backup e voltam sozinhos no fim (o worker devolve os jobs à fila ao parar), para que banco, spans e arquivos sejam do mesmo instante; o backup também espera as exclusões pendentes do ClickHouse (spans de um projeto apagado) terminarem. Um worker rodando fora do compose (`make worker-host`) não é parado: pare-o antes. O backup contém hashes de senha, chaves de API (em hash) e os dados dos projetos: trate a pasta como segredo, e restaure só backups seus (restaurar executa o SQL que está nele).

**Restaurar** (substitui os dados atuais da stack):

```bash
make restore BACKUP=backups/20261219T140000Z            # só mostra o que faria (sai com código 2)
make restore BACKUP=backups/20261219T140000Z CONFIRM=1  # restaura
```

Antes de tocar em qualquer coisa, a restauração confere o sha256 e o tamanho de todos os arquivos e **recusa** (código 3) um backup cujo schema é mais novo que o código, isto é, cuja revisão do Alembic o código não conhece: atualize o código (`git pull`), reconstrua as imagens (`make up`) e rode de novo. Com `CONFIRM=1`, ela também recusa, ainda sem tocar em nada, quando a imagem do serviço `migrate` não está na mesma revisão do código (um `git pull` sem `make up`), porque é a imagem que roda o `alembic upgrade head`. O banco do ClickHouse é sempre o `matrix` da stack; um `MATRIX_CLICKHOUSE_DATABASE` exportado no shell (como na carga da C1) é ignorado, com aviso. Um backup de schema mais antigo é aceito e o serviço `migrate` o leva à revisão atual. Com `CONFIRM=1`, ela ainda recusa (código 3) quando o Docker em uso não é o desta máquina: um `DOCKER_HOST` ou um contexto do `docker` que aponta para outra máquina (`ssh://`, `tcp://` para outro endereço) faria a restauração apagar os dados de lá. Se for isso mesmo, acrescente `ALLOW_REMOTE_DOCKER=1`. Com `CONFIRM=1`, ela:

1. sobe `postgres` e `clickhouse` se for preciso (serve para um volume novo, depois de `down -v` ou numa máquina nova) e para `web`, `worker` e `api`;
2. restaura o PostgreSQL num banco novo (`matrix_restore`, `pg_restore --single-transaction`), compara as linhas de cada tabela dele com o manifesto logo em seguida, ainda no schema do backup, e só depois troca os nomes; um erro no `pg_restore` ou uma contagem diferente deixa o banco atual intacto;
3. roda o serviço `migrate` (`alembic upgrade head` e as permissões da role `matrix_app`, que vivem fora do banco e por isso não vêm no dump);
4. restaura o ClickHouse num banco `matrix_restore` e troca os nomes; os artefatos e o RustFS são extraídos numa pasta de preparo dentro do próprio volume e só então substituem o conteúdo;
5. compara as linhas de cada tabela e os arquivos de cada volume com o manifesto (as do PostgreSQL de novo quando o schema não mudou; num backup de schema mais antigo elas já foram conferidas no passo 2, antes do migrate), apaga os bancos anteriores e volta a subir o que estava rodando.

Se algo falhar depois da troca do PostgreSQL (passos 3 a 5), a mensagem diz onde estão os dados de antes: `matrix_before_restore_<UTC>` no PostgreSQL e no ClickHouse (a troca do ClickHouse só acontece depois da carga inteira) e, nos volumes, o conteúdo antigo, que só sai depois que o tar inteiro foi lido. `web`, `api` e `worker` ficam parados de propósito. Corrija a causa e rode `make restore` de novo: ela nunca apaga os `*_before_restore_*` de uma tentativa anterior, só avisa que eles existem; apague-os à mão quando não precisar mais deles.

Na máquina nova, o caminho é: clonar o repositório na mesma versão (ou mais nova), criar o `deploy/.env` com as senhas, `make restore BACKUP=... CONFIRM=1` e `make up`.

A prova roda no job `deploy` do CI a cada push: stack do compose com dados do `verify_mvp`, artefato e objeto no RustFS, backup, `down -v`, recusas (sem `CONFIRM`, schema mais novo, checksum), restauração em volumes novos, contagens, o mesmo artefato e o mesmo objeto, e `verify_mvp` de novo sobre os dados restaurados.

### 2.8.1 Backup automático (`make backup-schedule`)

```bash
make backup-schedule     # no Mac: um backup por dia, sozinho, enquanto a stack estiver ligada
make backup-auto         # a mesma checagem agora: só faz um backup se o último tiver 24 h ou mais
make backup-unschedule   # tira o agendamento; os backups ficam
```

O agendamento é um LaunchAgent do seu usuário (`~/Library/LaunchAgents/local.matrix.backup.plist`). A cada 15 minutos ele
vê se é preciso e, na maioria das vezes, não faz nada. Os backups vão para `backups/<data UTC>-auto/`, já conferidos, e se
restauram como os outros. O log fica em `backups/auto.log`.

- **O MATRIX para por instantes.** Como no `make backup`, `api` e `worker` param durante a cópia e voltam sozinhos. Com
  job rodando ele tenta de novo em 15 minutos, até o último backup passar de 48 h.
- **Stack desligada não tem backup.** Ele não liga nada, nem o Docker; o próximo sai em até 15 minutos depois do
  `make start`, se o último estiver vencido.
- **Desligar durante um backup** espera a cópia acabar e então desliga: `make stop`, `make start`, `make backup` e
  `make restore` rodam um de cada vez.
- **Quantos ficam.** Todos, por padrão. Com `MATRIX_BACKUP_KEEP=7` em `deploy/.env`, ficam os 7 últimos automáticos. Os
  que você fez à mão, e os de antes do agendamento, nunca são apagados.
- **Se falhar**, aparece um aviso do macOS, a pasta incompleta sai e ele tenta de novo 6 h depois. A tela **Operations** e o
  alerta `MatrixBackupStale` mostram a hora do último, como já faziam.
- **O disco do Mac é o mesmo.** Isso protege de perder o volume do Docker, não de perder o Mac. Copie `backups/` para um
  disco externo de vez em quando.

No Linux, o `make backup-schedule` mostra a linha para pôr no `crontab`.

### 2.9 Observabilidade: Prometheus e alertas (perfil `observability`)

O `/metrics` da API e do worker ([`docs/metrics.md`](metrics.md)) fica desligado sem `MATRIX_METRICS_TOKEN`. O perfil `observability` sobe um Prometheus que lê os dois e avalia regras de alerta. É opcional: nada depende dele.

1. Gere um token e ponha no `deploy/.env` (no mínimo 16 caracteres; mais curto, o `/metrics` fica desligado). Um `deploy/.env` antigo pode não ter a linha `MATRIX_METRICS_TOKEN=`; sem ela (nem no shell), o compose recusa subir o `prometheus`. Os comandos abaixo acrescentam a linha se faltar e trocam o valor:
   ```bash
   grep -q '^MATRIX_METRICS_TOKEN=' deploy/.env || echo 'MATRIX_METRICS_TOKEN=' >> deploy/.env
   sed -i.bak "s/^MATRIX_METRICS_TOKEN=.*/MATRIX_METRICS_TOKEN=$(openssl rand -hex 32)/" deploy/.env && rm deploy/.env.bak
   ```
2. Suba a stack com o perfil (recria `api` e `worker` se o token mudou):
   ```bash
   make observability-up
   ```
   Use o `make`, não o `docker compose` direto: no Mac ele soma o `deploy/compose.ollama-native.yaml`. Sem esse arquivo, o comando recria `api` e `worker` apontando para o Ollama em contêiner, que não está no ar, e o juiz e os modelos locais param de responder até o próximo `make up`.
3. Abra <http://127.0.0.1:9090/targets>: `matrix-api` (`api:8000`), `matrix-worker` (`worker:9464`) e `matrix-backup` precisam estar `UP`. Os alertas ficam em <http://127.0.0.1:9090/alerts>.

**Onde o token fica.** A `api` e o `worker` recebem `MATRIX_METRICS_TOKEN` pelo ambiente, como desde a M1. O Prometheus recebe só um arquivo, `/run/secrets/matrix_metrics_token`, que o compose monta a partir da mesma variável (o `secret` `matrix_metrics_token` do `compose.yaml`). O token não está no ambiente do contêiner do Prometheus, nem em `deploy/observability/prometheus.yml`, nem em imagem nenhuma, e o Prometheus não o escreve no log nem o mostra em `/config` (lá aparece só o caminho do arquivo). Para trocar o token: mude o `deploy/.env` e rode o `make observability-up` do passo 2 (recria os três).

**O que sobe.** `prometheus` (porta `9090` só em `127.0.0.1`, sem login: não a publique fora da máquina; guarda 15 dias ou 2 GB no volume `prometheus-data`, que o `make backup` não copia) e `backup-status`, um node-exporter com todos os coletores desligados exceto o de arquivo de texto, sem porta no host. Ele serve só a hora do último `make backup` que terminou, que o [`scripts/backup.py`](../scripts/backup.py) grava em `deploy/observability/textfile/matrix_backup.prom` (ignorado pelo git). Não há Alertmanager: o alerta aparece na página de alertas, não chega por e-mail nem chat. A porta `9090` não tem login: qualquer processo desta máquina lê as métricas por ali (rotas, tipos de job e contagens; nenhum projeto, chave ou usuário, como diz o `docs/metrics.md`), e os outros contêineres da rede do compose alcançam `prometheus:9090` e `backup-status:9100`.

**Regras** ([`deploy/observability/rules/matrix.rules.yml`](../deploy/observability/rules/matrix.rules.yml), com testes em `matrix.rules.test.yml`):

| Alerta | Dispara quando | O que fazer |
|---|---|---|
| `MatrixScrapeDown` | um alvo `matrix-*` fica 5 min sem responder | serviço parado, ou token vazio/diferente (o `/metrics` responde 404/401) |
| `MatrixQueueStalled` | o job `queued` mais antigo de um tipo espera há mais de 10 min (por 5 min) | ver se o `worker` está de pé e com vagas (`matrix_worker_slots_busy`) |
| `MatrixApi5xxHigh` | mais de 5% das respostas da API em 5 min são 5xx, com pelo menos 5 erros (por 5 min) | `docker compose logs api` |
| `MatrixJudgeNotEvaluatedHigh` | na última hora, os resultados `not_evaluated` passam de 20% das chamadas do juiz, com pelo menos 10 (por 15 min) | ver o `reason` em `matrix_judge_not_evaluated_total` e se o modelo do juiz está baixado (`make llm-pull`) |
| `MatrixBackupStale` | o último `make backup` que terminou tem mais de 26 h | `make backup` |
| `MatrixBackupMissing` | nenhum backup registrado por 1 h (instalação nova, ou `backup-status` parado) | `make backup` |

O `not_evaluated` é contado por resultado e as chamadas por chamada ao modelo; uma métrica pode chamar o juiz mais de uma vez, então a fração real é no mínimo a do alerta. Os limites de 20% e 10 são os mesmos de `MATRIX_NOT_EVALUATED_ALERT_RATE` e `_MIN_SAMPLES` dos online evals.

Conferir as regras sem subir nada:
```bash
docker run --rm --entrypoint promtool -v "$PWD/deploy/observability:/obs:ro" \
  prom/prometheus:v3.17.0@sha256:a6f2ddb4d32d78318cb4b13444db5bc15121785be19b74599ae1067a9a20761c \
  test rules /obs/rules/matrix.rules.test.yml
```

A prova roda no job `deploy` do CI: `promtool check config`, `check rules` e `test rules`; a stack com o perfil, os três alvos `UP`, as regras carregadas, a hora de um backup chegando ao Prometheus, e o token procurado (e não achado) nos logs de todos os serviços, no `docker inspect` do Prometheus e nas camadas das imagens.

### 2.10 Tela de operação (web, só admin)

Em **Operations** (menu da esquerda, só para quem é `admin` ou `owner` do projeto ativo) a web mostra, para o servidor inteiro: se a API está pronta (`/ready`) e o estado do banco e do ClickHouse; se o worker responde, há quanto tempo cada um está de pé e as vagas ocupadas por faixa; a fila de jobs por tipo e a espera do job mais antigo; o último backup; e os erros contados desde que cada processo subiu (5xx da API, gateway, juiz, jobs que falharam de vez, ingestão OTLP). Valor que o servidor não informou aparece como "—". Os números não trazem projeto, chave nem modelo.

Os dados vêm do `/metrics` da API e do worker ([`docs/metrics.md`](metrics.md)), lidos pelo servidor da web com o mesmo `MATRIX_METRICS_TOKEN` do `deploy/.env`; o token nunca chega ao navegador. Sem o token, a tela mostra só a prontidão da API e explica como ligar o resto. O último backup vem do mesmo arquivo que o `backup-status` serve ao Prometheus (seção 2.9): o `make backup` grava `deploy/observability/textfile/matrix_backup.prom`, e o compose monta essa pasta só para leitura no serviço `web` (`MATRIX_BACKUP_STATUS_DIR`). A tela lê o arquivo com ou sem o perfil `observability`. Fora do compose, `MATRIX_WORKER_METRICS_URL` diz onde está o `/metrics` do worker (padrão `http://localhost:9464/metrics`).

Como os números são do servidor inteiro e a tela confere só o papel no projeto ativo, quem for `admin` ou `owner` de qualquer projeto os vê. Com `MATRIX_ALLOW_PROJECT_CREATION=true` (o padrão), qualquer usuário pode criar um projeto, virar `owner` e abrir a tela. No uso de uma pessoa só isso não muda nada; se outras pessoas tiverem conta, desligue a criação de projetos para que elas não vejam a tela.

---

### 2.x Roteiro do escopo (`make verify-scope`)

Prova pela API e pelo SDK os critérios de pronto do projeto, num projeto próprio (`verify-scope-<hora>`, criado pelo
roteiro; nada de outros projetos é lido nem alterado). Espera o compose no ar com o Ollama nativo (§2.1 e `make up`).

```bash
export MATRIX_EMAIL=...        # um usuário que possa criar projetos
export MATRIX_PASSWORD=...     # só por variável de ambiente
make verify-scope SCOPE_ARGS="--report docs/atlas/2026-12-24-ciclo11/verify-scope-parte1"
make verify-scope SCOPE_ARGS="--only c6.egress-e-provedores"     # repete um passo
```

Para o fine-tune de verdade: `export MATRIX_FINETUNE_BASE=<pasta MLX do Qwen3-0.6B>` (o modelo `mlx-community/Qwen3-0.6B-bf16`,
1,1 GB, é o que foi medido) e, opcional, `MATRIX_SCOPE_MODEL_NAME` (nome do modelo no registry e das tags do Ollama; o
padrão leva a hora). O alvo `verify-scope` já traz o `mlx` e o `mlx-lm[train]` (`--with`). O Ollama 0.40 só importa
safetensors das arquiteturas do motor MLX dele: **Qwen3 importa; Qwen2/2.5 falha com "unsupported MLX architecture"**
(o fine-tune de Qwen2.5 roda, só não vira tag do Ollama). Para o benchmark, suba um worker no host com o extra `engines`
(`cd server && uv sync --frozen --extra engines` e `uv run --no-sync matrix-worker`, com o banco em `127.0.0.1:5433`).

| Passo | Critério | O que prova |
|---|---|---|
| `c2.varredura-projeto-novo` / `c2.varredura-com-dados` | 2 | nenhuma rota de leitura responde `simulated=true`, num projeto novo e depois com os dados do critério 3 |
| `c3.finetune-mlx` | 3 | fine-tune LoRA pelo MLX (150 iterações, ~5 s), com curvas de perda de treino e validação, `mlx/peak_memory_gb` e a telemetria do Metal (`sys/gpu.0.*`, amostrada a cada 1 s) no run. Precisa de `MATRIX_FINETUNE_BASE` (pasta MLX local); **o roteiro não baixa nada** e sem a pasta o passo sai como FALHOU, com o motivo |
| `c3.registro-e-serving` | 3 | duas versões no registry ligadas a tags do Ollama criadas aqui: v1 é a base (`FROM` a pasta MLX) e v2 é o fine-tune fundido (`export_for_ollama`). Sem fine-tune, usa um modelo pequeno já instalado |
| `c3.avaliacao-real` | 3 | avaliação da base e do ajustado com o juiz LLM real, nada simulado, nota de uma contra a outra |
| `c3.benchmark-real` | 3 | `lm_eval` real (fixtures próprias, sem baixar dataset) para a base e o ajustado. **Precisa de um `matrix-worker` no host com o extra `engines`**: o worker do compose não tem `lm_eval`, e sem worker o passo sai como FALHOU com a instrução |
| `c3.champion-pelo-gateway` | 3 | `matrix/<modelo>@champion` pelo gateway; trocar o alias troca o modelo que responde |
| `c4.chamada-gateway-trace` | 4 | chamada real por chave virtual (`trace_mode=full`) a um modelo local, e o trace dela, com o conteúdo, aparece nos traces |
| `c4.span-vira-caso` | 4 | o span desse trace vira caso de um golden dataset, com a entrada original |
| `c4.playground-dois-modelos` | 4 | playground com dois modelos reais (o pequeno e o juiz `qwen2.5:7b`), nada simulado, e o resultado salvo como caso |
| `c4.experimento-metricas-novas` | 4 | dois experimentos RAG (um por modelo) com `context_recall`, `context_entities_recall`, `noise_sensitivity` e `factual_correctness` julgadas pelo `qwen2.5:7b`: as quatro com valor, nenhuma `not_evaluated` |
| `c4.comparacao-cega` | 4 | os dois experimentos numa comparação cega: o par mostrado ao avaliador não revela a origem, e o resultado só aparece ao fim. **Os votos são do próprio roteiro** (escolhe a resposta mais longa): ele prova o mecanismo, não o julgamento humano |
| `c4.regra-manda-para-a-fila` | 4 | regra `faithfulness < 0,7` e uma nota 0,3 no trace mandam o trace para a fila de revisão |
| `c4.correcao-caso-e-dpo` | 4 | concluir a revisão com uma saída corrigida cria o caso de regressão (`expected_output`) e o par DPO (`chosen` = correção, `rejected` = saída original) |
| `c11.drift-plantado-alerta` | 11 | data set de 3 versões (base, amostra igual, coluna `valor` deslocada): monitor sem alerta com a amostra igual, exatamente um alerta com o drift plantado (coluna `valor` com drift, `idade` sem) e a volta ao normal registrada. **O worker que roda o drift tem de enxergar os arquivos do data set**: com um worker no host e outro no compose, deixe o do host só com os tipos que precisam dele (abaixo) |
| `c11.redteam-achado-vira-caso` | 11 | scan de red-team contra o modelo pequeno com prompt de sistema; uma falha vira caso de regressão, repetir devolve o mesmo caso, e o caso entra num experimento com a métrica `redteam_defended` (avaliada, nada simulado) |
| `c11.rota-ab` | 11 | rota A/B com dois braços de pesos iguais: 16 sessões usam os dois, a mesma sessão fica no mesmo braço e os resultados saem por braço |
| `c11.cache-semantico` | 11 | com o padrão (cache semântico desligado no servidor) a chave `cache_mode=semantic` é recusada com 422 e o cache exato acerta a segunda chamada; com `MATRIX_GATEWAY_SEMANTIC_ENABLED=true`, a paráfrase acerta e o pedido com outro número não |
| `c11.drift-de-traces-e-webhook` | 11 | referência e janela atual de **traces reais do gateway** (31 chamadas por janela; o drift exige 30 valores de cada lado): janela igual sem drift, janela de respostas longas com drift em `output_tokens`; monitor + regra com ação `webhook` para um receptor local assinado (o roteiro sobe um em `:9099`, lê o segredo de `MATRIX_RULE_SECRET_DEFAULT` do ambiente ou do `deploy/.env`, nunca o imprime): 1 alerta e 1 webhook válido |
| `c11.rota-ab-base-e-champion` | 11 | rota A/B entre `matrix/<modelo>@1` (a base) e `matrix/<modelo>@champion`, resultado por braço, cada braço respondendo pela sua tag |
| `c11.memoria-e-latencia` | 11 | juiz (`qwen2.5:7b`), candidato e `all-minilm` carregados **juntos** (`ollama ps`): nenhum descarregado, swap não cresce mais de 2 GB; latência p50 de cada um sozinho e com os três ao mesmo tempo |
| `c4.trace-com-ferramentas-em-streaming` | 4 | `stream: true` com `tools` pelo gateway no `qwen2.5:7b` real: o modelo pede a ferramenta e o span do trace traz nome e argumentos |
| `c2.vetores-reais` | 2 | seis textos ou mais, traces de mais de um dia (enviados por OTLP com data) e três recentes: `/vectors/projection` e `/vectors/drift` com `simulated: false` |
| `c6.egress-e-provedores` | 6 | todo destino da auditoria de egress é endereço privado e nenhum log do gateway cita provedor pago ou simulação |

O que não pôde rodar conta como FALHOU, nunca como pulado; o comando sai com 1 se algum passo falhou. Os modelos
`verify-scope-*:v1/v2` criados no Ollama ficam lá (`ollama rm` para apagar).

**Dois workers (compose e host).** O do compose lê os arquivos de data set e os do registry (volume do compose) e entrega
webhooks (tem o segredo); o do host tem `lm_eval` e Docker. Cada um tem de ficar só com o que só ele faz, senão um job cai no
worker errado (drift sem os arquivos, webhook com `secret_unset`, sandbox sem Docker). No `deploy/.env`:
`MATRIX_WORKER_KINDS=artifacts.gc,benchmark.run,drift.report,drift.tick,experiment.run,judge.calibrate,mlops.evaluate,online_eval.score,project.purge_spans,runs.purge_metrics,runs.reaper,safety.scan,sweeps.importance,synthetic.generate,webhooks.deliver,webhooks.rule_deliver`;
e no host `MATRIX_WORKER_KINDS=benchmark.run.lm_eval,mlops.evaluate.lm_eval,sandbox.run`, com `DOCKER_HOST=unix://$HOME/.docker/run/docker.sock`
(o Docker Desktop do Mac não usa `/var/run/docker.sock`).

### 2.11 Benchmark e flame graph (antes e depois)

Com a stack no ar e `web`, `api` e `worker` parados (ficam só os bancos), `make perf-baseline` mede o antes e confere o ruído da máquina; depois das mudanças, `make perf LABEL=depois` e `make perf-compare A=antes B=depois`. O script só cria e apaga o banco `matrix_perf`; os dados do dia a dia não são tocados. Plano, métricas e regra de ruído: [plano de medição](atlas/2026-12-25-otimizacao/plano-de-medicao.md). `make ui-map` lista as telas, as rotas de cada uma e as ligações entre as áreas do menu.

### 2.12 Prazo para guardar traces (`MATRIX_SPAN_RETENTION_DAYS`)

Por padrão os traces ficam para sempre. Para o disco parar de crescer, escolha um prazo em dias; os mais velhos são
apagados de vez, inclusive os que já estão gravados. Como ligar, o que some e o que fica: [`docs/retention.md`](retention.md).

## 3. Tempos esperados em CPU

Os tempos abaixo refletem execução em CPU sem GPU (varia conforme velocidade da rede e número de núcleos):

| Etapa | Linux (DevBox 4 vCPU x86_64) | macOS (Apple Silicon M1/M2/M3) |
|---|---|---|
| Pull de imagens Compose (`postgres`, `clickhouse`, `rustfs`, `ollama`) | ~1–2 min (1ª vez) | ~1–2 min (1ª vez) |
| `make llm-pull` (`qwen2.5:0.5b`, `all-minilm`, `moondream`, `qwen2.5:7b`, ~6,9 GB) | ~3–6 min (1ª vez) | ~3–6 min (1ª vez) |
| 1ª chamada UMAP/numba (compilação JIT inicial) | ~15–20 s (depois < 0,1 s) | ~8–15 s (depois < 0,1 s) |
| Smoke test Ollama (`chat` + `embedding` em CPU) | ~0,5–6 s | ~0,5–4 s |
| `docker compose --profile llm up -d --build` (build API + Web + saúde) | ~3–4 min (1ª vez) | ~1–3 min (1ª vez) |
| `make verify-local` (suíte completa vs PG + CH + RustFS + Docker + Ollama) | ~15–25 min (~1–7 min por módulo via `PYTEST_ARGS`) | ~4–6 min (~1–2 min via `PYTEST_ARGS`) |

---

## 4. Problemas comuns e solução

- **macOS: `Library not loaded: ... libomp.dylib` (ao rodar UMAP, numba, lightgbm ou xgboost)**
  Instale o runtime OpenMP via Homebrew (`brew install libomp`). Se o Python não encontrar a biblioteca dinâmica automaticamente, exporte antes de rodar os testes:
  ```bash
  export DYLD_LIBRARY_PATH="$(brew --prefix libomp)/lib:${DYLD_LIBRARY_PATH:-}"
  ```

- **macOS: processo com xgboost, lightgbm e sklearn juntos (resíduo do V3, T3 do ciclo 5)**
  O conflito entre duas runtimes OpenMP (libomp do Homebrew no xgboost/lightgbm, libomp embutido no sklearn) apareceu só nos testes do SDK e foi contornado com `OMP_NUM_THREADS=1` no `conftest.py` do SDK. Em 2026-12-19 uma sonda no Mac (sklearn `RandomForest` com `n_jobs=4`, xgboost, lightgbm e xgboost de novo, no mesmo processo, 3 execuções) terminou sem falha, com e sem `OMP_NUM_THREADS=1`. O servidor não importa xgboost nem lightgbm; só o SDK os usa. Se um processo seu importar os três e travar, exporte `OMP_NUM_THREADS=1` antes de iniciá-lo.

- **`make verify-local` e o juiz padrão dos testes**
  O `verify-local` exporta `MATRIX_LOCAL_MODEL_ENDPOINTS` e `MATRIX_LOCAL_LLM_URL` para os testes ao vivo, e com isso o juiz padrão vira o Ollama. Os módulos que testam o juiz heurístico padrão limpam essas variáveis (fixture `_no_ambient_local_model` em `server/tests/conftest.py`); um módulo novo desse tipo entra na lista `_NEEDS_NO_AMBIENT_MODEL`.

- **macOS (OrbStack / Docker Desktop) e sandboxes com `--network none`**
  Em kernels LinuxKit / OrbStack, interfaces virtuais inativas podem aparecer em `/sys/class/net` além de `lo` mesmo com `--network none`. Os testes de isolamento (`server/tests/test_sandboxes_api.py`) filtram interfaces por `operstate != 'down'` para verificar que nenhuma interface de rede ativa existe além de `lo`. Se o daemon Docker não responder no Mac, confirme que o OrbStack ou Docker Desktop está aberto e com pelo menos 6 GB de RAM alocados.

- **Porta `11434` já ocupada por um Ollama nativo rodando no host**
  No Mac esse é o padrão (`MATRIX_OLLAMA=native`, passo 2.2). O `make verify-local` detecta e reaproveita o Ollama nativo em `http://127.0.0.1:11434` automaticamente após baixar os 4 modelos (`make llm-pull`). Se quiser testar especificamente o container do compose (`MATRIX_OLLAMA=container make llm-up` ou `--profile llm`), feche o app nativo antes (`osascript -e 'quit app "Ollama"'`).

- **Porta `5432` já ocupada no host (Postgres local instalado)**
  Defina `POSTGRES_PORT=5433` em `deploy/.env` (ou no ambiente antes de `make verify-local`).

- **Motores respondem `simulated=true` ou `EngineUnavailable` mesmo com Ollama rodando**
  Pela política de saída ([ADR-016](adr/016-tudo-local-ollama.md)), `MATRIX_LOCAL_LLM_URL` **precisa** constar exatamente (esquema, host e porta) em `MATRIX_LOCAL_MODEL_ENDPOINTS`:
  - Dentro do Compose no Linux (contêiner): `http://ollama:11434` nas duas, o padrão com elas vazias em `deploy/.env`.
  - Dentro do Compose no Mac (Ollama nativo): `http://host.docker.internal:11434` nas duas, o padrão de `deploy/compose.ollama-native.yaml` com elas vazias em `deploy/.env`. Se o `make up` avisar que `deploy/.env` aponta para `http://ollama:11434`, esvazie as duas linhas.
  - Rodando `matrix-api` ou `pytest` direto no host: use `http://127.0.0.1:11434` nas duas variáveis, além de instalar o extra opcional (`cd server && uv sync --extra engines --extra vectors-engines`).

- **Falha de autenticação no Postgres / ClickHouse ao trocar senhas no `deploy/.env`**
  Os volumes `postgres-data` e `clickhouse-data` só inicializam a senha na primeira criação do volume. Se alterar `POSTGRES_PASSWORD` ou `CLICKHOUSE_PASSWORD` depois da primeira subida, recrie os volumes de dados (`docker compose -f deploy/compose.yaml down -v`).

- **Gateway ou `/vectors` respondem `429` com `local_model_busy`**
  O modelo local atende no máximo `MATRIX_LOCAL_MODEL_CONCURRENCY` (padrão 8) chamadas ao mesmo tempo, somando as não-stream e os streams (um stream ocupa a vaga da abertura até fechar), e no máximo `MATRIX_LOCAL_MODEL_PER_PROJECT` (padrão 4, sempre abaixo do total quando ele passa de 1) de um mesmo projeto, por processo da API; cada projeto roda no máximo uma rota de vetores por vez. Quem passa disso espera até `MATRIX_LOCAL_MODEL_QUEUE_SECONDS` (padrão 30 s; `0` = não espera), com no máximo `MATRIX_LOCAL_MODEL_MAX_WAITING` (padrão 64) na fila, um quarto deles de um mesmo projeto; depois, `429` com `Retry-After`. Em CPU, subir a concorrência acima do `OLLAMA_NUM_PARALLEL` do Ollama só aumenta a fila dentro dele.

- **Um `500` na primeira requisição depois de reiniciar o PostgreSQL**
  Desde a G1 do Ciclo 6 o pool não testa toda conexão antes de usá-la (`pool_pre_ping` saiu do caminho quente): só a que ficou parada 30 s ou mais leva um ping. Se o PostgreSQL reiniciar, a primeira requisição que pegar uma conexão usada há menos de 30 s falha com `500`; o SQLAlchemy então descarta o pool e as seguintes funcionam. É uma troca aceita (uma ida ao banco a menos em cada requisição); para não ver o erro, reinicie a `api` e o `worker` junto com o `postgres`.

- **Gateway sob muita concorrência no mesmo projeto**
  A admissão de cada requisição grava numa transação a janela da chave virtual, a reserva do orçamento e, por último, a janela do projeto; o acerto grava a linha de log, a janela da chave, o gasto e, por último, a janela do projeto (R1 do Ciclo 7). A janela do projeto é a linha que todas as requisições do projeto atualizam, então ela fica travada só pelo próprio comando e pelo commit. A busca da chave virtual roda sem transação (um `SELECT` em autocommit). Com o banco em outra máquina, cada requisição ainda faz duas transações; o teto observado por processo da API é a CPU (C1 do Ciclo 7), não o banco.

- **Worker parado no meio de um job e relógios de máquinas diferentes**
  No desligamento, o worker espera `MATRIX_WORKER_SHUTDOWN_SECONDS` (padrão 100 s), marca os jobs em andamento como perdidos e espera mais alguns segundos. Um handler que volta nesse tempo devolve o job à fila na hora (a tentativa conta). Um que não volta deixa o job `running` até o lease vencer (`MATRIX_WORKER_LEASE_SECONDS`, padrão 300 s), para que outro worker não o comece enquanto o processo que sai ainda o executa; os contêineres de sandbox desse processo são removidos antes de ele sair (R1 do Ciclo 7). No PostgreSQL, o lease e o horário das novas tentativas usam o relógio do banco, então workers em máquinas com relógios diferentes concordam sobre quando um lease venceu; no SQLite, que fica numa máquina só, vale o relógio dela.

- **Run ou benchmark responde `429` com `job_quota_exceeded`, ou um job longo atrasa os outros**
  Cada projeto pode ter até `MATRIX_MAX_OPEN_JOBS_PER_PROJECT` (padrão 200) jobs abertos criados pelas rotas; o worker alterna entre projetos ao pegar jobs. Só contam benchmarks, sandboxes, experimentos, avaliações de modelo e scans de safety; avaliações online, webhooks e limpezas não. O worker roda `MATRIX_WORKER_SLOTS` (padrão 2, máximo 16) jobs ao mesmo tempo, mais uma vaga só para o reaper de runs, o GC de artefatos e os webhooks (`MATRIX_WORKER_SYSTEM_SLOT=true`). Para separar jobs pesados, suba outro serviço de worker com `MATRIX_WORKER_KINDS=benchmark.run,sandbox.run` e `MATRIX_WORKER_SYSTEM_SLOT=false`, ou use `docker compose up --scale worker=N`.

- **`/docs` e `/openapi.json` respondem `404`**
  Desligados por padrão (`MATRIX_API_DOCS=false`): o esquema lista todas as rotas e não exige sessão. `make dev-api` os liga. No compose, ponha `MATRIX_API_DOCS=true` em `deploy/.env` e recrie a `api`; só exponha atrás do seu próprio controle de acesso.

- **Data-set responde `413` ao criar versão (`project data-set quota exceeded`)**
  Um projeto guarda no máximo `MATRIX_DATA_SET_MAX_PROJECT_FILES` (padrão 500000) linhas de manifesto somando todas as versões, cerca de 370 bytes de banco cada. Apagar data-sets libera as linhas; uma versão idêntica à última não conta de novo. `MATRIX_DATA_SET_MAX_FILES` limita só uma versão.

- **`/vectors/projection` e `/vectors/drift` demoram a mostrar traces novos**
  O resultado é reaproveitado por projeto e parâmetros por `MATRIX_VECTOR_CACHE_SECONDS` (padrão 30; `0` desliga). Os `limit`, `cluster` e `kind` da projeção só filtram o resultado em cache. A auditoria registra uma linha `vectors.embed` por cálculo (com o número de chamadas ao modelo), não uma `egress.request` por lote; recusas e erros do servidor de modelo continuam como `egress.request`.
  Desde a W1 do Ciclo 6, `/vectors/drift` exige o papel MEMBER (um VIEWER ou uma chave só de leitura recebe `403`, e a tela de vetores mostra a projeção com um aviso no lugar do drift) e aceita só estas janelas: `reference_window_days` em 7, 14, 30 ou 90 e `production_window_days` em 1 ou 7, menor que a de referência (`422` fora disso). São 7 combinações, que cabem nas 16 entradas por projeto do cache. `/vectors/projection` segue legível por VIEWER. O limite de cálculo continua sendo o portão local (uma rota de vetores por projeto e as vagas de `MATRIX_LOCAL_MODEL_*`). A retenção do `audit_log` segue como pendência nomeada (auditoria S-4).

- **Variável definida em `deploy/.env` não muda nada no compose**
  O ambiente de `api` e `worker` em `deploy/compose.yaml` é uma lista fechada. Veja no README quais variáveis não são repassadas; para usar uma delas, acrescente-a ao `server-env` (com `${VAR:-padrão}`) e ao `deploy/.env.example`. `python3 scripts/check_compose.py` falha quando o código lê uma `MATRIX_*` que não está no compose nem em `NOT_PASSED`.

- **Aviso `still holds the example placeholder` no log da API**
  Alguma senha ou token (`MATRIX_DATABASE_URL`, `MATRIX_CLICKHOUSE_URL`, `MATRIX_ADMIN_TOKEN`, `MATRIX_SECRET_KEY`) ainda vale `change-me`, o valor de `deploy/.env.example`. O servidor só avisa (nunca imprime o valor) para não quebrar `make verify-local` e subidas rápidas; troque antes de expor a stack.

- **PostgreSQL sem superusuário (Ciclo 6, B1; auditoria S-6)**
  O banco tem duas roles. `matrix`, o superusuário criado pelo contêiner, é dono do schema e só aparece no serviço `migrate` (`MATRIX_MIGRATION_DATABASE_URL`), que roda uma vez a cada `up`: `alembic upgrade head` e depois `matrix-db-roles`. Esse comando cria ou atualiza a role `matrix_app` (com a senha de `POSTGRES_APP_PASSWORD`; sem SUPERUSER, CREATEROLE, CREATEDB, REPLICATION ou BYPASSRLS, membro de nenhuma role, dona de nada e sem tabelas temporárias, porque o `TEMPORARY` do banco é revogado de `PUBLIC` desde a R1 do Ciclo 7) e dá a ela `SELECT, INSERT, UPDATE, DELETE` nas tabelas e `USAGE, SELECT, UPDATE` nas sequências, também por padrão para as tabelas que migrações futuras criarem. `alembic_version` ela só lê. A API e o worker conectam como `matrix_app` (`MATRIX_DATABASE_URL`): uma falha neles não altera schema, não cria roles e não lê a senha do superusuário. Trocar `POSTGRES_APP_PASSWORD` e dar `up` de novo atualiza a senha da role.
  **Instalação que já existia:** desde a R1 do Ciclo 7, o `make up` acrescenta ao `deploy/.env` uma `POSTGRES_APP_PASSWORD` aleatória quando a linha não existe (a senha não aparece no terminal), e o `migrate` cria a role no mesmo `up`, no volume que já existe. Uma linha `POSTGRES_APP_PASSWORD=` vazia é escolha de quem editou o arquivo: o `make up` só avisa. Quem sobe com `docker compose` direto, sem o `make up`, segue a regra antiga: sem `POSTGRES_APP_PASSWORD` no `deploy/.env`, nada muda: as duas URLs usam `matrix`, o `matrix-db-roles` só avisa e a API registra `MATRIX_DATABASE_URL connects as 'matrix', which has SUPERUSER...` no log. Para ligar, acrescente `POSTGRES_APP_PASSWORD` ao `deploy/.env` e rode `docker compose -f deploy/compose.yaml up -d --build`; o volume `postgres-data` continua o mesmo.
  **Fora do compose:** defina `MATRIX_MIGRATION_DATABASE_URL` com a dona do schema e `MATRIX_DATABASE_URL` com a role da aplicação, e rode `alembic upgrade head` e `matrix-db-roles` antes de subir API e worker. A dona pode ser um superusuário ou uma role com `CREATEROLE` dona do banco. Sem `MATRIX_MIGRATION_DATABASE_URL`, o Alembic usa `MATRIX_DATABASE_URL` como antes. `python3 scripts/check_compose.py` avisa (sem falhar) quando nenhum serviço define a URL de migração, quando ela chega a `api` ou `worker`, ou quando eles conectam como o superusuário do contêiner.

- **Fixar imagens por digest (auditoria S-7)**
  Desde o ciclo 5 (O1) toda imagem do `deploy/compose.yaml` e todo `FROM` de `server/Dockerfile` e `apps/web/Dockerfile` levam o digest do **índice** multi-arch (`imagem:tag@sha256:<digest>`): a tag fica de rótulo e o digest manda, então a imagem serve em arm64 e amd64 e não muda por baixo. O `rustfs` saiu de `latest` para uma tag versionada. O teste `server/tests/test_check_compose.py` falha se uma imagem do compose ou um `FROM` desses Dockerfiles ficar sem digest, e `python3 scripts/check_compose.py --pins` lista as que estiverem.
  Para atualizar uma imagem (nova versão ou correção de segurança da mesma tag), com rede e Docker:
  ```bash
  docker buildx imagetools inspect clickhouse/clickhouse-server:24.8 --format '{{.Manifest.Digest}}'   # digest do índice multi-arch
  ```
  troque o digest no `deploy/compose.yaml` (ou no `FROM`) e rode `make verify-local`. Sem Docker, o cabeçalho `Docker-Content-Digest` da API do registro (pedindo `application/vnd.oci.image.index.v1+json`) dá o mesmo valor. As tags `24.8`, `pg16` e `22-alpine` recebem correções do fornecedor; com o digest fixo, elas só entram quando alguém atualizar o digest, então revise os digests a cada ciclo.

- **Memória alta do Ollama após os testes**
  O Ollama tira o modelo da memória depois de 5 minutos sem uso, e mantém até 3 modelos carregados ao mesmo tempo. `ollama ps` mostra o que está carregado e até quando; `ollama stop qwen2.5:7b` descarrega um modelo na hora.
  O lugar do ajuste depende de onde o Ollama roda (passo 2.2). **O Ollama do Mac não lê o `deploy/.env`:** `OLLAMA_KEEP_ALIVE` ali só vale para o contêiner do perfil `llm`.

  No Mac, com o app do Ollama, defina a variável para o sistema, feche o app e abra de novo:
  ```bash
  launchctl setenv OLLAMA_KEEP_ALIVE 1m            # descarrega depois de 1 minuto sem uso
  launchctl setenv OLLAMA_MAX_LOADED_MODELS 1      # opcional: um modelo por vez; a troca de modelo fica mais lenta
  osascript -e 'quit app "Ollama"' && sleep 2 && open -a Ollama
  ```
  O `launchctl setenv` vale até o Mac reiniciar; depois disso, rode de novo. Para voltar ao padrão, `launchctl unsetenv` com o nome da variável e reabra o app. Para conferir, chame um modelo e veja a coluna `UNTIL` de `ollama ps`.
  Se você inicia o Ollama pelo terminal, passe a variável no comando: `OLLAMA_KEEP_ALIVE=1m ollama serve`.

  Com o contêiner (Linux, ou `MATRIX_OLLAMA=container`), mude `OLLAMA_KEEP_ALIVE` em `deploy/.env` e rode `make llm-up`, que recria o serviço.
