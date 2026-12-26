#!/usr/bin/env bash
# RDTools 试点本地运行态冒烟（真实 cmd/server 监听 + 临时独立库 + 本地回环测试 provider）
#
# 流程：
#   1. 在 /tmp/rdp.env 提供的本机回环 PostgreSQL 上创建一个全新临时数据库
#      （rdp_smoke_<8hex>），迁移到 head；
#   2. 启动真实 cmd/server 的 api 与 worker 角色，api 监听 127.0.0.1 随机端口；
#   3. 只用合成数据与本地回环测试 provider，经 HTTP 验证：
#        /health/readiness、/api/v1/ai/status、
#        试点指标（pr-metrics / ai-governance metrics / pilot-report / team-baseline /
#        flow metrics）与报告接口（pilot 草稿 → worker 生成 → 复核 → 发布、
#        management 报告）；
#   4. 结束时只关闭自己启动的 api/worker，并删除自己创建的 rdp_smoke_* 数据库；
#      共享数据库（rdtools_test、rdtools_drill_src 等）保持不动。
#
# 安全边界：
#   - 不读取项目 .env：子进程用 env -i 清空环境并设置 RDTOOLS_DOTENV_DISABLED=1；
#   - 清空所有真实模型提供方变量，只配置本脚本启动的 127.0.0.1 回环 OpenAI 兼容
#     stub provider（合成回答），不发起任何外部网络请求、不产生费用；
#   - 数据库必须位于回环地址，且只操作本脚本创建的 rdp_smoke_* 库。
#
# 用法：
#   set -a; . /tmp/rdp.env; set +a; unset RDTOOLS_DATABASE__URL
#   scripts/pilot-local-smoke.sh
#
# 环境变量：PILOT_LOCAL_SMOKE_LOG（默认 /tmp/pilot-local-smoke.log）
#           PILOT_LOCAL_SMOKE_REPORT（默认 /tmp/pilot-local-smoke-report.json）
set -euo pipefail

# 所有本脚本产生的日志/报告/临时文件均仅属主可读（避免合成令牌落入全局可读文件）。
umask 077

log_path="${PILOT_LOCAL_SMOKE_LOG:-/tmp/pilot-local-smoke.log}"
report_path="${PILOT_LOCAL_SMOKE_REPORT:-/tmp/pilot-local-smoke-report.json}"
mkdir -p "$(dirname "$log_path")" "$(dirname "$report_path")"
: > "$log_path"
chmod 600 "$log_path" 2>/dev/null || true
exec > >(tee -a "$log_path") 2>&1

repo_root="$(cd "$(dirname "$0")/.." && pwd)"
backend="$repo_root/backend-go"
helper="$repo_root/scripts/pilot-local-smoke-db.go"

api_pid=""
worker_pid=""
stub_pid=""
tmpdir=""
smoke_db=""
smoke_dsn=""
base_dsn=""
port=""
stub_port=""
base=""
token=""
project_id=""
draft_id=""
task_id=""
results=""

fail() { echo "FAIL: $*"; exit 1; }
pass() { echo "PASS $1"; if [ -n "$results" ]; then printf '%s\tpass\n' "$1" >> "$results"; fi; }
record_fail() { if [ -n "$results" ]; then printf '%s\tfail\n' "$1" >> "$results"; fi; }
# 响应体可能含临时 access_token；回显到日志前先脱敏。
redact() { sed -E 's/("(access_token|refresh_token|token|password|api_key|secret)"[[:space:]]*:[[:space:]]*")[^"]*"/\1<redacted>"/g'; }

stop_services() {
  local pid
  for pid in "$worker_pid" "$api_pid" "$stub_pid"; do
    if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
      kill "$pid" 2>/dev/null || true
      for _ in $(seq 1 60); do kill -0 "$pid" 2>/dev/null || break; sleep 0.1; done
      kill -9 "$pid" 2>/dev/null || true
      wait "$pid" 2>/dev/null || true
    fi
  done
  worker_pid=""
  api_pid=""
  stub_pid=""
}

