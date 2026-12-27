.PHONY: test lint dev-api dev-web up start stop demo llm-up llm-pull sandbox-image worker-host verify-local verify-scope perf perf-compare perf-baseline ui-map backup restore backup-verify backup-auto backup-schedule backup-unschedule observability-up

test:
	cd server && uv run pytest -q
	cd sdk/python && uv run pytest -q
	cd apps/mcp && uv run pytest -q
	cd apps/web && npm run test

lint:
	cd server && uv run ruff check .
	cd sdk/python && uv run ruff check .
	cd apps/mcp && uv run ruff check .
	cd apps/web && npx tsc --noEmit

dev-api:
	cd server && MATRIX_API_DOCS=1 MATRIX_SPAN_STORE=memory MATRIX_DATABASE_URL=sqlite:///./matrix.db uv run matrix-api

dev-web:
	cd apps/web && npm run dev

# Local model server (ADR-016). Where it runs (Ciclo 9 M0, AND-112): `native` = Ollama on the host (app or
# `ollama serve`; on macOS it uses Metal, which Docker does not), `container` = the ollama service of the `llm`
# profile. Default: native on macOS, container elsewhere. Native adds deploy/compose.ollama-native.yaml, which
# points api/worker at http://host.docker.internal:11434 unless deploy/.env sets the two URLs.
UNAME_S := $(shell uname -s 2>/dev/null)
MATRIX_OLLAMA ?= $(if $(filter Darwin,$(UNAME_S)),native,container)
ifeq ($(filter native container,$(MATRIX_OLLAMA)),)
$(error MATRIX_OLLAMA must be native or container, not '$(MATRIX_OLLAMA)')
endif
OLLAMA_NATIVE_URL ?= http://127.0.0.1:11434
# Light profile (docs/local.md, 2.3.2): MATRIX_LIGHT=1, here or in deploy/.env, adds deploy/compose.light.yaml (a smaller
# ClickHouse and less frequent healthchecks). Off by default. The environment wins over deploy/.env.
MATRIX_LIGHT ?= $(shell sed -n 's/^[[:space:]]*MATRIX_LIGHT=//p' deploy/.env 2>/dev/null | tail -n1 | tr -d "\"' \r")
ifneq ($(filter-out 0 1,$(MATRIX_LIGHT)),)
$(error MATRIX_LIGHT must be 1, 0 or empty, not '$(MATRIX_LIGHT)')
endif
COMPOSE ?= docker compose -f deploy/compose.yaml$(if $(filter native,$(MATRIX_OLLAMA)), -f deploy/compose.ollama-native.yaml)$(if $(filter 1,$(MATRIX_LIGHT)), -f deploy/compose.light.yaml)
LOCAL_CHAT_MODEL ?= qwen2.5:0.5b
LOCAL_EMBED_MODEL ?= all-minilm
LOCAL_VISION_MODEL ?= moondream
# Local LLM judge of experiments and online evals (ADR-018, ADR-020: 7b chosen by the J2 calibration, ~4.7 GB).
LOCAL_JUDGE_MODEL ?= qwen2.5:7b
_COMPOSE_LLM_ENV = if [ -f deploy/.env ]; then :; else export POSTGRES_PASSWORD=$${POSTGRES_PASSWORD:-unused} CLICKHOUSE_PASSWORD=$${CLICKHOUSE_PASSWORD:-unused} MATRIX_WEB_ORIGIN=$${MATRIX_WEB_ORIGIN:-http://localhost:3000} RUSTFS_ACCESS_KEY=$${RUSTFS_ACCESS_KEY:-unused} RUSTFS_SECRET_KEY=$${RUSTFS_SECRET_KEY:-unused}; fi

up:
	@test -f deploy/.env || { echo "Missing deploy/.env. Run: cp deploy/.env.example deploy/.env (and replace change-me)" >&2; exit 1; }
	@python3 scripts/ensure_app_password.py deploy/.env
	@$(_OLLAMA_ENV_CHECK)
	$(COMPOSE) up --build

# Day-to-day use (docs/local.md, 2.3.1): `make start` turns the stack on in the background, without rebuilding images,
# and returns when the web answers; `make stop` turns everything off, the services of the optional profiles too, and
# keeps every volume. With no container running, Docker Desktop stops its virtual machine a few minutes later and
# gives the memory back. After a `git pull`, `make start BUILD=1` (or `make up`) rebuilds the images.
START_WEB_URL ?= http://127.0.0.1:3000
START_WEB_SECONDS ?= 60
START_DOCKER_SECONDS ?= 90
# On macOS, opens Docker Desktop (or OrbStack, when its context is the active one) if the engine is not running.
_DOCKER_AWAKE = docker info >/dev/null 2>&1 || { \
	if [ "$(UNAME_S)" != Darwin ]; then echo "start: o Docker nao esta respondendo; ligue-o e rode de novo." >&2; exit 1; fi; \
	app=Docker; if [ "$$(docker context show 2>/dev/null)" = orbstack ]; then app=OrbStack; fi; \
	echo "start: abrindo o $$app"; open -ga "$$app" || exit 1; \
	n=0; until docker info >/dev/null 2>&1; do \
		n=$$((n + 1)); [ $$n -lt $(START_DOCKER_SECONDS) ] || { echo "start: o $$app nao respondeu em $(START_DOCKER_SECONDS) s" >&2; exit 1; }; \
		sleep 1; \
	done; }

start:
	@test -f deploy/.env || { echo "Missing deploy/.env. Run: cp deploy/.env.example deploy/.env (and replace change-me)" >&2; exit 1; }
	@python3 scripts/ensure_app_password.py deploy/.env
	@$(_OLLAMA_ENV_CHECK)
	@t0=$$(date +%s); \
	$(_DOCKER_AWAKE); \
	python3 scripts/stack_lock.py $(COMPOSE) up -d $(if $(filter 1,$(BUILD)),--build )--wait api worker web || exit 1; \
	n=0; until curl -fsS -o /dev/null --max-time 2 $(START_WEB_URL)/ 2>/dev/null; do \
		n=$$((n + 1)); [ $$n -lt $(START_WEB_SECONDS) ] || { echo "start: a web nao respondeu em $(START_WEB_URL) em $(START_WEB_SECONDS) s; veja: $(COMPOSE) logs web" >&2; exit 1; }; \
		sleep 1; \
	done; \
	origin=$$(sed -n 's/^[[:space:]]*MATRIX_WEB_ORIGIN=//p' deploy/.env | tail -n1); \
	echo "start: MATRIX no ar em $$(( $$(date +%s) - t0 )) s. Abra $${origin:-$(START_WEB_URL)}"

stop:
	@test -f deploy/.env || { echo "Missing deploy/.env: nothing to stop from this folder." >&2; exit 1; }
	python3 scripts/stack_lock.py $(COMPOSE) --profile '*' stop
	@left=$$(docker ps -q | wc -l | tr -d ' '); \
	echo "stop: MATRIX desligado; os dados continuam nos volumes. Para ligar: make start"; \
	if [ "$$left" -gt 0 ]; then \
		echo "stop: ainda ha $$left conteiner(es) ligados fora do MATRIX; o Docker so devolve a memoria quando nenhum estiver rodando."; \
	fi

# How many jobs are running and waiting, for whoever is about to run `make stop` (the Mac app asks first).
.PHONY: jobs-running
jobs-running:
	@$(COMPOSE) exec -T postgres psql -U matrix -d matrix -tAc "SELECT 'running=' || count(*) FILTER (WHERE status = 'running') || chr(10) || 'queued=' || count(*) FILTER (WHERE status = 'queued') FROM jobs"

# Prometheus and the alert rules (docs/local.md, 2.9), with the same compose files as `make up`: calling the compose
# without deploy/compose.ollama-native.yaml would recreate api and worker pointing at the container's Ollama, which
# does not run on the Mac (Z1 of ciclo 8, P1-01).
observability-up:
	@test -f deploy/.env || { echo "Missing deploy/.env. Run: cp deploy/.env.example deploy/.env (and replace change-me)" >&2; exit 1; }
	@$(_OLLAMA_ENV_CHECK)
	$(COMPOSE) --profile observability up -d

# Native mode warns when deploy/.env still pins the container URL (an old copy of .env.example): it wins over
# the native default, and api/worker would look for the ollama service that is not running.
_OLLAMA_ENV_CHECK = if [ "$(MATRIX_OLLAMA)" = native ] && [ -f deploy/.env ] && grep -Eq '^[[:space:]]*MATRIX_LOCAL_(MODEL_ENDPOINTS|LLM_URL)=.*//ollama:11434' deploy/.env; then \
	echo "WARN: deploy/.env aponta MATRIX_LOCAL_MODEL_ENDPOINTS/MATRIX_LOCAL_LLM_URL para o conteiner (http://ollama:11434)."; \
	echo "      Com o Ollama nativo (MATRIX_OLLAMA=native), deixe as duas vazias em deploy/.env (docs/local.md, 2.2)."; \
	fi

llm-up:
ifeq ($(MATRIX_OLLAMA),native)
	@command -v ollama >/dev/null 2>&1 || { \
		echo "llm-up: Ollama nativo nao encontrado (MATRIX_OLLAMA=native, padrao no macOS: o conteiner nao usa o Metal)." >&2; \
		echo "        Instale o app (https://ollama.com/download) ou 'brew install ollama', ou use o conteiner: MATRIX_OLLAMA=container." >&2; \
		exit 1; }
	@$(_OLLAMA_ENV_CHECK)
	@if curl -fsS --max-time 2 $(OLLAMA_NATIVE_URL)/api/version >/dev/null 2>&1; then \
		echo "llm-up: Ollama nativo ja no ar em $(OLLAMA_NATIVE_URL)"; exit 0; \
	fi; \
	if [ "$(UNAME_S)" = Darwin ] && open -ga Ollama >/dev/null 2>&1; then \
		echo "llm-up: abrindo o app Ollama"; \
	else \
		echo "llm-up: iniciando 'ollama serve' (log em $${TMPDIR:-/tmp}/matrix-ollama.log)"; \
		nohup ollama serve >"$${TMPDIR:-/tmp}/matrix-ollama.log" 2>&1 & \
	fi; \
	for i in $$(seq 1 30); do \
		curl -fsS --max-time 2 $(OLLAMA_NATIVE_URL)/api/version >/dev/null 2>&1 && { echo "llm-up: Ollama nativo no ar em $(OLLAMA_NATIVE_URL)"; exit 0; }; \
		sleep 1; \
	done; \
	echo "llm-up: o Ollama nativo nao respondeu em $(OLLAMA_NATIVE_URL) em 30 s" >&2; exit 1
else
	@$(_COMPOSE_LLM_ENV); $(COMPOSE) --profile llm up -d --wait ollama
endif

llm-pull:
	@$(_COMPOSE_LLM_ENV); \
	read_env() { grep -E "^[[:space:]]*$$1=" deploy/.env 2>/dev/null | tail -n1 | cut -d= -f2- | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$$//' -e "s/^['\"]//" -e "s/['\"]$$//"; }; \
	chat="$${MATRIX_LOCAL_CHAT_MODEL:-$$( [ -f deploy/.env ] && read_env MATRIX_LOCAL_CHAT_MODEL || true )}"; \
	embed="$${MATRIX_LOCAL_EMBED_MODEL:-$$( [ -f deploy/.env ] && read_env MATRIX_LOCAL_EMBED_MODEL || true )}"; \
	vision="$${MATRIX_LOCAL_VISION_MODEL:-$$( [ -f deploy/.env ] && read_env MATRIX_LOCAL_VISION_MODEL || true )}"; \
	judge_provider="$${MATRIX_JUDGE_PROVIDER-$$( [ -f deploy/.env ] && read_env MATRIX_JUDGE_PROVIDER || true )}"; \
	judge="$${MATRIX_JUDGE_MODEL-$$( [ -f deploy/.env ] && read_env MATRIX_JUDGE_MODEL || true )}"; \
	case "$$(printf '%s' "$$judge_provider" | tr '[:upper:]' '[:lower:]')" in \
		""|ollama) judge="$${judge:-$(LOCAL_JUDGE_MODEL)}" ;; \
		*) echo "llm-pull: MATRIX_JUDGE_PROVIDER=$$judge_provider, no local judge to pull"; judge="" ;; \
	esac; \
	for m in "$${chat:-$(LOCAL_CHAT_MODEL)}" "$${embed:-$(LOCAL_EMBED_MODEL)}" "$${vision:-$(LOCAL_VISION_MODEL)}" "$$judge"; do \
		[ -n "$$m" ] || continue; \
		$(if $(filter native,$(MATRIX_OLLAMA)),ollama pull "$$m",$(COMPOSE) --profile llm exec -T ollama ollama pull "$$m") || exit 1; \
	done

