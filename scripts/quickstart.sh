#!/usr/bin/env bash
# RDTools 本地一键快速体验（OSS03）。
#
# 一条命令在宿主机拉起整套 RDTools：
#   - 复用根目录 compose.yaml 架构，仅叠加 deploy/quickstart/compose.override.yaml
#     把后端端口绑定到 127.0.0.1 回环；
#   - 独立 Compose 项目 rdtools-quickstart，清理时只影响本项目；
#   - 首次启动生成随机安全凭据并写入仓库外权限 600 的文件，重复启动复用；
#   - 幂等写入合成演示数据（管理员 / 演示项目 / 合成工作项），不发起任何外发请求；
#   - 等待 /health/readiness 通过后返回，栈保持运行（供后续截图）。
set -euo pipefail
umask 077

repo_root="$(cd "$(dirname "$0")/.." && pwd)"
project="rdtools-quickstart"
override="$repo_root/deploy/quickstart/compose.override.yaml"

home_dir="${RDTOOLS_QUICKSTART_HOME:-$HOME/.config/rdtools-quickstart}"
env_file="$home_dir/quickstart.env"
mkdir -p "$home_dir"
chmod 700 "$home_dir" 2>/dev/null || true

random_hex() { openssl rand -hex 32; }
# 演示管理员口令需满足密码策略：至少一个大写字母与一个特殊字符。
random_password() { printf 'Aa1!%s' "$(openssl rand -hex 16)"; }

if [ ! -f "$env_file" ]; then
  port="${RDTOOLS_QUICKSTART_PORT:-8080}"
  cat > "$env_file" <<EOF
# RDTools quickstart 环境文件（自动生成，仓库外，权限 600，切勿入库）
COMPOSE_PROJECT_NAME=$project
POSTGRES_DB=rdtools
POSTGRES_USER=rdtools
POSTGRES_PASSWORD=$(random_hex)
RDTOOLS_JWT_SECRET=$(random_hex)
RDTOOLS_PORT=$port
RDTOOLS_IMAGE=rdtools-quickstart:local
# 合成演示管理员（首次启动创建，重复启动复用）
QUICKSTART_ADMIN_USERNAME=demo-admin
QUICKSTART_ADMIN_EMAIL=demo-admin@example.test
QUICKSTART_ADMIN_PASSWORD=$(random_password)
# 无外发：所有 AI provider 密钥留空
RDTOOLS_AI__OPENAI__API_KEY=
RDTOOLS_AI__ANTHROPIC__API_KEY=
RDTOOLS_AI__GOOGLE__API_KEY=
EOF
  chmod 600 "$env_file"
  echo "[quickstart] generated credentials file: $env_file"
else
  echo "[quickstart] reusing credentials file: $env_file"
fi

set -a
# shellcheck disable=SC1090
. "$env_file"
set +a

compose() {
  docker compose -p "$project" \
    -f "$repo_root/compose.yaml" \
    -f "$override" \
    --env-file "$env_file" \
    "$@"
}

base="http://127.0.0.1:${RDTOOLS_PORT:-8080}"

echo "[quickstart] building & starting stack (project=$project, port=${RDTOOLS_PORT:-8080})..."
compose up -d --build --remove-orphans --wait --wait-timeout "${RDTOOLS_QUICKSTART_WAIT_SECONDS:-600}"

ready=0
for _ in $(seq 1 180); do
  code="$(curl -sS --noproxy '*' --max-time 3 -o /dev/null -w '%{http_code}' "$base/health/readiness" 2>/dev/null || true)"
  if [ "$code" = "200" ]; then ready=1; break; fi
  sleep 1
done
if [ "$ready" != "1" ]; then
  echo "[quickstart] readiness failed on $base" >&2
  compose logs --no-color --tail 80 migrate backend >&2
  exit 1
fi

