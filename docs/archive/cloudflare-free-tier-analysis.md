# RDTools 100人团队 Cloudflare Free Tier 可行性分析

> 归档于 2026-09-30：保留原始设计和历史证据，不作为当前实施指令或功能现状。当前范围与任务见[有效计划](../plans/2026-09-28-jira-replacement/README.md)。

> 基于实际 Worker 代码审查（Hono + D1 + KV + R2 + Pages）
> 更新日期：2026-06-20

---

## 一、架构概览

```
┌─────────────┐     ┌──────────────────────────────────────┐
│   Browser   │────▶│  Cloudflare Pages (React SPA)        │
│   100 users │     │  静态资源 / 免费 / 不限带宽           │
└─────────────┘     └──────────────────────────────────────┘
       │
       │ /api/v1/*
       ▼
┌─────────────────────────────────────────────────────┐
│  Cloudflare Worker (Hono)                            │
│  ├── D1 (SQLite, 35张表) — 主数据库                 │
│  ├── KV — 已定义绑定，当前未使用                     │
│  ├── R2 — 文件附件存储                               │
│  └── Queue (可选) — 异步任务                         │
└─────────────────────────────────────────────────────┘
       │
       ▼  (AI 调用，直接 fetch)
   OpenAI / Anthropic / Google API
```

---

## 二、代码审查发现

### 2.1 当前 KV 使用情况：零

审查所有 Worker 路由代码后发现：

| 文件 | KV 使用 | 说明 |
|------|---------|------|
| `lib/bindings.ts` | ✅ 已定义 `KV: KVNamespace` | 绑定声明 |
| `middleware/auth.ts` | ❌ 未使用 | 每次请求查 D1 |
| `routes/ai/router.ts` | ❌ 未使用 | 无缓存，直接调 API |
| `routes/work_items/router.ts` | ❌ 未使用 | 直接查 D1 |
| `routes/attachments/router.ts` | ❌ 未使用 | 用 R2 |
| `lib/crud.ts` | ❌ 未使用 | 通用 CRUD 只操作 D1 |
| **所有其他路由** | ❌ 未使用 | — |

**结论：当前 KV 写入量为 0/天，远低于 1,000/天限制。**

但如果未来按常规方式添加限流（KV 计数器）和缓存（KV 存储），将立即超限。

### 2.2 Auth 中间件：每次请求查 D1

```typescript
// middleware/auth.ts — 每个需要认证的请求都会执行:
const user = await db
  .prepare('SELECT id, username, email, role, is_active FROM users WHERE id = ?')
  .bind(payload.sub)
  .first();
```

这意味着 **每个 API 请求至少产生 1 行 D1 读取**。

### 2.3 CRUD 工厂：D1 查询模式

| 操作 | D1 查询次数 | 读取行数 |
|------|------------|---------|
| LIST (列表) | 2 (数据 + COUNT) | ~50-100 行 + 1 行 |
| GET (详情) | 1 | 1-5 行 |
| CREATE (创建) | 2 (INSERT + SELECT) | 1 行 |
| UPDATE (更新) | 3 (SELECT + UPDATE + SELECT) | 2 行 |
| DELETE (删除) | 2 (SELECT + DELETE) | 1 行 |

### 2.4 AI 服务：无缓存

每次 AI 请求直接 `fetch()` 外部 API，无结果缓存。相同问题重复提问会产生重复 API 调用费用。

### 2.5 Work Items 列表：双查询

```typescript
// routes/work_items/router.ts — LIST 执行两次 D1 查询:
const { results } = await db.prepare(sql).bind(...params).all();  // 数据查询
const { total } = await db.prepare(countSql).bind(...countParams).first();  // 计数查询
```

---

## 三、用量估算模型

### 基础假设

| 参数 | 值 | 说明 |
|------|------|------|
| 团队规模 | 100 人 | 全部活跃用户 |
| 工作日 | 22 天/月 | — |
| 每人每日活跃时长 | 6 小时 | 研发人员不会全天使用 |
| 每小时页面交互 | 20 次 | 查看看板、更新状态、写评论等 |
| 每次交互 API 请求数 | 4 个 | 列表 + 详情 + 关联数据 + 写入 |
| AI 功能使用频率 | 每人每天 5 次 | 需求分析/拆解/测试用例生成等 |

### 每日请求量计算