# Inspect AI sandbox image (L4). Must be listed in MATRIX_SANDBOX_IMAGES. Behind a TLS-intercepting
# proxy pass its CA: make sandbox-image SANDBOX_BUILD_CA=/path/ca.crt (a build secret, not baked in).
SANDBOX_INSPECT_IMAGE ?= matrix-sandbox-inspect:0.3.293
SANDBOX_BUILD_CA ?=

sandbox-image:
	docker build $(if $(SANDBOX_BUILD_CA),--secret id=ca$(comma)src=$(SANDBOX_BUILD_CA),) \
		-t $(SANDBOX_INSPECT_IMAGE) deploy/sandbox-inspect

worker-host:
	cd server && MATRIX_SANDBOX_IMAGES="python:3.12-slim,$(SANDBOX_INSPECT_IMAGE)" uv run matrix-worker

comma := ,

# `make demo` usa o banco `matrix_demo` do PostgreSQL do compose (criado se faltar), com a senha de
# POSTGRES_PASSWORD (ambiente ou deploy/.env). MATRIX_DEMO_DATABASE_URL aponta outro banco (auditoria P-14).
demo:
	@url=$$(uv run --project server python scripts/demo_db.py) || exit 1; \
	(cd server && MATRIX_DATABASE_URL="$$url" uv run alembic upgrade head) && \
	MATRIX_DATABASE_URL="$$url" uv run --project server python scripts/verify_mvp.py

