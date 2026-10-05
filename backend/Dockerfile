FROM python:3.14-slim AS runtime

ARG GIT_COMMIT=unknown
ENV RDTOOLS_BUILD_COMMIT=$GIT_COMMIT

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN groupadd --system rdtools && useradd --system --gid rdtools --create-home rdtools
WORKDIR /app

COPY pyproject.toml alembic.ini ./
COPY alembic ./alembic
COPY app ./app
COPY mcp_server ./mcp_server
COPY scripts ./scripts
RUN pip install --upgrade pip && pip install .

COPY docker-entrypoint.sh /usr/local/bin/rdtools-entrypoint
RUN chmod 0555 /usr/local/bin/rdtools-entrypoint \
    && mkdir -p /app/uploads /app/code_agent_workspaces \
    && chown -R rdtools:rdtools /app

USER rdtools
EXPOSE 8000
ENTRYPOINT ["rdtools-entrypoint"]