write_report() { # $1 = pass|fail
  [ -n "$tmpdir" ] && [ -f "$tmpdir/checks.tsv" ] || return 0
  jq -Rn '[inputs | split("\t") | {check: .[0], result: .[1]}]' < "$tmpdir/checks.tsv" > "$tmpdir/checks.json" 2>/dev/null || return 0
  jq -n --arg ok "$1" --arg db "$smoke_db" --arg base_url "$base" --arg project_id "$project_id" --arg draft_id "$draft_id" --argjson checks "$(cat "$tmpdir/checks.json")" '{
    mode: "local-stub",
    ok: ($ok == "pass"),
    provider: "local loopback stub provider (OpenAI-compatible, 127.0.0.1 only)",
    external_calls: 0,
    database: $db,
    base_url: $base_url,
    project_id: $project_id,
    report_draft_id: $draft_id,
    checks: $checks
  }' > "$report_path" 2>/dev/null || true
  chmod 600 "$report_path" 2>/dev/null || true
}

cleanup() {
  local rc=$?
  set +e
  write_report "$([ "$rc" -eq 0 ] && echo pass || echo fail)"
  if [ -n "$tmpdir" ] && [ -d "$tmpdir" ]; then
    cat "$tmpdir/api.log" "$tmpdir/worker.log" "$tmpdir/stub.log" > /tmp/pilot-local-smoke-server.log 2>/dev/null
    chmod 600 /tmp/pilot-local-smoke-server.log 2>/dev/null || true
  fi
  stop_services >/dev/null 2>&1
  if [ -n "$smoke_db" ] && [ -n "$base_dsn" ]; then
    if ! (cd "$backend" && env -i PATH="$PATH" HOME="$HOME" TMPDIR="${TMPDIR:-/tmp}" RDTOOLS_TEST_DATABASE_URL="$base_dsn" go run "$helper" drop --name "$smoke_db" >/dev/null 2>&1); then
      echo "WARN: 临时库 $smoke_db 未能删除（共享数据库未改动）"
    fi
  fi
  if [ -n "$tmpdir" ] && [ -d "$tmpdir" ]; then rm -rf "$tmpdir"; fi
  exit "$rc"
}
trap cleanup EXIT

echo "== RDTools 试点本地运行态冒烟 =="
echo "时间: $(date -u +%Y-%m-%dT%H:%M:%SZ)"

# 本轮临时回环库：未导出时尝试 /tmp/rdp.env。
# 不以 set -a 导出整份 env 文件，只把需要的回环测试 DSN 传给 helper 的环境；
# 其余源自 rdp.env 的凭据变量全部从环境中清除，避免被子进程继承。
if [ -z "${RDTOOLS_TEST_DATABASE_URL:-}" ] && [ -f /tmp/rdp.env ]; then
  # shellcheck disable=SC1091
  . /tmp/rdp.env
  export RDTOOLS_TEST_DATABASE_URL
fi
unset RDPDB_SRC_PG_URL RDPDB_RESTORE_PG_URL RDPDB_REDIS_URL \
      RDPDB_PG_SRC_PASSWORD RDPDB_PG_RESTORE_PASSWORD RDPDB_REDIS_PASSWORD \
      RDTOOLS_DATABASE__URL RDTOOLS_TEST_REDIS_URL RDTOOLS_EVENTS__REDIS_URL \
      E2E_DATABASE_URL E2E_REDIS_URL || true
if [ -z "${RDTOOLS_TEST_DATABASE_URL:-}" ]; then
  echo "FAIL: 缺少 RDTOOLS_TEST_DATABASE_URL（本轮临时库；/tmp/rdp.env 不存在或未设置）"
  exit 2
fi
base_dsn="$RDTOOLS_TEST_DATABASE_URL"
db_host="$(printf '%s' "$base_dsn" | sed -E 's#^[a-zA-Z0-9+.-]+://([^@]*@)?([^/:?]+).*#\2#')"
case "$db_host" in
  127.0.0.1|localhost|::1|"[::1]") ;;
  *) echo "FAIL: 数据库主机非回环 '$db_host'（只允许本轮回环临时库）"; exit 2 ;;
esac
echo "基础回环库: host=${db_host}（只读取其连接信息用于创建独立临时库）"

admin_user="smoke-admin"
admin_pw="Smoke-Passw0rd-2025"
jwt="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
port="$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1]); s.close()')"
base="http://127.0.0.1:$port"
tmpdir="$(mktemp -d /tmp/pilot-local-smoke.XXXXXX)"
results="$tmpdir/checks.tsv"
: > "$results"

