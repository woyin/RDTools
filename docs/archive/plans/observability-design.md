# 开发过程观测点设计方案

> 归档于 2026-09-30：保留原始设计和历史证据，不作为当前实施指令或功能现状。当前范围与任务见[有效计划](../../plans/2026-09-28-jira-replacement/README.md)。

## 背景

RDTools 已具备基础观测能力：
- **结构化日志**：correlation ID、request context、JSON 格式
- **Prometheus 指标**：HTTP 请求、DB 查询、AI 调用、错误追踪
- **研发洞察**：backlog/in-progress/done 计数、验证失败、发布风险
- **缺陷分析**：指标、趋势、分布
- **审计日志**：操作追踪
- **工时记录**：时间追踪

但缺少**面向开发流程的效率和质量观测**，这正是 AI 时代研发工具的核心能力。

---

## 观测点设计原则

### 1. 三层观测模型

```
┌─────────────────────────────────────────────────┐
│  L3: 业务洞察层 (Business Insights)              │
│  - DORA 指标、团队健康度、交付预测                │
├─────────────────────────────────────────────────┤
│  L2: 流程效率层 (Process Efficiency)             │
│  - Cycle Time、Lead Time、瓶颈检测               │
├─────────────────────────────────────────────────┤
│  L1: 系统健康层 (System Health)                  │
│  - 请求延迟、错误率、资源使用率                    │
└─────────────────────────────────────────────────┘
```

### 2. 观测点分类

| 类型 | 说明 | 示例 |
|------|------|------|
| **Event** | 离散事件 | 工作项状态变更、代码提交、部署 |
| **Metric** | 可聚合数值 | Cycle Time、缺陷密度 |
| **Snapshot** | 时间点快照 | Sprint burndown、团队负载 |
| **Derived** | 计算指标 | DORA 四指标、趋势分析 |

---

## 核心观测点清单

### L1: 系统健康层（已部分实现）

#### 1.1 API 性能观测点 ✅ 已有
- 请求延迟分布（P50/P95/P99）
- 错误率（按状态码、端点）
- 请求/响应大小

#### 1.2 数据库观测点 ✅ 已有
- 慢查询计数
- 查询延迟分布

#### 1.3 AI 服务观测点 ✅ 已有
- 调用次数、成功率
- Token 消耗
- 延迟分布

#### 1.4 新增：缓存命中率
```python
# backend/app/core/observability/metrics.py
self.cache_hits_total = Counter(
    "cache_hits_total",
    "Total cache hits",
    labelnames=("cache_name",)
)
self.cache_misses_total = Counter(
    "cache_misses_total",
    "Total cache misses",
    labelnames=("cache_name",)
)
```

---

### L2: 流程效率层（核心新增）

#### 2.1 Cycle Time（周期时间）

**定义**：工作项从 `in_progress` 到 `done` 的时间

**数据源**：`work_items` 状态变更历史 + `audit_logs`

**实现方案**：

```python
# backend/app/models/work_item_metric.py
class WorkItemMetric(Base):
    """工作项效率指标"""
    __tablename__ = "work_item_metrics"
    
    id = Column(Integer, primary_key=True)
    work_item_id = Column(Integer, ForeignKey("work_items.id"))
    metric_type = Column(String(50))  # cycle_time, lead_time, wait_time
    value_seconds = Column(Integer)   # 毫秒精度
    started_at = Column(DateTime)
    completed_at = Column(DateTime)
    created_at = Column(DateTime, default=datetime.utcnow)

# backend/app/metrics/cycle_time.py
class CycleTimeCalculator:
    """计算工作项周期时间"""
    
    async def calculate(self, work_item_id: int, db: AsyncSession) -> int:
        """
        从 audit_logs 提取状态变更，计算 in_progress -> done 时长
        排除周末和非工作时间（可配置）
        """
        logs = await db.execute(
            select(AuditLog)
            .where(AuditLog.entity_type == "work_item")
            .where(AuditLog.entity_id == str(work_item_id))
            .where(AuditLog.field == "status")
            .order_by(AuditLog.created_at)
        )
        
        in_progress_time = None
        total_cycle_time = 0
        
        for log in logs.scalars():
            if log.new_value == "in_progress" and in_progress_time is None:
                in_progress_time = log.created_at
            elif log.new_value == "done" and in_progress_time:
                duration = (log.created_at - in_progress_time).total_seconds()
                total_cycle_time += int(duration * 1000)  # 毫秒
                in_progress_time = None
        
        return total_cycle_time
```

**观测点 API**：

