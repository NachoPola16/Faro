# Build from this directory: docker build -t faro .
FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1

RUN pip install --no-cache-dir uv \
 && useradd --system --create-home --uid 10001 faro \
 && mkdir /data && chown faro /data

WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv sync --frozen --no-dev

USER faro
# The tokens file lives in a volume so tokens survive upgrades: create them with
#   docker compose exec faro /app/.venv/bin/python -m aggregator.tokens_cli add NAME
ENV FARO_HOST=0.0.0.0 \
    FARO_PORT=8300 \
    FARO_TOKENS_FILE=/data/tokens.json
VOLUME /data
EXPOSE 8300

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD ["/app/.venv/bin/python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8300/healthz', timeout=4).status == 200 else 1)"]

CMD ["/app/.venv/bin/python", "-m", "aggregator"]
