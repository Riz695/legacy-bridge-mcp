# syntax=docker/dockerfile:1
FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
COPY legacy_systems ./legacy_systems
COPY config ./config
RUN uv sync --frozen --no-dev \
 && .venv/bin/legacy-bridge seed

FROM python:3.12-slim
RUN useradd --create-home --uid 10001 bridge
WORKDIR /app
COPY --from=build --chown=bridge:bridge /app /app
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
USER bridge
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --retries=5 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz').status==200 else 1)"
ENTRYPOINT ["legacy-bridge"]
CMD ["serve", "--transport", "http", "--host", "0.0.0.0", "--port", "8000"]