```python
# backend/app/metrics/router.py
@router.get("/work-items/{work_item_id}/cycle-time")
async def get_cycle_time(work_item_id: int):
    """获取单个工作项的周期时间"""
    pass

@router.get("/projects/{project_id}/cycle-time-stats")
async def get_cycle_time_stats(
    project_id: int,
    days: int = 30,
    group_by: str = "status"  # status, type, assignee
):
    """
    获取项目周期时间统计
    返回：P50, P75, P90, P95, avg, trend
    """
    pass
```

**前端可视化**：

```tsx
// frontend/src/components/metrics/CycleTimeChart.tsx
export function CycleTimeChart({ projectId }: { projectId: number }) {
  const { data } = useQuery({
    queryKey: ['cycle-time-stats', projectId],
    queryFn: () => metricsApi.getCycleTimeStats(projectId)
  });
  
  return (
    <Card>
      <CardHeader>
        <CardTitle>Cycle Time 趋势</CardTitle>
        <div className="text-sm text-muted-foreground">
          P50: {data?.p50}h | P95: {data?.p95}h
        </div>
      </CardHeader>
      <CardContent>
        <LineChart data={data?.daily}>
          <XAxis dataKey="date" />
          <YAxis label="小时" />
          <Line dataKey="p50" stroke="#3b82f6" name="P50" />
          <Line dataKey="p95" stroke="#ef4444" name="P95" />
        </LineChart>
      </CardContent>
    </Card>
  );
}
```

#### 2.2 Lead Time（交付前置时间）

**定义**：工作项从 `created` 到 `done` 的总时间

**实现**：类似 Cycle Time，但起点是 `created_at`

```python
@router.get("/projects/{project_id}/lead-time-stats")
async def get_lead_time_stats(project_id: int, days: int = 30):
    """
    返回：
    - avg_lead_time: 平均交付时间
    - lead_time_trend: 每日趋势
    - breakdown_by_type: 按类型分解
    """
    pass
```

#### 2.3 Throughput（吞吐量）

**定义**：单位时间内完成的工作项数量

```python
@router.get("/projects/{project_id}/throughput")
async def get_throughput(
    project_id: int,
    period: str = "week"  # day, week, sprint
):
    """
    返回：
    - current_period: 当前周期完成数
    - previous_period: 上一周期完成数
    - trend: 趋势百分比
    - daily_breakdown: 每日明细
    """
    pass
```

#### 2.4 WIP（在制品）限制监控

**定义**：监控各状态的工作项数量，识别瓶颈

```python
@router.get("/projects/{project_id}/wip-status")
async def get_wip_status(project_id: int):
    """
    返回各状态的工作项数量：
    {
      "needs_triage": 5,
      "ready": 12,
      "in_progress": 8,
      "in_review": 3,
      "done": 45
    }
    
    并标记超过 WIP 限制的状态（可配置）
    """
    pass
```

#### 2.5 瓶颈检测

```python
@router.get("/projects/{project_id}/bottlenecks")
async def detect_bottlenecks(project_id: int):
    """
    识别流程瓶颈：
    - 长时间停留在某状态的工作项
    - 状态间转换时间异常
    - 工作项堆积的状态
    
    返回：
    {
      "bottlenecks": [
        {
          "status": "in_review",
          "count": 15,
          "avg_wait_time": "3.5 days",
          "oldest_item": { "id": 123, "title": "...", "waiting_days": 7 }
        }
      ]
    }
    """
    pass
```

---

### L3: 业务洞察层（高级分析）

#### 3.1 DORA 四指标

**定义**：DevOps Research and Assessment 指标

1. **Deployment Frequency（部署频率）**
   - 数据源：`releases` 表
   - 计算：过去 30 天的发布次数

2. **Lead Time for Changes（变更前置时间）**
   - 数据源：`work_items` + `git_commits`
   - 计算：代码提交到部署的时间

3. **Change Failure Rate（变更失败率）**
   - 数据源：`releases` + `defects`
   - 计算：导致缺陷的发布占比

4. **Time to Restore Service（服务恢复时间）**
   - 数据源：`defects` (severity=critical) + `resolutions`
   - 计算：严重缺陷从发现到修复的时间

