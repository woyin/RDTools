# 本地离线沙箱镜像（用于验证 RDTools DockerSandboxRunner 真实执行路径）
# 基础镜像使用本机已有的 node:26-bookworm-slim，构建期不拉取任何外部资源。
FROM node:26-bookworm-slim@sha256:91800df00693b328158b9ed5ed77eb28d63afdba500fed37789eed57dc17e214

# 合成"编码 CLI"桩：不联网、不调用任何模型、不产生费用，仅用于证明隔离执行路径可跑通。
COPY agent-cli /usr/local/bin/agent-cli
RUN chmod 0755 /usr/local/bin/agent-cli

WORKDIR /workspace
