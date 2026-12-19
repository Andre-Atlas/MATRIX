# syntax=docker/dockerfile:1
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.11.32 /uv /usr/local/bin/uv
# python:*-slim already ships ca-certificates, so HTTPS to the model providers works as is. Behind a
# TLS-intercepting proxy, pass its CA as a build secret (never baked into the image; audit P-13):
#   make server-image BUILD_CA=/path/ca.crt
#   (or: docker build --secret id=ca,src=/path/ca.crt -t matrix-server server)
# Every `uv` step below then trusts it through SSL_CERT_FILE.
RUN groupadd --system --gid 10001 matrix \
    && useradd --system --uid 10001 --gid matrix --home-dir /app --no-create-home --shell /usr/sbin/nologin matrix
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN --mount=type=secret,id=ca,required=false \
    if [ -s /run/secrets/ca ]; then export SSL_CERT_FILE=/run/secrets/ca UV_NATIVE_TLS=1; fi; \
    uv sync --frozen --no-dev --no-install-project
COPY src ./src
COPY alembic.ini ./
COPY migrations ./migrations
# numpy is not a base dependency (it comes with the `vectors-engines` extra), but the vector projection,
# clustering and gap paths run vectorized only with it (audit R-4). Install the version uv.lock pins,
# alone, after the last `uv sync` (which removes packages outside the selection).
RUN --mount=type=secret,id=ca,required=false \
    if [ -s /run/secrets/ca ]; then export SSL_CERT_FILE=/run/secrets/ca UV_NATIVE_TLS=1; fi; \
    uv sync --frozen --no-dev \
    && uv pip install --no-deps --python /app/.venv/bin/python \
        "$(uv export --frozen --no-dev --extra vectors-engines --no-hashes --no-header --no-annotate | grep -E '^numpy==')" \
    && mkdir -p /app/artifacts \
    && chown matrix:matrix /app /app/artifacts
ENV PATH="/app/.venv/bin:$PATH"
# Code and virtualenv stay root-owned (read-only for the service); only /app/artifacts (local
# artifact store) and /app itself are writable by the unprivileged user.
USER matrix
EXPOSE 8000
CMD ["matrix-api"]
