.PHONY: test lint dev-api dev-web up demo llm-up llm-pull sandbox-image worker-host verify-local backup restore backup-verify

test:
	cd server && uv run pytest -q
	cd sdk/python && uv run pytest -q
	cd apps/web && npm run test

lint:
	cd server && uv run ruff check .
	cd sdk/python && uv run ruff check .
	cd apps/web && npx tsc --noEmit

dev-api:
	cd server && MATRIX_API_DOCS=1 MATRIX_SPAN_STORE=memory MATRIX_DATABASE_URL=sqlite:///./matrix.db uv run matrix-api

dev-web:
	cd apps/web && npm run dev

# Local model server (ADR-016): only the ollama service of the `llm` profile, then the default models.
COMPOSE ?= docker compose -f deploy/compose.yaml
LOCAL_CHAT_MODEL ?= qwen2.5:0.5b
LOCAL_EMBED_MODEL ?= all-minilm
LOCAL_VISION_MODEL ?= moondream
# Local LLM judge of experiments and online evals (ADR-018, ADR-020: 7b chosen by the J2 calibration, ~4.7 GB).
LOCAL_JUDGE_MODEL ?= qwen2.5:7b
_COMPOSE_LLM_ENV = if [ -f deploy/.env ]; then :; else export POSTGRES_PASSWORD=$${POSTGRES_PASSWORD:-unused} CLICKHOUSE_PASSWORD=$${CLICKHOUSE_PASSWORD:-unused} MATRIX_WEB_ORIGIN=$${MATRIX_WEB_ORIGIN:-http://localhost:3000} RUSTFS_ACCESS_KEY=$${RUSTFS_ACCESS_KEY:-unused} RUSTFS_SECRET_KEY=$${RUSTFS_SECRET_KEY:-unused}; fi

up:
	@test -f deploy/.env || { echo "Missing deploy/.env. Run: cp deploy/.env.example deploy/.env (and replace change-me)" >&2; exit 1; }
	@python3 scripts/ensure_app_password.py deploy/.env
	$(COMPOSE) up --build

llm-up:
	@$(_COMPOSE_LLM_ENV); $(COMPOSE) --profile llm up -d --wait ollama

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
		$(COMPOSE) --profile llm exec -T ollama ollama pull "$$m" || exit 1; \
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

# Backup e restauração da stack do compose (Ciclo 7 H1; docs/local.md, "Backup e restauração").
# make backup [BACKUP=pasta-nova]; make restore BACKUP=pasta CONFIRM=1; make backup-verify BACKUP=pasta [LIVE=1]
backup:
	python3 scripts/backup.py --compose "$(COMPOSE)" backup $(if $(BACKUP),--out "$(BACKUP)")

restore:
	@test -n "$(BACKUP)" || { echo "Use: make restore BACKUP=backups/<pasta> CONFIRM=1" >&2; exit 1; }
	python3 scripts/backup.py --compose "$(COMPOSE)" restore "$(BACKUP)" $(if $(filter 1,$(CONFIRM)),--confirm)

backup-verify:
	@test -n "$(BACKUP)" || { echo "Use: make backup-verify BACKUP=backups/<pasta> [LIVE=1]" >&2; exit 1; }
	python3 scripts/backup.py --compose "$(COMPOSE)" verify "$(BACKUP)" $(if $(filter 1,$(LIVE)),--live)