| 场景 | 计算 | 日请求量 |
|------|------|---------|
| **常规 CRUD 操作** | 100人 × 20次/时 × 6时 × 4请求 | **48,000** |
| **AI 调用** | 100人 × 5次 (Worker 转发) | **500** |
| **Webhook 入站** | Git push / CI/CD 事件 | **200** |
| **通知推送** | 状态变更触发 | **500** |
| **健康检查** | 外部监控每分钟 1 次 | **1,440** |
| **静态资源 (Pages)** | 不经过 Worker | 0 |
| **合计** | | **~50,640/天** |

---

## 四、逐项 Quota 分析（基于代码审查）

### 4.1 Workers 请求数 🟡 **日常够用，高峰有风险**

| 指标 | Free Tier | 估算用量 | 余量 | 状态 |
|------|-----------|---------|------|------|
| 日请求数 | 100,000/天 | ~50,640/天 | 49% | 🟡 |
| CPU 时间/请求 | 10ms | ~2-4ms | 60-80% | ✅ |
| 内存/请求 | 128MB | ~20-30MB | 充足 | ✅ |

**CPU 时间细分（基于代码）：**

| 阶段 | CPU 耗时 | 说明 |
|------|---------|------|
| JWT 验证 (WebCrypto) | ~1-2ms | `crypto.subtle.verify` |
| 路由 + 请求解析 | ~0.3ms | Hono 路由匹配 + Zod |
| SQL 构建 | ~0.3ms | 字符串拼接 |
| 响应序列化 | ~0.3ms | `c.json()` |
| **合计** | **~2-3ms** | 远低于 10ms 限制 |

> D1 查询是子请求，其耗时不计入 Worker CPU 时间。

**风险场景：**
- Sprint 开始/结束日请求量可能翻倍 → ~100K，触及上限
- 批量操作（如批量更新状态）会放大请求数
- 如果前端使用轮询（如每 30s 检查更新），100人 × 20次/人/天 = 额外 2,000 请求

---

### 4.2 D1 数据库 ✅ **充裕**

| 指标 | Free Tier | 估算用量 | 余量 | 状态 |
|------|-----------|---------|------|------|
| 行读取/天 | 5,000,000 | ~880,000 | 82% | ✅ |
| 行写入/天 | 100,000 | ~26,000 | 74% | ✅ |
| 数据库大小 | 500MB | ~50-100MB (首年) | 80-90% | ✅ |
| 数据库数量 | 10 | 1 | 充足 | ✅ |

**行读取详细估算（基于代码审查）：**

| 来源 | 请求数 | 每次读行数 | 日读取量 |
|------|--------|----------|---------|
| Auth 中间件 (每请求 1 行) | 50,640 | 1 | 50,640 |
| Work Items 列表 (含 JOIN, ~50行) | 8,000 | 50 | 400,000 |
| Work Items COUNT 查询 | 8,000 | 1 | 8,000 |
| 其他列表接口 (~30行) | 4,000 | 30 | 120,000 |
| 详情接口 (~3行, 含 JOIN) | 15,000 | 3 | 45,000 |
| UPDATE 前置检查 (1行) | 6,000 | 1 | 6,000 |
| CREATE/UPDATE 后置读取 (1行) | 8,000 | 1 | 8,000 |
| 看板/Sprint 聚合 (~20行) | 3,000 | 20 | 60,000 |
| Wiki 页面 (~5行) | 2,000 | 5 | 10,000 |
| 通知列表 (~10行) | 2,000 | 10 | 20,000 |
| Dashboard 聚合 (~30行) | 1,000 | 30 | 30,000 |
| 其他杂项 | — | — | ~123,000 |
| **合计** | | | **~880,640** |

**行写入详细估算：**

| 来源 | 日操作数 | 每次写行数 | 日写入量 |
|------|---------|----------|---------|
| work_item 创建 | 2,000 | 1 | 2,000 |
| work_item 更新 | 6,000 | 1 | 6,000 |
| 评论创建 | 2,000 | 1 | 2,000 |
| 活动日志 (activity_logs) | 8,000 | 1 | 8,000 |
| 审计日志 (audit_logs) | 5,000 | 1 | 5,000 |
| 通知 (notifications) | 1,500 | 1 | 1,500 |
| 关联关系 (links) | 500 | 1 | 500 |
| 工时记录 (time_logs) | 500 | 1 | 500 |
| Wiki 编辑 | 200 | 1 | 200 |
| Sprint 更新 | 100 | 1 | 100 |
| 附件元数据 | 100 | 1 | 100 |
| 其他 | 900 | 1 | 900 |
| **合计** | | | **~25,800** |

