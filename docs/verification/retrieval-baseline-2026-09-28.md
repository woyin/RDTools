# 检索召回合成基线（2026-09-28）

该基线提供离线、可重复的检索行为证据；数据集是合成数据，不代表真实业务问题的质量验收。

在 `backend/` 下执行：

```bash
uv run --frozen python -m evals.retrieval.runner
uv run --frozen pytest tests/test_retrieval_benchmark.py tests/test_search_api.py tests/test_search_service.py tests/test_context_bundle.py -q
```

基准使用隔离的内存 SQLite，不读取应用数据库，也不调用模型或 embedding 服务。Hybrid 模式强制走“embedding 不可用”的现有关键词候选回退，因此它用于比较回退行为，不能代表语义检索效果。完整机器报告保存在 [retrieval-baseline-2026-09-28.json](retrieval-baseline-2026-09-28.json)，固定数据集在 [retrieval_v1.json](/Users/woyin/Development/RDTools/backend/evals/datasets/retrieval/retrieval_v1.json)，运行器在 [runner.py](/Users/woyin/Development/RDTools/backend/evals/retrieval/runner.py)。

语料有 7 条资料、2 个项目；5 条查询覆盖中文同义表达、仅正文命中、版本化 Wiki、无结果和跨项目评论隔离。连续两次运行的功能指标一致：

| 指标 | keyword | hybrid（embedding 回退） |
|---|---:|---:|
| mean recall@k | 0.75 | 0.75 |
| 中文同义表达 recall@k | 0.00 | 0.00 |
| 正文命中 recall@k | 1.00 | 1.00 |
| 版本化 Wiki recall@k | 1.00 | 1.00 |
| 来源身份正确率 | 1.00 | 1.00 |
| 来源版本覆盖率 | 1.00 | 1.00 |
| 跨项目泄露 | 0 | 0 |
| 无结果准确率 | 1.00 | 1.00 |

单次内存 SQLite 运行的 search-call 延迟为 keyword P50/P95 **6.751/11.962 ms**、hybrid 回退 **3.812/5.802 ms**；这些数字只用于证明脚本记录了延迟，不作为生产性能结论。搜索 API 现在返回来源版本：WorkItem revision、Wiki 最新版本号，其他来源使用内容 SHA-256。评论搜索曾忽略 project_id 并跨项目召回；该路径现已按项目实体范围过滤，并有服务和 API 回归测试。

本次暂不决定建设持久向量索引。只有在取得经授权和脱敏的真实查询/资料版本标注后，若关键词候选与 embedding 排序仍出现可复现的 recall 缺口，或实际语料延迟超过约定 SLO，才进入索引设计评审。当前真实查询与真实语料样本缺失，因此 T25 的业务质量验收仍待外部样本。