request() { # method path [body] -> 设置全局 code 并写入 $tmpdir/resp.json
  local method="$1" path="$2" body="${3:-}"
  local -a args=(-sS --noproxy '*' --max-time 30 -o "$tmpdir/resp.json" -w '%{http_code}' -X "$method" -H 'Content-Type: application/json')
  if [ -n "$token" ]; then
    # 令牌经 0600 配置文件传入，避免出现在 curl 进程 argv。
    ( umask 077; printf 'header = "Authorization: Bearer %s"\n' "$token" > "$tmpdir/curl-auth.cfg" )
    args+=(-K "$tmpdir/curl-auth.cfg")
  fi
  if [ -n "$body" ]; then
    # 请求体可能含合成口令，经 0600 文件传入，避免出现在 argv。
    ( umask 077; printf '%s' "$body" > "$tmpdir/req.body" )
    args+=(--data-binary "@$tmpdir/req.body")
  fi
  code="$(curl "${args[@]}" "$base$path" 2>/dev/null || true)"
}

expect() { # label want method path [body]
  local label="$1" want="$2"; shift 2
  request "$@"
  if [ "$code" != "$want" ]; then
    echo "响应($code): $(head -c 600 "$tmpdir/resp.json" 2>/dev/null | redact)"
    record_fail "$label"
    fail "$label (HTTP ${code}，期望 ${want})"
  fi
  pass "$label (HTTP $code)"
}

check_jq() { # label filter
  if jq -e "$2" "$tmpdir/resp.json" >/dev/null 2>&1; then
    pass "$1"
  else
    echo "响应: $(head -c 800 "$tmpdir/resp.json" 2>/dev/null | redact)"
    record_fail "$1"
    fail "$1"
  fi
}