verify-local:
	cd server && uv sync --frozen --extra engines --extra vectors-engines
	uv run --project server --frozen --extra engines --extra vectors-engines python scripts/verify_local.py $(PYTEST_ARGS)

# Roteiro do escopo (S1, ciclo 11; docs/local.md): MATRIX_EMAIL e MATRIX_PASSWORD no ambiente; SCOPE_ARGS="--only <passo>".
# MATRIX_FINETUNE_BASE (pasta MLX local) liga o passo de fine-tune; sem ela ele sai como FALHOU, nada é baixado.
verify-scope:
	uv run --project server --with opentelemetry-exporter-otlp-proto-http --with psutil --with 'mlx>=0.32' --with 'mlx-lm[train]>=0.32' python scripts/verify_scope.py $(SCOPE_ARGS)

# Benchmark e flame graph, para o antes e o depois (docs/atlas/2026-12-25-otimizacao/plano-de-medicao.md).
# make perf LABEL=antes [PERF_ARGS="--rounds 5"]; make perf-compare A=antes B=depois.
# make perf-baseline mede o antes e confere o ruído. Usa os bancos do compose, só no `matrix_perf`.
PERF := $(if $(filter Darwin,$(shell uname)),caffeinate -i )uv run --project server --with opentelemetry-exporter-otlp-proto-http --with psutil python scripts/perf/bench.py
perf:
	$(PERF) medir --label "$(LABEL)" $(PERF_ARGS)

