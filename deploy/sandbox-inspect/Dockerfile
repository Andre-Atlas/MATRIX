# syntax=docker/dockerfile:1
# Inspect AI sandbox image (ADR-016, L4). Runs one Inspect evaluation per container under the
# hardened `docker run` flags of `matrix_server.sandboxes` (no network, read-only rootfs, uid 65534).
# The model is reached only through the stdio relay of the MATRIX server; nothing here talks to
# the network at run time.
#
# Build (pins below; tag must be listed in MATRIX_SANDBOX_IMAGES):
#   docker build -t matrix-sandbox-inspect:0.3.293 deploy/sandbox-inspect
# Behind a TLS-intercepting proxy, pass its CA as a build secret (never baked into the image):
#   docker build --secret id=ca,src=/path/ca.crt -t matrix-sandbox-inspect:0.3.293 deploy/sandbox-inspect
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

ARG INSPECT_AI_VERSION=0.3.293
ARG OPENAI_VERSION=3.60.0
ARG REGEX_VERSION=2026.11.30

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN --mount=type=secret,id=ca,required=false \
    if [ -s /run/secrets/ca ]; then export PIP_CERT=/run/secrets/ca; fi; \
    pip install "inspect-ai==${INSPECT_AI_VERSION}" "openai==${OPENAI_VERSION}" "regex==${REGEX_VERSION}" \
    && python -c "import inspect_ai, openai, regex; print(inspect_ai.__version__)"
# Precompile so a read-only rootfs never needs to write bytecode (compileall may warn on a few
# test files shipped inside wheels; those warnings are not fatal).
RUN python -m compileall -q /usr/local/lib/python3.12/site-packages >/dev/null 2>&1; exit 0

LABEL org.opencontainers.image.title="matrix-sandbox-inspect" \
      matrix.inspect_ai.version="${INSPECT_AI_VERSION}"

USER 65534:65534
WORKDIR /tmp