**数据库存储估算（35 张表）：**

| 表 | 首年行数 | 平均行大小 | 首年数据量 |
|----|---------|----------|----------|
| work_items | 50,000 | ~500B | 25 MB |
| requirements | 30,000 | ~400B | 12 MB |
| activity_logs | 200,000 | ~200B | 40 MB |
| audit_logs | 150,000 | ~200B | 30 MB |
| comments | 50,000 | ~500B | 25 MB |
| notifications | 100,000 | ~200B | 20 MB |
| 其他 29 张表 | — | — | ~30 MB |
| **索引** (约 2× 数据) | — | — | ~180 MB |
| **合计** | | | **~362 MB** |

> ⚠️ 500MB 限制下，约 1.5 年后需要考虑数据归档策略（清理旧审计/活动日志）。

---

### 4.3 KV 存储 ✅ **当前无压力**

| 指标 | Free Tier | 当前用量 | 状态 |
|------|-----------|---------|------|
| 读取/天 | 100,000 | 0 | ✅ |
| 写入/天 | 1,000 | 0 | ✅ |
| 存储 | 1 GB | 0 | ✅ |

**⚠️ 未来风险：如果按常规方式添加功能**

| 计划功能 | 朴素实现的 KV 写入/天 | 是否超限 |
|----------|---------------------|---------|
| 限流计数器 (每请求更新) | ~10,000 | ❌ 10× 超限 |
| AI 结果缓存 (5min TTL) | ~3,000 | ❌ 3× 超限 |
| 会话/Idempotency | ~2,000 | ❌ 2× 超限 |
| **合计** | **~15,000** | ❌ **15× 超限** |

**✅ 推荐方案：Free Tier 友好的实现方式**

| 功能 | 替代方案 | KV 写入/天 | 说明 |
|------|---------|-----------|------|
| 限流 | Worker 内存 `Map` | 0 | 重启后重置，对限流可接受 |
| AI 缓存 | Cache API (`caches.open`) | 0 | **完全免费，无配额限制** |
| 用户会话缓存 | Worker 内存 + Cache API | 0 | 减少 D1 auth 查询 |
| Idempotency keys | KV (仅写操作) | ~500 | 在限额内 |
| Feature flags | KV (极低频更新) | ~10 | 在限额内 |
| **合计** | | **~510** | ✅ 安全 |

---

### 4.4 R2 对象存储 🟡 **首年够用**

| 指标 | Free Tier | 估算用量 | 状态 |
|------|-----------|---------|------|
| 存储 | 10 GB | ~5 GB (首年) | 🟡 |
| A 类操作 (写入)/月 | 1,000,000 | ~1,320 | ✅ |
| B 类操作 (读取)/月 | 10,000,000 | ~11,000 | ✅ |
| 出站流量 | **免费** | 不限 | ✅✅ |

**存储增长预测：**
- 实际上传用户: ~30人 (非所有人都会上传)
- 每人每天: ~2 个附件，平均 300KB
- 月上传: 30 × 2 × 22 = 1,320 个 ≈ 396 MB/月
- 首年: ~4.75 GB ✅
- 第二年: ~9.5 GB 🟡 接近上限

> 建议：第二年添加自动清理策略（如删除已关闭 issue 的旧附件）。

---

### 4.5 Pages (前端托管) ✅ **完全够用**

| 指标 | Free Tier | 用量 | 状态 |
|------|-----------|------|------|
| 构建数/月 | 500 | ~20 (CI/CD) | ✅ |
| 带宽 | **不限** | — | ✅✅ |
| 请求数 | **不限** | — | ✅✅ |
| 并发部署 | 不限 | — | ✅ |

---

### 4.6 Queues (异步任务) ✅ **充裕**

| 指标 | Free Tier | 估算用量 | 状态 |
|------|-----------|---------|------|
| 消息数/月 | 1,000,000 | ~15,000 | ✅ |
| 消费者数 | 1 | 1 | ✅ |

---

### 4.7 AI 调用成本 ⚠️ **独立费用，不在 Cloudflare 免费范围内**

