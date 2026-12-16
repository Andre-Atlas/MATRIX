.PHONY: test lint dev-api dev-web up demo llm-up llm-pull verify-local

test:
	cd server && uv run pytest -q
	cd sdk/python && uv run pytest -q
	cd apps/web && npm run test

lint:
	cd server && uv run ruff check .
	cd sdk/python && uv run ruff check .
	cd apps/web && npx tsc --noEmit

dev-api:
	cd server && MATRIX_SPAN_STORE=memory MATRIX_DATABASE_URL=sqlite:///./matrix.db uv run matrix-api

dev-web:
	cd apps/web && npm run dev

# Local model server (ADR-016): only the ollama service of the `llm` profile, then the default models.
COMPOSE ?= docker compose -f deploy/compose.yaml
LOCAL_CHAT_MODEL ?= qwen2.5:0.5b
LOCAL_EMBED_MODEL ?= all-minilm
LOCAL_VISION_MODEL ?= moondream
_COMPOSE_LLM_ENV = if [ -f deploy/.env ]; then :; else export POSTGRES_PASSWORD=$${POSTGRES_PASSWORD:-unused} CLICKHOUSE_PASSWORD=$${CLICKHOUSE_PASSWORD:-unused} MATRIX_WEB_ORIGIN=$${MATRIX_WEB_ORIGIN:-http://localhost:3000} RUSTFS_ACCESS_KEY=$${RUSTFS_ACCESS_KEY:-unused} RUSTFS_SECRET_KEY=$${RUSTFS_SECRET_KEY:-unused}; fi

up:
	@test -f deploy/.env || { echo "Missing deploy/.env. Run: cp deploy/.env.example deploy/.env (and replace change-me)" >&2; exit 1; }
	$(COMPOSE) up --build

llm-up:
	@$(_COMPOSE_LLM_ENV); $(COMPOSE) --profile llm up -d --wait ollama

llm-pull:
	@$(_COMPOSE_LLM_ENV); \
	read_env() { grep -E "^[[:space:]]*$$1=" deploy/.env 2>/dev/null | tail -n1 | cut -d= -f2- | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$$//' -e "s/^['\"]//" -e "s/['\"]$$//"; }; \
	chat="$${MATRIX_LOCAL_CHAT_MODEL:-$$( [ -f deploy/.env ] && read_env MATRIX_LOCAL_CHAT_MODEL || true )}"; \
	embed="$${MATRIX_LOCAL_EMBED_MODEL:-$$( [ -f deploy/.env ] && read_env MATRIX_LOCAL_EMBED_MODEL || true )}"; \
	vision="$${MATRIX_LOCAL_VISION_MODEL:-$$( [ -f deploy/.env ] && read_env MATRIX_LOCAL_VISION_MODEL || true )}"; \
	for m in "$${chat:-$(LOCAL_CHAT_MODEL)}" "$${embed:-$(LOCAL_EMBED_MODEL)}" "$${vision:-$(LOCAL_VISION_MODEL)}"; do \
		$(COMPOSE) --profile llm exec -T ollama ollama pull "$$m" || exit 1; \
	done

DEMO_DATABASE_URL ?= postgresql+psycopg://matrix:matrix@localhost:5432/matrix

demo:
	cd server && MATRIX_DATABASE_URL='$(DEMO_DATABASE_URL)' uv run alembic upgrade head
	MATRIX_DATABASE_URL='$(DEMO_DATABASE_URL)' uv run --project server python scripts/verify_mvp.py

verify-local:
	cd server && uv sync --frozen --extra vectors-engines
	uv run --project server --frozen --extra vectors-engines python scripts/verify_local.py $(PYTEST_ARGS)