```python
# backend/app/metrics/dora.py
class DORAMetricsCalculator:
    """DORA 指标计算器"""
    
    async def calculate(self, project_id: int, days: int = 90) -> DORAMetrics:
        deployment_frequency = await self._calc_deployment_frequency(project_id, days)
        lead_time = await self._calc_lead_time(project_id, days)
        change_failure_rate = await self._calc_change_failure_rate(project_id, days)
        mttr = await self._calc_mttr(project_id, days)
        
        return DORAMetrics(
            deployment_frequency=deployment_frequency,
            lead_time_for_changes=lead_time,
            change_failure_rate=change_failure_rate,
            time_to_restore=mttr,
            performance_level=self._classify_performance(deployment_frequency, lead_time, change_failure_rate, mttr)
        )
    
    def _classify_performance(self, df, lt, cfr, mttr) -> str:
        """根据 DORA 基准分类：elite, high, medium, low"""
        # Elite: DF>1/day, LT<1h, CFR<5%, MTTR<1h
        # High: DF 1/week-1/month, LT 1d-1w, CFR 5-15%, MTTR 1d-1w
        pass
```

**API**：

```python
@router.get("/projects/{project_id}/dora")
async def get_dora_metrics(project_id: int, days: int = 90):
    """
    返回 DORA 四指标 + 性能等级
    {
      "deployment_frequency": { "value": 12, "unit": "per_month", "trend": "+20%" },
      "lead_time_for_changes": { "value": 2.5, "unit": "days", "trend": "-10%" },
      "change_failure_rate": { "value": 8, "unit": "percent", "trend": "-5%" },
      "time_to_restore": { "value": 4, "unit": "hours", "trend": "-15%" },
      "performance_level": "high"
    }
    """
    pass
```

#### 3.2 Sprint 效率观测

```python
@router.get("/sprints/{sprint_id}/velocity")
async def get_sprint_velocity(sprint_id: int):
    """
    Sprint 速度分析：
    - planned_points: 计划故事点
    - completed_points: 完成故事点
    - completion_rate: 完成率
    - burndown: 每日燃尽数据
    - scope_changes: 范围变更记录
    """
    pass

@router.get("/projects/{project_id}/velocity-trend")
async def get_velocity_trend(project_id: int, sprints: int = 6):
    """
    过去 N 个 Sprint 的速度趋势
    用于预测未来 Sprint 容量
    """
    pass
```

#### 3.3 团队健康度

```python
@router.get("/teams/{team_id}/health")
async def get_team_health(team_id: int):
    """
    团队健康度指标：
    {
      "workload_balance": 0.85,  // 工作负载均衡度（0-1）
      "avg_work_items_per_member": 4.2,
      "members_with_overload": 2,  // 超过平均 150% 的成员数
      "members_with_underload": 1, // 低于平均 50% 的成员数
      "collaboration_index": 0.7,  // 协作指数（多人参与的工作项占比）
      "review_participation": {    // 代码审查参与度
        "user1": 12,
        "user2": 8,
        "user3": 15
      }
    }
    """
    pass
```

#### 3.4 质量趋势

```python
@router.get("/projects/{project_id}/quality-trends")
async def get_quality_trends(project_id: int, days: int = 90):
    """
    质量趋势分析：
    {
      "defect_density": {           // 缺陷密度（缺陷数/千行代码）
        "current": 2.3,
        "trend": "-15%",
        "benchmark": 3.0
      },
      "defect_escape_rate": {       // 缺陷逃逸率（生产环境发现的缺陷占比）
        "current": 12,
        "trend": "-8%",
        "target": 10
      },
      "test_coverage_trend": {      // 测试覆盖率趋势
        "current": 78,
        "trend": "+5%"
      },
      "code_review_speed": {        // 代码审查速度
        "avg_hours": 4.2,
        "trend": "-20%"
      }
    }
    """
    pass
```

---

## 实时事件流

### 设计目标

提供实时的开发活动流，让团队看到"谁在什么时间做了什么"。

### 技术方案

**后端**：Server-Sent Events (SSE)

```python
# backend/app/events/router.py
from fastapi.responses import StreamingResponse

@router.get("/projects/{project_id}/events/stream")
async def stream_events(project_id: int):
    """
    SSE 事件流
    事件类型：
    - work_item.updated
    - work_item.status_changed
    - comment.created
    - code.committed
    - deployment.started
    - deployment.completed
    """
    async def event_generator():
        while True:
            # 从 Redis Pub/Sub 或数据库轮询获取新事件
            events = await get_new_events(project_id)
            for event in events:
                yield f"data: {event.json()}\n\n"
            await asyncio.sleep(1)
    
    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream"
    )
```

**前端**：