# 从真实源码提取 ai-governance 项目路径前缀（避免在脚本里硬编码）。
ag_prefix="$(sed -n 's/.*HandleFunc("GET \([^"]*\){project_id}\/team-baseline".*/\1/p' "$backend/internal/api/ai_governance.go" | head -1)"
case "$ag_prefix" in
  /api/v1/*) ;;
  *) fail "无法从 ai_governance.go 提取 ai-governance 项目路径前缀" ;;
esac
echo "ai-governance 项目路径前缀: $ag_prefix"

echo "-- 构建 cmd/server / cmd/migrate / cmd/admin"
(cd "$backend" && go build -o "$tmpdir/server" ./cmd/server && go build -o "$tmpdir/migrate" ./cmd/migrate && go build -o "$tmpdir/admin" ./cmd/admin)
pass "go build cmd/server + cmd/migrate + cmd/admin"

echo "-- 创建临时独立库"
create_json="$(cd "$backend" && env -i PATH="$PATH" HOME="$HOME" TMPDIR="${TMPDIR:-/tmp}" RDTOOLS_TEST_DATABASE_URL="$base_dsn" go run "$helper" create)"
smoke_db="$(printf '%s' "$create_json" | jq -r .name)"
smoke_dsn="$(printf '%s' "$create_json" | jq -r .dsn)"
case "$smoke_db" in rdp_smoke_*) ;; *) fail "临时库名异常: $smoke_db" ;; esac
echo "临时库: ${smoke_db}（结束时仅删除该库）"
pass "创建独立临时库 $smoke_db"

echo "-- 迁移临时库到 head"
migrate_out="$(RDTOOLS_DATABASE__URL="$smoke_dsn" RDTOOLS_DOTENV_DISABLED=1 "$tmpdir/migrate" up --schema public)"
printf '%s\n' "$migrate_out"
if printf '%s' "$migrate_out" | jq -e '.heads | length == 1' >/dev/null 2>&1; then
  pass "迁移到唯一 head"
else
  fail "迁移 head 异常"
fi

echo "-- 创建本地合成管理员（仅临时库）"
printf '%s\n%s\n' "$admin_pw" "$admin_pw" | RDTOOLS_DATABASE__URL="$smoke_dsn" RDTOOLS_DOTENV_DISABLED=1 "$tmpdir/admin" create-admin --username "$admin_user" --email "smoke-admin@example.test"
pass "创建合成管理员 $admin_user"

# 本地回环测试 provider（OpenAI 兼容 stub）：只监听 127.0.0.1，不发起任何外部请求。
stub_port="$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1]); s.close()')"
cat > "$tmpdir/stub_provider.py" <<'PYSTUB'
import json, sys
from http.server import BaseHTTPRequestHandler, HTTPServer

NARRATIVE = json.dumps({
    "summary": "试点本地冒烟：合并 PR 数 {{metrics.pilot.metrics.merged_pr_count}}，成本状态 {{metrics.finops.cost_status}}",
    "highlights": [],
    "risks": [],
    "next_steps": [],
}, ensure_ascii=False)

class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        sys.stdout.write("stub %s\n" % (fmt % args))
        sys.stdout.flush()
    def _send(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        if self.path == "/healthz":
            self._send(200, {"ok": True})
            return
        self._send(404, {"error": "not found"})
    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        sys.stdout.write("hit %s %d\n" % (self.path, len(raw)))
        sys.stdout.flush()
        if self.path != "/v1/chat/completions":
            self._send(404, {"error": "not found"})
            return
        self._send(200, {
            "id": "pilot-local-smoke-stub",
            "choices": [{"message": {"role": "assistant", "content": NARRATIVE}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 8, "completion_tokens": 3, "total_tokens": 11},
        })

if __name__ == "__main__":
    HTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
PYSTUB
python3 "$tmpdir/stub_provider.py" "$stub_port" > "$tmpdir/stub.log" 2>&1 &
stub_pid=$!
stub_ready=0
for _ in $(seq 1 50); do
  code="$(curl -sS --noproxy '*' --max-time 2 -o /dev/null -w '%{http_code}' "http://127.0.0.1:$stub_port/healthz" 2>/dev/null || true)"
  if [ "$code" = "200" ]; then stub_ready=1; break; fi
  if ! kill -0 "$stub_pid" 2>/dev/null; then cat "$tmpdir/stub.log"; fail "本地 stub provider 提前退出"; fi
  sleep 0.2
done
if [ "$stub_ready" != "1" ]; then cat "$tmpdir/stub.log"; fail "本地回环 stub provider 未就绪"; fi
pass "本地回环 stub provider 已启动 (127.0.0.1:$stub_port)"

# 子进程环境：env -i 清空宿主变量（不读取项目 .env、不携带真实凭据），只指向本地回环 stub provider。
run_env=(
  PATH="$PATH" HOME="$HOME" TMPDIR="${TMPDIR:-/tmp}"
  RDTOOLS_DOTENV_DISABLED=1
  RDTOOLS_APP__ENVIRONMENT=test
  RDTOOLS_DATABASE__URL="$smoke_dsn"
  RDTOOLS_LISTEN_ADDR="127.0.0.1:$port"
  RDTOOLS_AUTH__JWT_SECRET="$jwt"
  RDTOOLS_AUTH__ALLOW_REGISTRATION=false
  RDTOOLS_AI__OPENAI__API_BASE="http://127.0.0.1:$stub_port/v1"
  RDTOOLS_AI__OPENAI__API_KEY="smoke-local-stub-key"
  RDTOOLS_AI__OPENAI__MODEL=gpt-4o-mini
  RDTOOLS_OBSERVABILITY__HEALTH_CHECK_DB=true
  RDTOOLS_DELIVERY__ARTIFACT_STORAGE_ROOT="$tmpdir/artifacts"
  RDTOOLS_CODE_AGENT__WORKSPACE_ROOT="$tmpdir/workspaces"
)

echo "-- 启动真实 cmd/server api (127.0.0.1:$port)"
env -i "${run_env[@]}" "$tmpdir/server" api > "$tmpdir/api.log" 2>&1 &
api_pid=$!

ready=0
for _ in $(seq 1 120); do
  code="$(curl -sS --noproxy '*' --max-time 3 -o "$tmpdir/ready.json" -w '%{http_code}' "$base/health/readiness" 2>/dev/null || true)"
  if [ "$code" = "200" ]; then ready=1; break; fi
  if ! kill -0 "$api_pid" 2>/dev/null; then
    echo "api 日志:"; cat "$tmpdir/api.log"
    fail "api 进程提前退出"
  fi
  sleep 0.5
done
if [ "$ready" != "1" ]; then
  echo "api 日志:"; cat "$tmpdir/api.log"
  fail "readiness 在 60s 内未就绪"
fi

echo "-- 启动真实 cmd/server worker"
env -i "${run_env[@]}" "$tmpdir/server" worker > "$tmpdir/worker.log" 2>&1 &
worker_pid=$!

# 1) /health/readiness
cp "$tmpdir/ready.json" "$tmpdir/resp.json"
check_jq "readiness: status=ok、database/queue ok、redis 未配置（不依赖共享 Redis）" '.status=="ok" and .components.database.ok==true and .components.queue.ok==true and .components.redis.configured==false'

# 2) /api/v1/ai/status
expect "GET /api/v1/ai/status" 200 GET /api/v1/ai/status
if jq -e --arg host "127.0.0.1:$stub_port" '.configured==true and .stub_responses==false and .provider=="openai" and .pricing_known==true and .pricing_source=="catalog" and .api_host==$host and .budget_policy.token_budget_available==true and .budget_policy.usd_budget_requires_known_pricing==false' "$tmpdir/resp.json" >/dev/null 2>&1; then
  pass "ai/status: 仅本地回环测试 provider（api_host=127.0.0.1:${stub_port}）、价格目录已知、预算策略字段完整"
else
  echo "响应: $(head -c 800 "$tmpdir/resp.json" | redact)"
  record_fail "ai/status 字段"
  fail "ai/status 字段不符合预期"
fi

# 3) 登录（合成管理员）
login_body="$(SMOKE_ADMIN_PW="$admin_pw" jq -n --arg u "$admin_user" '{username:$u, password:$ENV.SMOKE_ADMIN_PW}')"
expect "POST /api/v1/auth/login" 200 POST /api/v1/auth/login "$login_body"
token="$(jq -r .access_token "$tmpdir/resp.json")"
[ -n "$token" ] && [ "$token" != "null" ] || fail "登录未返回 access_token"
pass "登录获得访问令牌"

# 4) 合成项目
project_body="$(jq -n '{name:"试点本地冒烟项目", key:"SMOKE", status:"planning"}')"
expect "POST /api/v1/projects/（合成项目）" 201 POST /api/v1/projects/ "$project_body"
project_id="$(jq -r .id "$tmpdir/resp.json")"
[ -n "$project_id" ] && [ "$project_id" != "null" ] || fail "项目创建未返回 id"
echo "合成项目 id: $project_id"
pass "合成项目已创建"

# 5) 合成工作项
item_body="$(jq -n --arg pid "$project_id" '{title:"冒烟-合成需求", type:"story", status:"in_progress", priority:"medium", project_id:$pid}')"
expect "POST /api/v1/work-items/（合成需求）" 201 POST /api/v1/work-items/ "$item_body"
item_id="$(jq -r .id "$tmpdir/resp.json")"
bug_body="$(jq -n --arg pid "$project_id" '{title:"冒烟-合成缺陷", type:"bug", status:"needs_triage", priority:"medium", project_id:$pid}')"
expect "POST /api/v1/work-items/（合成缺陷）" 201 POST /api/v1/work-items/ "$bug_body"
pass "合成工作项已创建 (item=$item_id)"

# 6) 合成 PR 指标（基线 T-50..T-46 + 试点 T-22..T-18，共 10 条 merged）
python3 - "$tmpdir/prs.jsonl" <<'PY'
import datetime, json, sys
now = datetime.datetime.now(datetime.timezone.utc)
today = now.replace(hour=0, minute=0, second=0, microsecond=0)
rows = []
num = 900
baseline = [(4, True, 0), (4, False, 0), (5, True, 10), (6, False, 10), (8, False, 0)]
pilot = [(5, True, 20), (5, True, 0), (6, False, 10), (7, True, 0), (9, False, 0)]
for idx, (hours, ai, rework) in enumerate(baseline):
    merged = today - datetime.timedelta(days=50 - idx)
    opened = merged - datetime.timedelta(hours=hours)
    num += 1
    rows.append({"repository_name": "pilot-local-smoke-synthetic", "pr_number": num, "state": "merged",
                 "opened_at": opened.strftime("%Y-%m-%dT%H:%M:%SZ"), "merged_at": merged.strftime("%Y-%m-%dT%H:%M:%SZ"),
                 "lines_changed": 100, "rework_lines_14d": rework, "ai_assisted": ai})
for idx, (hours, ai, rework) in enumerate(pilot):
    merged = today - datetime.timedelta(days=22 - idx)
    opened = merged - datetime.timedelta(hours=hours)
    num += 1
    rows.append({"repository_name": "pilot-local-smoke-synthetic", "pr_number": num, "state": "merged",
                 "opened_at": opened.strftime("%Y-%m-%dT%H:%M:%SZ"), "merged_at": merged.strftime("%Y-%m-%dT%H:%M:%SZ"),
                 "lines_changed": 100, "rework_lines_14d": rework, "ai_assisted": ai})
with open(sys.argv[1], "w", encoding="utf-8") as handle:
    for row in rows:
        handle.write(json.dumps(row, ensure_ascii=False) + "\n")
PY
while IFS= read -r pr_body; do
  request POST "${ag_prefix}$project_id/pr-metrics" "$pr_body"
  if [ "$code" != "200" ]; then
    echo "响应($code): $(head -c 500 "$tmpdir/resp.json" | redact)"
    record_fail "POST pr-metrics"
    fail "写入合成 PR 指标失败 (HTTP $code)"
  fi
done < "$tmpdir/prs.jsonl"
pass "写入 10 条合成 PR 指标（回环临时库）"

expect "GET ai-governance pr-metrics" 200 GET "${ag_prefix}$project_id/pr-metrics"
check_jq "pr-metrics 返回 10 条合成记录" 'type=="array" and length==10'

# 7) 试点指标
expect "GET ai-governance metrics?days=60" 200 GET "${ag_prefix}$project_id/metrics?days=60"
if jq -e --arg pid "$project_id" '.project_id==$pid and .window_days==60 and .merged_pr_count==10 and .total_lines_changed==1000' "$tmpdir/resp.json" >/dev/null 2>&1; then
  pass "ai-governance metrics: project_id/window_days/merged_pr_count=10/total_lines_changed=1000"
else
  echo "响应: $(head -c 800 "$tmpdir/resp.json" | redact)"
  record_fail "ai-governance metrics 数值"
  fail "ai-governance metrics 数值不符合合成数据"
fi

expect "GET ai-governance pilot-report?days=60" 200 GET "${ag_prefix}$project_id/pilot-report?days=60"
if jq -e --arg pid "$project_id" '.project_id==$pid and .window_days==60 and .metrics.merged_pr_count==10 and (.recommendation|length>0) and (.finops|type=="object")' "$tmpdir/resp.json" >/dev/null 2>&1; then
  pass "pilot-report: 含 metrics(merged_pr_count=10)、finops 与 recommendation"
else
  echo "响应: $(head -c 800 "$tmpdir/resp.json" 2>/dev/null || head -c 800 "$tmpdir/resp.json" | redact)"
  record_fail "pilot-report 结构"
  fail "pilot-report 结构不符合预期"
fi

pilot_date="$(python3 -c 'import datetime; print((datetime.datetime.now(datetime.timezone.utc)-datetime.timedelta(days=30)).strftime("%Y-%m-%d"))')"
expect "GET ai-governance team-baseline（等长基线/试点窗口）" 200 GET "${ag_prefix}$project_id/team-baseline?pilot_date=$pilot_date&days=30"
check_jq "team-baseline: 观测性证据、不允许因果断言" '.evidence_type=="observational" and .causal_claim_allowed==false and (.windows.baseline.complete|type=="boolean")'

expect "GET flow metrics cycle-time" 200 GET "/api/v1/metrics/projects/$project_id/cycle-time?days=60"
check_jq "cycle-time 返回对象" 'type=="object"'
expect "GET flow metrics throughput" 200 GET "/api/v1/metrics/projects/$project_id/throughput?days=60&period=week"
check_jq "throughput 返回对象" 'type=="object"'

# 8) 报告接口：pilot 草稿 → worker 生成 → 复核 → 发布
enqueue_body="$(jq -n --arg pid "$project_id" '{project_id:$pid, report_type:"pilot"}')"
expect "POST /api/v1/ai/project-reports/drafts（pilot 草稿入队）" 202 POST /api/v1/ai/project-reports/drafts "$enqueue_body"
task_id="$(jq -r .task_id "$tmpdir/resp.json")"
[ -n "$task_id" ] && [ "$task_id" != "null" ] || fail "报告草稿入队未返回 task_id"
echo "报告任务 task_id: $task_id"

draft_id=""
for _ in $(seq 1 120); do
  request GET "/api/v1/ai/project-reports/drafts/tasks/$task_id?project_id=$project_id"
  if [ "$code" != "200" ]; then
    echo "响应($code): $(head -c 500 "$tmpdir/resp.json" | redact)"
    fail "查询报告任务失败 (HTTP $code)"
  fi
  st="$(jq -r .status "$tmpdir/resp.json")"
  if [ "$st" = "succeeded" ]; then
    draft_id="$(jq -r .draft_id "$tmpdir/resp.json")"
    break
  fi
  if [ "$st" = "failed" ] || [ "$st" = "cancelled" ]; then
    echo "响应: $(cat "$tmpdir/resp.json" | redact)"
    echo "worker 日志:"; tail -40 "$tmpdir/worker.log"
    record_fail "pilot 报告草稿生成"
    fail "报告草稿任务终态=$st"
  fi
  sleep 1
done
[ -n "$draft_id" ] && [ "$draft_id" != "null" ] || fail "报告草稿任务 120s 内未成功"
pass "worker 生成 pilot 报告草稿 (draft_id=$draft_id)"

expect "GET 报告草稿列表" 200 GET "/api/v1/ai/project-reports/drafts?project_id=$project_id"
if jq -e --arg d "$draft_id" 'type=="array" and any(.[]; .id==$d)' "$tmpdir/resp.json" >/dev/null 2>&1; then
  pass "报告草稿列表包含新草稿"
else
  echo "响应: $(head -c 800 "$tmpdir/resp.json" | redact)"
  record_fail "报告草稿列表包含新草稿"
  fail "报告草稿列表未包含 $draft_id"
fi

review_body="$(jq -n '{expected_revision:1, summary:"试点本地冒烟复核摘要"}')"
expect "PUT 报告草稿复核" 200 PUT "/api/v1/ai/project-reports/drafts/$draft_id" "$review_body"
revision="$(jq -r .revision "$tmpdir/resp.json")"
[ -n "$revision" ] && [ "$revision" != "null" ] || fail "复核未返回 revision"

decision_body="$(jq -n --argjson rev "$revision" '{expected_revision:$rev, decision:"accept", operation_id:"pilot-local-smoke-1"}')"
expect "POST 报告草稿 decision（发布）" 200 POST "/api/v1/ai/project-reports/drafts/$draft_id/decision" "$decision_body"

date_from="$(python3 -c 'import datetime; print((datetime.datetime.now(datetime.timezone.utc)-datetime.timedelta(days=60)).strftime("%Y-%m-%d"))')"
date_to="$(python3 -c 'import datetime; print(datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d"))')"
expect "GET management 报告" 200 GET "/api/v1/reports/projects/$project_id/management?date_from=$date_from&date_to=$date_to"
check_jq "management 报告返回非空对象" 'type=="object" and (keys|length)>0'

# 9) 本地 stub 实际处理请求且无外部提供方主机
stub_hits="$(grep -c '^hit ' "$tmpdir/stub.log" 2>/dev/null || true)"
if [ "${stub_hits:-0}" -ge 1 ]; then
  pass "本地回环 stub provider 实际处理 ${stub_hits} 次报告草稿请求（无外部调用）"
else
  record_fail "本地 stub provider 调用计数"
  fail "本地 stub provider 未收到任何请求"
fi
if grep -Eiq 'api\.openai\.com|anthropic\.com|generativelanguage\.googleapis\.com|openrouter\.ai' "$tmpdir/api.log" "$tmpdir/worker.log"; then
  record_fail "无外部模型提供方主机"
  fail "api/worker 日志出现外部模型提供方主机"
fi
pass "api/worker 日志无外部模型提供方主机（仅本地 stub）"

# 10) 清理自己启动的监听服务并验证端口关闭
stop_services
if curl -sS --noproxy '*' --max-time 2 -o /dev/null "$base/healthz" 2>/dev/null; then
  record_fail "监听已关闭"
  fail "停止后 127.0.0.1:$port 仍在监听"
fi
pass "已停止 api/worker，127.0.0.1:$port 不再监听"

echo "== 全部检查通过 =="
echo "报告: $report_path"
echo "日志: $log_path"