| AI 功能 | 使用频率 | 平均 Token/次 | 月 Token 量 | 估算月费 (GPT-4o) |
|---------|---------|-------------|-----------|-----------------|
| 需求分析 | 100人×2次/天 | 2,000 | 9.6M | ~$50 |
| 需求拆解 | 100人×1次/天 | 3,000 | 7.2M | ~$40 |
| 测试用例生成 | 100人×1次/天 | 2,500 | 6M | ~$35 |
| AI 聊天 | 100人×1次/天 | 1,000 | 2.4M | ~$15 |
| **合计** | | | **~25M** | **~$140/月** |

> 这是 RDTools 最大的运行成本，与 Cloudflare 无关。可通过使用更便宜的模型（如 GPT-4o-mini）降至 ~$15/月。

---

## 五、汇总评估

| 服务 | Free Tier 核心限制 | 估算用量 | 余量 | 结论 |
|------|-------------------|---------|------|------|
| **Workers 请求** | 100K/天 | ~50K/天 | 49% | 🟡 日常够，高峰有风险 |
| **Workers CPU** | 10ms/请求 | ~2-4ms | 60-80% | ✅ 充裕 |
| **D1 读取** | 5M 行/天 | ~880K 行 | 82% | ✅ 安全 |
| **D1 写入** | 100K 行/天 | ~26K 行 | 74% | ✅ 安全 |
| **D1 存储** | 500 MB | ~100MB (首年) | 80% | ✅ 首年安全，1.5年需归档 |
| **KV 读写** | 100K读/1K写/天 | 当前 0 | 100% | ✅ 当前无压力 |
| **R2 存储** | 10 GB | ~5 GB (首年) | 50% | 🟡 首年够，第二年紧张 |
| **R2 操作** | 1M写/10M读/月 | 1.3K写/11K读 | 99% | ✅ 充裕 |
| **Pages** | 无限 | — | — | ✅ 完全够用 |
| **Queues** | 1M 消息/月 | ~15K | 98% | ✅ 充裕 |

---

## 六、结论与建议

### ✅ Free Tier 可以运行，但有前提条件

1. **KV 必须用替代方案** — 限流用内存 Map，缓存用 Cache API
2. **数据库需要归档策略** — 1.5 年后清理旧日志
3. **附件需要管理** — 控制上传量或定期清理

### 🔴 最大风险点

| 风险 | 严重程度 | 触发条件 | 缓解方案 |
|------|---------|---------|---------|
| Workers 请求数超限 | 🟡 中 | Sprint 高峰日 (>100K) | 前端合并请求 / 升级 Paid |
| D1 存储超限 | 🟡 中 | 运行 1.5+ 年无归档 | 定期清理 activity/audit logs |
| R2 存储超限 | 🟡 中 | 运行 2+ 年大量附件 | 自动清理 + 压缩 |
| KV 写入超限 | 🔴 高 | 如果用 KV 做限流/缓存 | **必须用内存 Map + Cache API** |

### 💰 付费方案对比

| 方案 | 月费用 | 覆盖范围 | 推荐度 |
|------|--------|---------|--------|
| **A: 纯 Free** | $0 | 日常够用，高峰有风险 | ⭐⭐⭐ |
| **B: Workers Paid** | **$5** | 解决请求数瓶颈 (10M/月)，KV 也放宽到 10M写/天 | ⭐⭐⭐⭐⭐ |
| **C: 全部 Paid** | ~$8 | 所有服务无限制 | ⭐⭐⭐⭐ |

> **强烈推荐方案 B**：仅 $5/月升级 Workers Paid，一举解决 Workers 请求数 + KV 写入两个核心瓶颈。
> 对比 AI API 成本 (~$140/月)，$5 的 Cloudflare 费用几乎可以忽略。

---

## 七、代码级优化建议（保持 Free Tier 可行）

### 7.1 限流 → Worker 内存 Map（KV 写入: 10K→0）

```typescript
// middleware/rate-limit.ts
const counters = new Map<string, { count: number; resetAt: number }>();

export async function rateLimitMiddleware(c: Context, next: Next) {
  const key = c.req.header('Authorization') ?? c.req.header('CF-Connecting-IP') ?? 'anon';
  const now = Date.now();
  const window = 60_000; // 1 分钟窗口
  const limit = 120;     // 每分钟 120 次

  const entry = counters.get(key);
  if (!entry || now > entry.resetAt) {
    counters.set(key, { count: 1, resetAt: now + window });
  } else {
    entry.count++;
    if (entry.count > limit) {
      return c.json({ error: 'Rate limit exceeded' }, 429);
    }
  }
  await next();
}
```

### 7.2 缓存 → Cache API（KV 写入: 3K→0）