```tsx
// frontend/src/hooks/useEventStream.ts
export function useEventStream(projectId: number) {
  const [events, setEvents] = useState<Event[]>([]);
  
  useEffect(() => {
    const eventSource = new EventSource(
      `/api/projects/${projectId}/events/stream`
    );
    
    eventSource.onmessage = (event) => {
      const data = JSON.parse(event.data);
      setEvents(prev => [data, ...prev].slice(0, 100)); // 保留最近 100 条
    };
    
    return () => eventSource.close();
  }, [projectId]);
  
  return events;
}

// frontend/src/components/ActivityFeed.tsx
export function ActivityFeed({ projectId }: { projectId: number }) {
  const events = useEventStream(projectId);
  
  return (
    <Card>
      <CardHeader>
        <CardTitle>实时活动</CardTitle>
      </CardHeader>
      <CardContent>
        <div className="space-y-2">
          {events.map(event => (
            <ActivityItem key={event.id} event={event} />
          ))}
        </div>
      </CardContent>
    </Card>
  );
}
```

---

## AI 辅助观测

### 1. 异常检测

```python
# backend/app/ai/anomaly_detection.py
class AnomalyDetector:
    """使用 AI 检测开发流程异常"""
    
    async def detect(self, project_id: int) -> list[Anomaly]:
        """
        检测异常：
        - Cycle time 突然增加
        - 缺陷密度异常升高
        - 团队负载不均衡
        - Sprint 进度落后
        """
        metrics = await self._collect_metrics(project_id)
        
        prompt = f"""
        分析以下开发指标，识别异常模式：
        
        {json.dumps(metrics, indent=2)}
        
        请识别：
        1. 哪些指标异常（超出历史范围 2 个标准差）
        2. 可能的原因
        3. 建议的行动
        
        以 JSON 格式返回。
        """
        
        response = await self.llm.complete(prompt)
        return self._parse_anomalies(response)
```

### 2. 预测分析

```python
@router.get("/projects/{project_id}/predictions")
async def get_predictions(project_id: int):
    """
    AI 预测：
    {
      "sprint_completion_probability": 0.75,  // 当前 Sprint 完成概率
      "estimated_completion_date": "2026-07-15",  // 预计完成日期
      "risk_factors": [
        "Cycle time 上升趋势",
        "2 个关键工作项被阻塞"
      ],
      "recommendations": [
        "增加 code review 资源",
        "重新评估 Sprint 范围"
      ]
    }
    """
    pass
```

---

## 实施路线图

### Phase 1: 基础指标（2-3 周）
- [ ] Cycle Time 计算和统计
- [ ] Lead Time 计算和统计
- [ ] Throughput 统计
- [ ] WIP 状态监控
- [ ] 基础 API 和前端图表

### Phase 2: 高级分析（2-3 周）
- [ ] DORA 四指标
- [ ] Sprint 速度和燃尽图
- [ ] 团队健康度
- [ ] 质量趋势分析

### Phase 3: 实时和 AI（2-3 周）
- [ ] SSE 事件流
- [ ] 实时活动 Feed
- [ ] AI 异常检测
- [ ] AI 预测分析

### Phase 4: 集成和优化（1-2 周）
- [ ] Git 集成（代码审查指标）
- [ ] CI/CD 集成（部署指标）
- [ ] 性能优化和缓存
- [ ] 告警和通知

---

## 技术架构

### 数据流

```
工作项变更 → AuditLog → MetricsCalculator → MetricsStore
                                                ↓
                                          PostgreSQL
                                                ↓
                                    Metrics API → Frontend Charts
```

### 存储策略

| 数据类型 | 存储 | 保留期 |
|---------|------|--------|
| 原始事件 | audit_logs | 永久 |
| 聚合指标 | work_item_metrics | 1 年 |
| 日/周/月统计 | metrics_daily/weekly/monthly | 3 年 |
| 缓存 | Redis | 1 小时 |

### 性能考虑

1. **异步计算**：指标计算在后台任务中进行，不阻塞主流程
2. **物化视图**：使用 PostgreSQL 物化视图预聚合常用查询
3. **缓存**：热门指标使用 Redis 缓存
4. **增量更新**：只计算变化的部分，避免全量重算

---

## 总结

本方案在现有观测能力基础上，增加了：

1. **流程效率观测**：Cycle Time、Lead Time、Throughput、WIP
2. **业务洞察**：DORA 指标、Sprint 效率、团队健康度
3. **实时可见性**：SSE 事件流、活动 Feed
4. **AI 增强**：异常检测、预测分析

这些观测点将帮助团队：
- 识别流程瓶颈，持续改进
- 基于数据做决策，而非直觉
- 提前发现问题，主动干预
- 量化改进效果，形成正循环
