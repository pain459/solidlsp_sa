# syntax=docker/dockerfile:1
# solidlsp server: a containerizable, scalable web service wrapping the solidlsp
# LSP framework (warm session pool, bounded concurrency, idle-TTL eviction,
# Prometheus metrics, bearer-token auth).
#
# Runtime-free by default: the bundled mSL language server is pure Python, so the
# base image needs nothing beyond CPython. Language servers requiring external
# runtimes (node, JDK, .NET, ...) must be provisioned into the image - see
# docs/server.md ("Language runtimes").

FROM python:3.13-slim

# no pip cache, no pyc write, unbuffered logs for container observability
ENV PIP_NO_CACHE_DIR=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# install the package with the server extras (fastapi, uvicorn, prometheus-client)
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install ".[server]"

# run as non-root; workspaces are mounted read-only at runtime
RUN useradd --create-home --uid 10001 server
USER server

ENV SOLIDLSPLS_HOST=0.0.0.0 \
    SOLIDLSPLS_PORT=8080

EXPOSE 8080

# liveness/readiness probe target (unauthenticated by design)
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=4)" || exit 1

CMD ["python", "-m", "solidlsp_server"]