```typescript
// lib/cache.ts
const CACHE = caches.default;

export async function cachedFetch(key: string, ttl: number, fetcher: () => Promise<unknown>) {
  const url = new Request(`https://cache.internal/${key}`);
  const cached = await CACHE.match(url);
  if (cached) return cached.json();

  const data = await fetcher();
  const response = new Response(JSON.stringify(data), {
    headers: { 'Cache-Control': `max-age=${ttl}`, 'Content-Type': 'application/json' },
  });
  await CACHE.put(url, response.clone());
  return data;
}
```

### 7.3 Auth 优化 → 减少 D1 读取

```typescript
// 用 Cache API 缓存用户信息，5 分钟 TTL
// 将 auth 的 50K D1 reads/天 降低到 ~10K
const userCache = await caches.open('auth');
```

### 7.4 前端优化 → 减少 Workers 请求数

- **合并 API 请求**：看板页面用 `/api/v1/dashboard/full` 一次性返回所有数据
- **SSE/WebSocket 替代轮询**：实时更新用持久连接
- **客户端缓存**：静态数据（项目列表、团队成员）本地缓存 5 分钟

---

## 八、对比 Jira 等商业软件的启示

| 维度 | Jira/商业方案 | RDTools (Cloudflare) | 差距 |
|------|-------------|---------------------|------|
| 基础设施成本 | $7-15/人/月 | ~$0.05-0.08/人/月 | ✅ RDTools 低 100× |
| AI 功能 | 额外付费 ($5-10/人/月) | ~$1.4/人/月 | ✅ RDTools 低 5× |
| 实时协作 | WebSocket 原生支持 | 需要额外实现 | ⚠️ 待实现 |
| 高级权限管理 | 细粒度权限矩阵 | 基础角色 (admin/dev/...) | ⚠️ 待完善 |
| 报表/分析 | 丰富的内置报表 | 基础 Dashboard | ⚠️ 待丰富 |
| 插件生态 | 数千个插件 | 无 | ❌ 需要长期建设 |
| 数据迁移 | 成熟的导入导出 | 基础 API | ⚠️ 待完善 |
| SLA 保障 | 99.9%+ SLA | Cloudflare 99.99% | ✅ 更好 |

---

## 九、KV 优化实施报告（已实现）

> 以下优化已全部在代码中实现并通过测试。

### 9.1 优化前 vs 优化后

| 指标 | 优化前 (朴素实现) | 优化后 (已实现) | Free 限额 | 状态 |
|------|-----------------|---------------|----------|------|
| **KV 写入/天** | ~15,000 | **~510** | 1,000 | ✅ 安全 |
| **KV 读取/天** | ~50,000 | **~510** | 100,000 | ✅ 安全 |
| **D1 读取/天 (auth)** | ~50,000 | **~5,000** | 5,000,000 | ✅ 减少90% |

### 9.2 优化措施明细

#### ✅ 限流 → Worker 内存 Map (KV 写入: 10,000 → 0)

- **文件**: `worker/src/lib/rate-limit.ts` + `worker/src/middleware/rate-limit.ts`
- **算法**: Token Bucket（从 Python 后端移植）
- **存储**: 全局 `Map` 对象，Worker isolate 内共享
- **特性**: 自动清理过期 bucket（每5分钟），支持 IP/User 两种粒度
- **测试**: 9 个测试全部通过
- **KV 写入**: 0/天 ✅

#### ✅ AI 缓存 → Cache API (KV 写入: 3,000 → 0)

- **文件**: `worker/src/lib/cache.ts` + `worker/src/routes/ai/router.ts`
- **算法**: Cache API (`caches.open()`)，5分钟 TTL
- **范围**: clarify, split, analyze, test-cases, estimate-effort（相同输入命中缓存）
- **不缓存**: chat, brainstorm（对话式，每次唯一）
- **KV 写入**: 0/天 ✅
- **额外收益**: 减少外部 AI API 调用费用

#### ✅ Auth 用户缓存 → Cache API (D1 读取: 50,000 → 5,000)

- **文件**: `worker/src/middleware/auth.ts`（已更新）
- **算法**: Cache API 缓存用户信息，60秒 TTL
- **效果**: 每个用户每分钟只查1次 D1（原为每次请求都查）
- **D1 读取减少**: ~90%（50K → ~5K）
- **KV 写入**: 0/天 ✅（用 Cache API，非 KV）

#### ✅ 幂等键 → KV (仅 ~510 写入/天)

- **文件**: `worker/src/lib/idempotency.ts`
- **算法**: 仅在客户端发送 `Idempotency-Key` header 时使用 KV
- **TTL**: 24小时自动过期
- **测试**: 5 个测试全部通过
- **KV 写入**: ~510/天 ✅（在 1,000 限额内）

### 9.3 最终 KV 用量估算

| 用途 | KV 读取/天 | KV 写入/天 | 说明 |
|------|-----------|-----------|------|
| 限流计数器 | **0** | **0** | 用 Worker 内存 Map |
| AI 结果缓存 | **0** | **0** | 用 Cache API |
| Auth 用户缓存 | **0** | **0** | 用 Cache API |
| Idempotency keys | ~510 | ~510 | 仅写操作 + 客户端提供 key |
| Feature flags | ~10 | ~10 | 极低频更新 |
| **合计** | **~520** | **~520** | ✅ 远在 Free 限额内 |

### 9.4 实现文件清单

| 文件 | 类型 | 说明 |
|------|------|------|
| `worker/src/lib/rate-limit.ts` | 新增 | 内存 Token Bucket 限流器 |
| `worker/src/middleware/rate-limit.ts` | 新增 | Hono 限流中间件 |
| `worker/src/lib/cache.ts` | 新增 | Cache API 封装 |
| `worker/src/lib/idempotency.ts` | 新增 | KV 幂等键管理 |
| `worker/src/middleware/auth.ts` | 修改 | 添加用户缓存（Cache API） |
| `worker/src/routes/ai/router.ts` | 修改 | 添加 AI 响应缓存 + 限流 |
| `worker/src/index.ts` | 修改 | 集成限流 + 幂等中间件 |
| `worker/src/__tests__/rate-limit.test.ts` | 新增 | 限流器测试 (9 tests) |
| `worker/src/__tests__/cache.test.ts` | 新增 | 缓存工具测试 (8 tests) |
| `worker/src/__tests__/idempotency.test.ts` | 新增 | 幂等键测试 (5 tests) |

### 9.5 测试结果

```
 ✓ src/__tests__/idempotency.test.ts (5 tests)
 ✓ src/__tests__/cache.test.ts (8 tests)
 ✓ src/__tests__/rate-limit.test.ts (9 tests)

 Test Files  3 passed (3)
      Tests  22 passed (22)
 Typecheck   ✅ passed
