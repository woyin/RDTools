#!/bin/sh
set -eu

WEB_CONCURRENCY="${WEB_CONCURRENCY:-1}"
if [ "$WEB_CONCURRENCY" != "1" ]; then
  echo "ERROR: WEB_CONCURRENCY=$WEB_CONCURRENCY is not supported." >&2
  echo "Background execution currently runs inside the web process, so the" >&2
  echo "application must run exactly one web worker. Multiple workers cannot" >&2
  echo "share in-process timers and cannot resume tasks interrupted by a" >&2
  echo "process exit. Set WEB_CONCURRENCY=1 (or remove the variable)." >&2
  exit 1
fi

alembic upgrade head
exec uvicorn app.main:app \
  --host 0.0.0.0 \
  --port "${PORT:-8000}" \
  --workers "$WEB_CONCURRENCY" \
  --proxy-headers \
  --forwarded-allow-ips "${FORWARDED_ALLOW_IPS:-*}"
