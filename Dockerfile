# syntax=docker/dockerfile:1

# One deployable image: the Vite build is served by the API process, so the
# compose stack no longer needs a separate nginx frontend container.
FROM node:24-alpine AS frontend
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
ARG GIT_COMMIT=unknown
RUN printf '{"commit":"%s"}\n' "$GIT_COMMIT" > public/version.json && npm run build

FROM python:3.14-slim AS runtime

ARG GIT_COMMIT=unknown
ENV RDTOOLS_BUILD_COMMIT=$GIT_COMMIT

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN groupadd --system rdtools && useradd --system --gid rdtools --create-home rdtools
WORKDIR /app

COPY backend/pyproject.toml backend/uv.lock backend/alembic.ini ./
COPY backend/alembic ./alembic
COPY backend/app ./app
COPY backend/mcp_server ./mcp_server
COPY backend/scripts ./scripts
# Install the exact versions CI tested: the committed lockfile pins every
# dependency, so a new upstream release cannot change the image between builds.
RUN pip install --upgrade pip uv \
    && uv export --frozen --no-dev --no-emit-project --output-file /tmp/requirements.txt \
    && pip install -r /tmp/requirements.txt \
    && pip install --no-deps . \
    && pip uninstall -y uv \
    && rm -f /tmp/requirements.txt

COPY --from=frontend /frontend/dist ./static
COPY backend/docker-entrypoint.sh /usr/local/bin/rdtools-entrypoint
RUN chmod 0555 /usr/local/bin/rdtools-entrypoint \
    && mkdir -p /app/uploads /app/code_agent_workspaces \
    && chown -R rdtools:rdtools /app

USER rdtools
EXPOSE 8000
ENTRYPOINT ["rdtools-entrypoint"]
