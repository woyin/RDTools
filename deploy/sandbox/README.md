# deploy/sandbox — 本地隔离执行沙箱验证

本目录**仅用于本地验证** RDTools 的 Docker 隔离执行路径（`backend-go/internal/execution` 的
`DockerSandboxRunner`），不联网、不收费、不接触真实业务仓库或真实用户数据。

## 文件

| 文件 | 用途 |
| --- | --- |
| `Dockerfile` | 基于本机已有 `node:22-bookworm-slim` 离线构建的桩镜像，不拉取外部资源 |
| `agent-cli` | 合成"编码 CLI"桩：读 stdin prompt、探测网络隔离、在工作区写 `generated.txt` |
| `verify-docker-sandbox.sh` | 一键验证：离线构建镜像 → 单元护栏 → 真实 runner 集成测试与可挂载性 → 隔离探测 → 商业 CLI 离线核实 |
| `../../backend-go/internal/execution/sandbox_docker_integration_test.go` | 构建标签 `sandboxdocker` 的独立集成测试，调用真实 docker 与真实 runner |

## 运行

```bash
deploy/sandbox/verify-docker-sandbox.sh
# 日志默认写入 /tmp/rdpcolima.log（可用 SANDBOX_LOG 覆盖）
```

## DOCKER_HOST / Colima 约定（本轮已修正）

- `DockerSandboxRunner` 启动 docker CLI 时仍使用精简环境（仅 PATH/HOME/GIT_*），但会**显式透传
  受信任的本地 `DOCKER_HOST`**：仅接受 `unix://` 绝对路径 socket（例如 colima 的
  `unix://$HOME/.colima/default/docker.sock`），并原样传给 docker 子进程。
- **拒绝不安全远程端点**：`tcp://`、`ssh://`、`http://`、`https://`、`fd://` 或相对 `unix://`
  路径都会在克隆/执行前报错，不会调用 docker；`DOCKER_CONTEXT` 不透传（context 解析依赖被清空的
  HOME，可能指向远程 daemon）。
- **禁止容器/参数注入**：镜像引用必须匹配普通镜像名正则，`--privileged`、`-v`、带空格/分号/
  换行的值会在启动 docker 前被拒绝；容器启动参数只包含固定护栏和 `req.Workspace:/workspace`，
  绝不挂载宿主 docker socket、不加 `--privileged`/`--cap-add`/`--pid=host`/`--mount`。

## 已实测结论（2026-12-25，本机 colima / Docker 29.5.2）

1. **隔离执行路径跑通**：宿主侧克隆临时合成 git 仓库（无远端、无真实业务提交）→ 容器内以
   `--network none --memory 2g --pids-limit 256 --user <宿主uid>:<宿主gid> --rm` 运行桩 CLI
   → 宿主侧抓取 staged diff / ChangedFiles / TargetTree。容器内 `uid=501`（非 root），
   网络探测返回 `NETWORK_BLOCKED`，克隆后 `origin` 已移除，diff 含桩生成的 `generated.txt`。
2. **DOCKER_HOST 透传**：集成测试不再使用 PATH shim，而是从当前 docker context 取本地
   `unix://` endpoint 写入 `DOCKER_HOST`，真实 runner 透传后成功连接 colima。
3. **工作目录可挂载性（区分宿主共享目录配置限制）**：`TestRealDockerWorkspaceMountability`
   用真实 docker 探测 `$HOME` 下目录可挂载；对 `$TMPDIR`（colima 默认不共享）若不可挂载，
   只记录为宿主共享目录配置限制（colima 默认仅共享 `$HOME`），**不修改宿主共享配置、不扩大
   挂载面**；runner 仍只挂载 `req.Workspace:/workspace`。生产上任务 workspace 需位于宿主共享目录下。
4. **已装商业 CLI 无法离线完成真实模型任务**：在空 HOME、断网（`sandbox-exec deny network*`）、
   无任何密钥下尝试真实 headless 任务：
   - `codex`：`Not logged in. Run codex login or set CODEX_API_KEY`
   - `claude`：`Not logged in · Please run /login`
   - `pi`：`No API key found for the selected model`
   - `opencode`：`Standalone server exited before reporting readiness`
   四者 `--version` 均可离线输出，但**版本号输出不等于真实模型任务成功**，不能作为离线可用证据。
   另：这四个二进制均为 macOS arm64（`Mach-O 64-bit executable arm64`），无法直接放入 Linux
   沙箱镜像；要放入需在镜像内安装其 Linux 发行版，并自带模型凭据/外网，与"无外网无密钥"约束冲突。
5. **无付费、无外发**：全程未设置任何 API key，容器 `--network none`，CLI 探测在
   `sandbox-exec` 断网下执行，仅使用临时合成仓库。
