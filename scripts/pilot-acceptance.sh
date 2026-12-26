#!/usr/bin/env bash
# B6 试点合成验收（RDTools）
#
# 用法：
#   scripts/pilot-acceptance.sh                 # 离线模式（默认，绝不外发）
#   scripts/pilot-acceptance.sh --mode offline  # 同上
#   PILOT_ACCEPTANCE_ALLOW_REAL_PROVIDER=1 \
#     RDTOOLS_AI__OPENAI__API_BASE=... RDTOOLS_AI__OPENAI__API_KEY=... RDTOOLS_AI__OPENAI__MODEL=... \
#     scripts/pilot-acceptance.sh --mode real-provider
#
# 模式说明：
#   offline（默认）  只连本机回环 httptest stub 提供方；脚本会清空任何真实
#                    提供方变量，不发起任何外网请求，不产生费用。
#   real-provider    显式 opt-in：必须 PILOT_ACCEPTANCE_ALLOW_REAL_PROVIDER=1 且
#                    提供 RDTOOLS_AI__OPENAI__API_BASE/_API_KEY/_MODEL；会对真实
#                    提供方发起 1 次报告草稿调用（可能产生费用）。
#
# 数据边界：只使用本轮隔离 PostgreSQL 临时库（RDTOOLS_TEST_DATABASE_URL，必须
# 回环地址），写入固定合成数据集，不读取任何真实用户/团队/仓库数据；结果落盘
# 到 PILOT_ACCEPTANCE_REPORT（默认 /tmp/pilot-acceptance-report.json），日志
# 落盘到 PILOT_ACCEPTANCE_LOG（默认 /tmp/pilot-acceptance-<mode>.log）并脱敏。
set -euo pipefail

mode="${PILOT_ACCEPTANCE_MODE:-offline}"
while [ $# -gt 0 ]; do
  case "$1" in
    --mode)
      [ $# -ge 2 ] || { echo "pilot-acceptance: --mode needs a value" >&2; exit 2; }
      mode="$2"; shift 2 ;;
    --mode=*)
      mode="${1#--mode=}"; shift ;;
    -h|--help)
      sed -n '2,24p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *)
      echo "pilot-acceptance: unknown argument: $1" >&2; exit 2 ;;
  esac
done

case "$mode" in
  offline|real-provider) ;;
  *) echo "pilot-acceptance: mode must be offline or real-provider (got '$mode')" >&2; exit 2 ;;
esac

cd "$(dirname "$0")/../backend-go"

# 临时库：优先使用调用方已导出的变量；未设置时尝试本轮 /tmp/rdp.env。
if [ -z "${RDTOOLS_TEST_DATABASE_URL:-}" ] && [ -f /tmp/rdp.env ]; then
  set -a
  # shellcheck disable=SC1091
  . /tmp/rdp.env
  set +a
fi
if [ -z "${RDTOOLS_TEST_DATABASE_URL:-}" ]; then
  echo "pilot-acceptance: RDTOOLS_TEST_DATABASE_URL is required (本轮临时库；未设置且 /tmp/rdp.env 不存在)" >&2
  exit 2
fi

db_host="$(printf '%s' "$RDTOOLS_TEST_DATABASE_URL" | sed -E 's#^[a-zA-Z0-9+.-]+://([^@]*@)?([^/:?]+).*#\2#')"
case "$db_host" in
  127.0.0.1|localhost|::1|"[::1]") ;;
  *)
    echo "pilot-acceptance: refusing non-loopback database host '$db_host' (只允许本轮回环临时库)" >&2
    exit 2 ;;
esac

log_path="${PILOT_ACCEPTANCE_LOG:-/tmp/pilot-acceptance-$mode.log}"
report_path="${PILOT_ACCEPTANCE_REPORT:-/tmp/pilot-acceptance-report.json}"
export PILOT_ACCEPTANCE_MODE="$mode"
export PILOT_ACCEPTANCE_REPORT="$report_path"

if [ "$mode" = "offline" ]; then
  # 默认不外发：清空任何真实提供方/别名变量，确保只用回环 stub。
  unset RDTOOLS_AI__OPENAI__API_BASE RDTOOLS_AI__OPENAI__API_KEY RDTOOLS_AI__OPENAI__MODEL \
        RDTOOLS_AI__PROVIDERS__OPENAI__API_BASE RDTOOLS_AI__PROVIDERS__OPENAI__API_KEY RDTOOLS_AI__PROVIDERS__OPENAI__MODEL \
        CPA_BASE_URL CPA_API_KEY CPA_MODELS RDTOOLS_AI__CPA_ENV_ENABLED \
        RDTOOLS_AI__PRICING RDTOOLS_CONFIG__DOTENV_PATH || true
  unset PILOT_ACCEPTANCE_ALLOW_REAL_PROVIDER || true
else
  if [ "${PILOT_ACCEPTANCE_ALLOW_REAL_PROVIDER:-}" != "1" ]; then
    echo "pilot-acceptance: real-provider 需显式 opt-in：PILOT_ACCEPTANCE_ALLOW_REAL_PROVIDER=1（会发起真实付费调用）" >&2
    exit 2
  fi
  for var in RDTOOLS_AI__OPENAI__API_BASE RDTOOLS_AI__OPENAI__API_KEY RDTOOLS_AI__OPENAI__MODEL; do
    if [ -z "${!var:-}" ]; then
      echo "pilot-acceptance: real-provider 缺少环境变量 $var" >&2
      exit 2
    fi
  done
  echo "pilot-acceptance: real-provider 模式已启用，将对配置的真实提供方发起 1 次报告草稿调用（可能产生费用）。" >&2
fi

rm -f "$report_path"
status=0
set +e
go test ./internal/api -run '^TestPilotAcceptancePG$' -count=1 -v 2>&1 \
  | sed -E 's#(postgres(ql)?://[^:/@]+):[^@]*@#\1:<redacted>@#g; s#(api[_-]?key|apikey|authorization)([^a-zA-Z0-9]{1,4})[A-Za-z0-9._-]{8,}#\1\2<redacted>#Ig' \
  | tee "$log_path"
status=${PIPESTATUS[0]}
set -e

if [ "$status" -ne 0 ]; then
  echo "pilot-acceptance: FAILED (mode=$mode, log=$log_path)" >&2
  exit "$status"
fi
if [ ! -s "$report_path" ]; then
  echo "pilot-acceptance: test passed but report file missing: $report_path" >&2
  exit 1
fi
echo "pilot-acceptance: PASS (mode=$mode, log=$log_path, report=$report_path)"
