# 2026-11-20 指标与原生 provider 整合

状态：原生 provider 已验证；metrics 已实现，完整 API 测试等待并行草稿模块编译恢复。根部署未切换。未提交、未推送。

## 原生 provider

原 aicomplete/provider.go 引用 ai，不能由 ai 反向导入。已将真实 Anthropic/Google 实现迁移到 internal/ai/native_provider.go，共享 ai.NewClient 负责选择协议。aicomplete.NewClient 保留薄包装，现有调用点兼容。

- Anthropic：/messages、x-api-key、anthropic-version、独立 system、文本 content 和 usage。
- Google：/models/{model}:generateContent、header API key、systemInstruction、assistant 转 model、JSON 模式 responseMimeType、thought 排除、usageMetadata。
- ChatText 不强制 JSON；ChatCompletion 遇 max_tokens/MAX_TOKENS 返回截断错误。
- 原生 provider 不跟随重定向，响应最大 1MiB，配置超时和 context 取消保留。
- config.Load 在 production 禁止 stub；真实客户端在任何 stub 配置下均拒绝请求，不发真实 HTTP。

`go test ./internal/ai ./internal/aicomplete -race -count=1 -v` 退出0，日志 `/tmp/full-go-shared-providers.log`。保留原8个本地真实HTTP场景，新增共享入口4个协议/模式组合及截断/重定向测试。

`go test ./internal/config ./internal/ai ./internal/aicomplete -count=1 -v` 退出0，日志 `/tmp/full-go-metrics-provider-config.log`。真实厂商 live 调用未实跑。

## metrics

GET /metrics 已注册主mux，前端静态托管保留该路径。RDTOOLS_OBSERVABILITY__METRICS_ENABLED 默认 true；关闭返回404和原文 Metrics collection is disabled。开启返回 Prometheus text 0.0.4 content-type。

保留参考12类默认指标的 HELP/TYPE 及 process_uptime_seconds；真实请求记录计数、4xx/5xx计数、duration histogram 和 active connections。未产生观测的 DB/AI 指标只输出元数据，不虚构样本。HTTP 包装器转发 Flush 并保留 Unwrap，兼容 MCP legacy SSE 与 ResponseController。

新增 TestPrometheusEndpoint 和 TestMetricsWriterFlush。完整 API 验证目前被其他分区 workitem_extras_generate.go 缺失 extraTriageOptions/extraIntakePayloads/extraDecompositionPayload/extraTriagePayload 和不存在的 ai.Error.HTTPStatus 字段阻断，日志 `/tmp/full-go-prometheus.log`。已通知 Main 交对应owner，不修改其独占文件。不得将未执行的指标测试报告为通过。

## 候选部署

Dockerfile/compose 与四二进制、./static、server readiness、artifact 持久卷已对齐；worker/scheduler/MCP 禁用仅适用API的镜像HTTP探针。CI 候选独立保存在 docs/ops/full-go/ci.candidate.yaml，默认工作流未变。最终根切换与容器构建仍等三路AI/事项工作完成及 Main 验收。
