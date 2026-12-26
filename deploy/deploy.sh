#!/bin/sh
# Deploys an image with the root compose.yaml: migrate, restart, wait for readiness.
#
#   RDTOOLS_IMAGE_TAG=sha-abc1234 deploy/deploy.sh --env-file /etc/rdtools/production.env
#
# The env file holds what compose.yaml requires (JWT_SECRET, POSTGRES_PASSWORD,
# RDTOOLS_PORT, ...). Optional inputs:
#   GHCR_USER, GHCR_TOKEN   log in to GHCR to pull the private image
#   RDTOOLS_DEPLOY_PULL=0   use an image already loaded locally instead of pulling
#   RDTOOLS_IMAGE           the image to run; defaults to ghcr.io/woyin/rdtools-oss:<tag>
#   RDTOOLS_BUILD_COMMIT    the commit /health/version must report after the restart
# The script exits non-zero and prints the service logs when the stack does not
# become ready, so a failed deployment never looks successful.
set -eu

usage() {
  echo "usage: RDTOOLS_IMAGE_TAG=<tag> deploy/deploy.sh --env-file <file>" >&2
  exit 2
}

env_file=
while [ $# -gt 0 ]; do
  case "$1" in
    --env-file) [ $# -ge 2 ] || usage; env_file="$2"; shift 2 ;;
    *) usage ;;
  esac
done
[ -n "$env_file" ] || usage
[ -f "$env_file" ] || { echo "env file not found: $env_file" >&2; exit 2; }
[ -n "${RDTOOLS_IMAGE:-}${RDTOOLS_IMAGE_TAG:-}" ] || { echo "set RDTOOLS_IMAGE_TAG or RDTOOLS_IMAGE" >&2; exit 2; }

cd "$(dirname "$0")/.."
compose() { docker compose --env-file "$env_file" "$@"; }
port="${RDTOOLS_PORT:-8080}"

if [ -n "${GHCR_USER:-}" ] && [ -n "${GHCR_TOKEN:-}" ]; then
  printf '%s' "$GHCR_TOKEN" | docker login ghcr.io -u "$GHCR_USER" --password-stdin
fi

if [ "${RDTOOLS_DEPLOY_PULL:-1}" = "1" ]; then
  compose pull --quiet
fi

# migrate runs first and must complete; the services behind it wait for it and
# for the backend healthcheck that the image defines.
compose up -d --remove-orphans --wait --wait-timeout "${RDTOOLS_DEPLOY_WAIT_SECONDS:-180}"

base="http://127.0.0.1:${port}"
if ! curl -fsS --max-time 10 "$base/health/readiness" > /dev/null; then
  echo "readiness probe failed on $base" >&2
  compose logs --no-color --tail 60 migrate backend >&2
  exit 1
fi

if [ -n "${RDTOOLS_BUILD_COMMIT:-}" ]; then
  reported="$(curl -fsS --max-time 10 "$base/health/version" | sed -n 's/.*"commit":"\([^"]*\)".*/\1/p')"
  if [ "$reported" != "$RDTOOLS_BUILD_COMMIT" ]; then
    echo "running commit $reported, expected $RDTOOLS_BUILD_COMMIT" >&2
    exit 1
  fi
fi

echo "ready: ${RDTOOLS_IMAGE:-ghcr.io/woyin/rdtools-oss:${RDTOOLS_IMAGE_TAG:-latest}} on $base"