# A mesma medição duas vezes, sem mudar nada: o que "melhorou" ou "piorou" nessa comparação é ruído da máquina.
perf-baseline: LABEL := $(or $(LABEL),antes)
perf-baseline:
	$(PERF) medir --label "$(LABEL)" $(PERF_ARGS)
	$(PERF) medir --label "$(LABEL)-bis" --no-profile --skip-build $(PERF_ARGS)
	$(PERF) comparar "$(LABEL)" "$(LABEL)-bis"

perf-compare:
	$(PERF) comparar "$(A)" "$(B)"

# MCP do MATRIX para Claude, Antigravity e ChatGPT (docs/mcp.md): só lê; com WRITE=1 também cria, nunca apaga.
# make mcp-key [PROJECT=nome] [WRITE=1]; make mcp-connect [WRITE=1] [CLIENTS=claude-code,chatgpt] [SHOW=1] [REMOVE=1]
.PHONY: mcp-key mcp-connect
mcp-key:
	@python3 scripts/mcp_key.py --compose "$(COMPOSE)" $(if $(PROJECT),--project "$(PROJECT)") $(if $(filter 1,$(WRITE)),--write)

mcp-connect:
	@cd apps/mcp && uv sync --frozen --no-dev --quiet && .venv/bin/matrix-mcp-connect $(if $(CLIENTS),--clients "$(CLIENTS)") $(if $(filter 1,$(WRITE)),--write) $(if $(filter 1,$(SHOW)),--show) $(if $(filter 1,$(REMOVE)),--remove)

