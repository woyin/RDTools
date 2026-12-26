#!/usr/bin/env bash
# 只停止并清理本地 quickstart 栈（独立 Compose 项目 rdtools-quickstart）。
# 不影响其他 Compose 项目；--purge 额外删除仓库外的凭据文件。
set -euo pipefail
repo_root="$(cd "$(dirname "$0")/.." && pwd)"
project="rdtools-quickstart"
home_dir="${RDTOOLS_QUICKSTART_HOME:-$HOME/.config/rdtools-quickstart}"
env_file="$home_dir/quickstart.env"

purge=0
[ "${1:-}" = "--purge" ] && purge=1

args=(-p "$project" -f "$repo_root/compose.yaml" -f "$repo_root/deploy/quickstart/compose.override.yaml")
if [ -f "$env_file" ]; then
  args+=(--env-file "$env_file")
fi
docker compose "${args[@]}" down -v --remove-orphans

if [ "$purge" = "1" ]; then
  rm -f "$env_file"
  echo "[quickstart] removed credentials file: $env_file"
fi
echo "[quickstart] stopped project: $project"
