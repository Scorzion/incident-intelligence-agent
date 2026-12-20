FROM ghcr.io/astral-sh/uv:0.11.32 AS uv
FROM python:3.12-slim-bookworm

COPY --from=uv /uv /usr/local/bin/uv
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates git \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY src ./src
RUN uv sync --locked --no-dev --no-editable \
    && mkdir /runs \
    && chown 10001:10001 /runs

USER 10001:10001
ENV PATH="/app/.venv/bin:${PATH}" AGENT_RUN_DIR=/runs
ENTRYPOINT ["agent"]
CMD ["--help"]