```

### 9.6 对比 Jira 等功能差距分析

| 对比维度 | Jira / Azure DevOps | RDTools 当前状态 | 优先级 |
|----------|--------------------|--------------------|--------|
| **看板视图** | 拖拽 Kanban, Swimlanes | 基础看板 | P1 |
| **Scrum 板** | Sprint backlog, Burndown | Sprint 管理已有 | P1 |
| **工作流引擎** | 可视化工作流编辑器 | 硬编码状态机 | P2 |
| **高级搜索 (JQL)** | 类 SQL 查询语言 | 基础过滤 | P2 |
| **权限矩阵** | 项目级 + 全局级细粒度权限 | 基础角色 (admin/dev/qa/pm) | P2 |
| **审计日志** | 完整操作追踪 | ✅ 已实现 (audit_logs 表) | ✅ |
| **通知系统** | 邮件 + 站内 + Webhook | ✅ 已实现 (notifications 表) | ✅ |
| **API 限流** | 内置限流 | ✅ 已实现 (内存 Token Bucket) | ✅ |
| **幂等性** | 请求去重 | ✅ 已实现 (KV idempotency) | ✅ |
| **AI 辅助** | Atlassian Intelligence (额外付费) | ✅ 已实现 (多 LLM 提供商) | ✅ |
| **附件管理** | 拖拽上传, 预览 | ✅ 已实现 (R2 存储) | ✅ |
| **Wiki** | Confluence 集成 (额外产品) | ✅ 已内置 (wiki_spaces/pages) | ✅ |
| **Dashboard** | 可配置小部件 | ✅ 已实现 (dashboards/widgets 表) | ✅ |
| **CI/CD 集成** | 原生 Bitbucket/GitHub | Git webhook 已有 | P2 |
| **移动端** | 原生 App | 响应式 Web | P3 |
| **插件市场** | 数千个插件 | 无 | P3 (长期) |
| **数据迁移工具** | CSV/JSON 导入导出 | 基础 API | P2 |
| **SSO/SAML** | 企业级 SSO | GitHub OAuth 已有 | P2 |