# Mapa das telas, dos menus e das ligações entre áreas, lido do código da web.
ui-map:
	uv run --project server python scripts/perf/ui_map.py

# Backup e restauração da stack do compose (Ciclo 7 H1; docs/local.md, "Backup e restauração").
# make backup [BACKUP=pasta-nova]; make restore BACKUP=pasta CONFIRM=1 [ALLOW_REMOTE_DOCKER=1]; make backup-verify BACKUP=pasta [LIVE=1]
backup:
	python3 scripts/backup.py --compose "$(COMPOSE)" backup $(if $(BACKUP),--out "$(BACKUP)")

# Automatic backup (docs/local.md, 2.8.1): `backup-auto` makes one only when the last is 24 h old or more;
# `backup-schedule` has macOS call it every hour (a LaunchAgent of the user), `backup-unschedule` takes that off.
backup-auto:
	@python3 scripts/backup_auto.py --compose "$(COMPOSE)" run

backup-schedule backup-unschedule:
	@python3 scripts/backup_auto.py $(@:backup-%=%)

restore:
	@test -n "$(BACKUP)" || { echo "Use: make restore BACKUP=backups/<pasta> CONFIRM=1" >&2; exit 1; }
	python3 scripts/backup.py --compose "$(COMPOSE)" restore "$(BACKUP)" $(if $(filter 1,$(CONFIRM)),--confirm) $(if $(filter 1,$(ALLOW_REMOTE_DOCKER)),--allow-remote-docker)

backup-verify:
	@test -n "$(BACKUP)" || { echo "Use: make backup-verify BACKUP=backups/<pasta> [LIVE=1]" >&2; exit 1; }
	python3 scripts/backup.py --compose "$(COMPOSE)" verify "$(BACKUP)" $(if $(filter 1,$(LIVE)),--live)

# MATRIX as a Mac app, with an icon (docs/app-mac.md): it runs `make start` when it opens and `make stop` when it closes.
# Needs only the Apple command line tools.
.PHONY: mac-app mac-app-install mac-app-test
mac-app:
	@apps/mac/build.sh

mac-app-install:
	@apps/mac/build.sh install

mac-app-test:
	@mkdir -p apps/mac/build
	swiftc -module-name MATRIXTests -o apps/mac/build/tests apps/mac/Sources/Core.swift apps/mac/Tests/main.swift
	@apps/mac/build/tests