# --- 幂等合成管理员 ---
admin_out="$(printf '%s\n%s\n' "$QUICKSTART_ADMIN_PASSWORD" "$QUICKSTART_ADMIN_PASSWORD" | \
  compose exec -T backend rdtools-admin create-admin \
    --username "$QUICKSTART_ADMIN_USERNAME" \
    --email "$QUICKSTART_ADMIN_EMAIL" 2>&1 || true)"
if printf '%s' "$admin_out" | grep -q "Created administrator"; then
  echo "[quickstart] admin created: $QUICKSTART_ADMIN_USERNAME"
elif printf '%s' "$admin_out" | grep -q "already exists"; then
  echo "[quickstart] admin already exists: $QUICKSTART_ADMIN_USERNAME"
else
  echo "[quickstart] admin seed failed: $admin_out" >&2
  exit 1
fi

# --- 幂等合成演示数据（经 API）---
login_body="$(jq -n --arg u "$QUICKSTART_ADMIN_USERNAME" --arg p "$QUICKSTART_ADMIN_PASSWORD" '{username:$u, password:$p}')"
token="$(curl -sS --noproxy '*' -X POST "$base/api/v1/auth/login" \
  -H 'Content-Type: application/json' -d "$login_body" | jq -r '.access_token // empty')"
if [ -z "$token" ]; then
  echo "[quickstart] login failed for $QUICKSTART_ADMIN_USERNAME" >&2
  exit 1
fi
echo "[quickstart] login OK: $QUICKSTART_ADMIN_USERNAME"

auth_hdr="Authorization: Bearer $token"
projects="$(curl -sS --noproxy '*' "$base/api/v1/projects/" -H "$auth_hdr")"
demo_key="DEMO"
demo_name="演示项目（合成）"
if printf '%s' "$projects" | jq -e --arg k "$demo_key" '(if type=="array" then . else (.items // []) end) | any(.key==$k)' >/dev/null 2>&1; then
  echo "[quickstart] demo project exists: $demo_key"
else
  curl -sS --noproxy '*' -X POST "$base/api/v1/projects/" -H "$auth_hdr" \
    -H 'Content-Type: application/json' \
    -d "$(jq -n --arg n "$demo_name" --arg k "$demo_key" '{name:$n, key:$k, status:"planning"}')" >/dev/null
  echo "[quickstart] demo project created: $demo_key"
fi

# 取回演示项目 id，再幂等写入两条合成工作项
projects="$(curl -sS --noproxy '*' "$base/api/v1/projects/" -H "$auth_hdr")"
demo_id="$(printf '%s' "$projects" | jq -r --arg k "$demo_key" '(if type=="array" then . else (.items // []) end)[] | select(.key==$k) | .id' | head -n1)"
if [ -n "$demo_id" ] && [ "$demo_id" != "null" ]; then
  items="$(curl -sS --noproxy '*' "$base/api/v1/work-items/?project_id=$demo_id" -H "$auth_hdr")"
  seed_item() {
    local title="$1" type="$2" status="$3"
    if printf '%s' "$items" | jq -e --arg t "$title" '(if type=="array" then . else (.items // []) end) | any(.title==$t)' >/dev/null 2>&1; then
      echo "[quickstart] work item exists: $title"
    else
      curl -sS --noproxy '*' -X POST "$base/api/v1/work-items/" -H "$auth_hdr" \
        -H 'Content-Type: application/json' \
        -d "$(jq -n --arg t "$title" --arg ty "$type" --arg s "$status" --arg pid "$demo_id" \
              '{title:$t, type:$ty, status:$s, priority:"medium", project_id:$pid}')" >/dev/null
      echo "[quickstart] work item created: $title"
    fi
  }
  seed_item "合成需求：演示快速体验" story "in_progress"
  seed_item "合成缺陷：演示问题追踪" bug "needs_triage"
fi

cat <<EOF

[quickstart] READY
  URL:        $base
  Login user: $QUICKSTART_ADMIN_USERNAME
  Credentials file (mode 600, outside repo): $env_file
  Compose:    project=$project (isolated; stop with scripts/quickstart-stop.sh)
  Stack is left running for screenshots.
EOF
