#!/usr/bin/env bash
# deploy/sandbox/verify-docker-sandbox.sh
# 验证 RDTools Docker 沙箱隔离执行路径（受信任本地 Docker socket/Colima 的
# DOCKER_HOST 透传、工作目录可挂载性、容器注入/远程端点拒绝、隔离与 diff）。
# 约束：仅本地；无外网；无密钥；非特权；仅使用临时合成 git 仓库；不产生真实业务提交；
# 不修改宿主共享目录配置，不扩大挂载面。
set -u

REPO_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
SANDBOX_DIR="$REPO_ROOT/deploy/sandbox"
IMAGE="${SANDBOX_TEST_IMAGE:-rdtools-sandbox-stub:local}"
LOG="${SANDBOX_LOG:-/tmp/rdpcolima.log}"
: > "$LOG"

log() { echo "$*" | tee -a "$LOG"; }

log "== 1) 离线构建本地沙箱镜像 ($IMAGE) =="
if docker build --network=none -t "$IMAGE" "$SANDBOX_DIR" >>"$LOG" 2>&1; then
  log "镜像构建: OK"
else
  log "镜像构建: FAIL"; exit 1
fi

log "== 2) 单元护栏测试（DOCKER_HOST 透传/远程拒绝/镜像注入拒绝/不挂 docker.sock）=="
if (cd "$REPO_ROOT/backend-go" && unset RDTOOLS_DATABASE__URL && \
    go test ./internal/execution -run 'TestDockerSandbox|TestSandboxSelection|TestCodeAgentCLIDockerSelectionWiring' -count=1 -v) >>"$LOG" 2>&1; then
  log "单元护栏: PASS"
else
  log "单元护栏: FAIL"; exit 1
fi

log "== 3) 真实 Docker 沙箱执行路径与工作目录可挂载性（Go 集成测试）=="
if (cd "$REPO_ROOT/backend-go" && unset RDTOOLS_DATABASE__URL && SANDBOX_TEST_IMAGE="$IMAGE" \
    go test -tags sandboxdocker -run 'TestRealDocker(SandboxExecutionPath|WorkspaceMountability)' -count=1 -v ./internal/execution) >>"$LOG" 2>&1; then
  log "隔离执行路径 + 可挂载性: PASS（克隆合成仓库→--network none 容器运行→diff 抓取）"
else
  log "隔离执行路径 + 可挂载性: FAIL"; exit 1
fi

log "== 4) 直接探测宿主共享目录限制（只读探测，不改挂载配置、不扩大挂载面）=="
ws_in="$(mktemp -d "${HOME}/.rdtools-sandbox-probe-XXXXXX")"
probe_out="$(echo probe | docker run --rm --network none --memory 2g --pids-limit 256 \
  --user "$(id -u):$(id -g)" -v "$ws_in:/workspace" -w /workspace "$IMAGE" /usr/local/bin/agent-cli 2>&1)"
rm -rf "$ws_in"
log "$probe_out"
if echo "$probe_out" | grep -q NETWORK_BLOCKED && echo "$probe_out" | grep -q "uid=$(id -u) "; then
  log "网络隔离+非 root: OK"
else
  log "网络隔离+非 root: FAIL"; exit 1
fi

ws_out="$(mktemp -d)"
marker="$ws_out/.mount-probe"
docker run --rm --network none --user "$(id -u):$(id -g)" \
  -v "$ws_out:/workspace" -w /workspace "$IMAGE" \
  /bin/sh -c 'echo ok > /workspace/.mount-probe' >>"$LOG" 2>&1 || true
if [ -f "$marker" ]; then
  log "宿主共享目录: 已包含 $(dirname "$ws_out")（该目录可直接作为 workspace）"
else
  log "宿主共享目录限制: $(dirname "$ws_out") 不在 Docker VM 共享目录内（colima 默认只共享 \$HOME）；workspace 必须位于共享目录下，不通过扩大挂载面绕过"
fi
rm -rf "$ws_out"

log "== 5) 已装商业 CLI 离线能力核实（空 HOME、断网、无密钥）=="
# 注意：版本号输出 ≠ 真实模型任务；下面同时做一次真实 headless 任务尝试。
for spec in \
  "codex|codex --version|codex exec --skip-git-repo-check write-hello" \
  "claude|claude --version|claude -p write-hello --dangerously-skip-permissions" \
  "pi|pi --version|pi -p write-hello" \
  "opencode|opencode --version|opencode run write-hello"; do
  name="${spec%%|*}"; rest="${spec#*|}"; ver="${rest%%|*}"; task="${rest#*|}"
  h="$(mktemp -d)"
  ver_out="$(env -i PATH="$PATH" HOME="$h" TMPDIR="$h" \
    sandbox-exec -p '(version 1)(allow default)(deny network*)' \
    timeout 15 sh -c "$ver" 2>&1 | head -1)"
  task_out="$(env -i PATH="$PATH" HOME="$h" TMPDIR="$h" \
    sandbox-exec -p '(version 1)(allow default)(deny network*)' \
    timeout 25 sh -c "$task" 2>&1 | tail -3 | tr '\n' ' ')"
  rm -rf "$h"
  log "$name: version=[$ver_out]"
  log "$name: offline-task=[$task_out]"
done

log "== 完成 =="
