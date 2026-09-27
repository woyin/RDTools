# Versioned base for coding-agent containers. Extend this image with the
# approved ACP CLI and pin that CLI to the version deployed by the project.
FROM python:3.14.7-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN apt-get update \
    && apt-get install --yes --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 1000 coder \
    && useradd --uid 1000 --gid coder --create-home --shell /usr/sbin/nologin coder

WORKDIR /workspace
USER 1000:1000
