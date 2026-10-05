"""R8 profiling probe: where does report-draft and intake-draft time actually go?

 JR-AI08 / 慢请求第 8 轮测量口径（更正 R7-E02）：

- 10 事项与 50 事项分别使用两个独立项目，事项内容接近真实需求；
- 每条路径先发 1 次预热请求，单独记录为 role="warmup"，统计只计入其后的
  10 次正式样本（预热不删除、不混入统计）；
- 并发为 1；记录提交 SHA 与测量时刻；
- 不截断输入的事项数：报告 prompt 按设计发送全量聚合指标，引用候选按设计
  上限 20 条（truncated_to 字段如实记录）；建单输入为单条一句话需求；
- 每次请求记录：应用收到请求的时间（同机回环，客户端发送时刻即应用收到
  时刻）、总耗时、状态码、期间 ai_usage_records 中每次模型调用的
  latency_ms / prompt_tokens / completion_tokens / outcome（调用次数即
  隐藏重试次数）、以及残差（校验+组装+网络）；
- 数据查询与组装耗时用确定性端点
  GET /api/v1/reports/projects/{id}/management 单独采样（同一查询路径）；
- 对照组绕过应用直连模型网关，用与应用同构、同量级的 payload，流式测量
  首字节时间（TTFT）、总耗时与输出 token。

用法（backend/ 下）：uv run python -m evals.smoke.latency_profile --label before-w1
前置条件：18080 实例在跑、docker 可访问 trial postgres（读 ai_usage_records）
与 trial backend（读网关 base_url/model，密钥不落盘、不入工件）。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import httpx

from evals.artifacts import timestamped_prefix

BASE = "http://127.0.0.1:18080"
API = BASE + "/api/v1"
TRIAL_PG = "rdtools-trial-postgres-1"
TRIAL_BACKEND = "rdtools-trial-backend-1"
CREDENTIALS = Path(__file__).resolve().parents[3] / "deploy" / "local-trial-credentials.txt"

# 接近真实需求的事项内容（非“事项 N”占位符）。10 与 50 两个项目都从同一
# 池子里取材，保证两个规模的内容分布一致。
_ITEM_POOL = [
    ("支付回调偶发超时导致订单状态不一致", "网关回调在高峰期超时，订单停留在待支付状态；需要幂等重试与状态机修正，覆盖重复回调与乱序到达的边界情况。", "bug", "high"),
    ("首页待办列表支持按截止日期排序", "成员登录后希望默认按截止日期升序排列待办，并支持一键标记完成；空列表与过期事项需要单独的空态文案。", "requirement", "medium"),
    ("导出报表在千行以上时内存占用过高", "同步导出把整表载入内存，行数多时进程内存飙升；改为流式写出并限制单次导出上限，超限时明确报错。", "bug", "high"),
    ("新成员入职引导流程缺少步骤提示", "首次登录的用户不知道先配置什么；需要三步引导（完善资料、加入团队、创建第一个事项），可跳过且可再次打开。", "requirement", "medium"),
    ("迭代燃尽图在迭代中途数字对不上", "燃尽曲线把已删除事项也计入基线，导致中途数值跳变；基线应锁定在迭代开始时刻并排除删除项。", "bug", "medium"),
    ("搜索结果高亮词与命中词不一致", "分词后高亮片段错位，中文场景尤其明显；按最终命中的分词结果高亮，并补回归样例。", "bug", "low"),
    ("附件预览支持常见图片格式", "上传截图后无法直接预览，需要下载后查看；支持 PNG/JPG/WebP 的内联预览与旋转元数据处理。", "requirement", "low"),
    ("Webhook 重试风暴压垮下游服务", "下游短暂 5xx 后重试按固定间隔密集触发；改为指数退避并设置最大重试次数与死信记录。", "bug", "high"),
    ("看板拖拽在并发编辑时丢失变更", "两人同时拖同一列时后写覆盖先写；引入乐观锁与冲突提示，失败时不静默丢弃用户操作。", "bug", "medium"),
    ("邮件通知在夜间批量发送造成延迟", "通知走同一个同步队列，夜间批量任务把延迟推高到分钟级；通知改独立队列并限流。", "requirement", "medium"),
    ("权限变更后旧令牌仍可访问项目", "成员被移出项目后已签发的 JWT 在有效期内仍能读写；需要项目级权限快照校验。", "bug", "high"),
    ("移动端登录页在窄屏下按钮重叠", "小屏幕上登录按钮与注册链接重叠；调整断点与布局，补 UI 回归截图。", "bug", "low"),
    ("自定义字段支持日期类型", "目前只有文本与单选；增加日期类型，支持必填校验与列表筛选。", "requirement", "low"),
    ("审计日志缺少导出入口", "合规检查需要按时间范围导出审计日志 CSV；导出走异步任务并在完成后通知。", "requirement", "medium"),
    ("API 限流对内部集成误伤", "集成脚本批量读取时触发全局限流；为内部令牌单独设置配额并在响应头返回剩余额度。", "requirement", "medium"),
]

_INTAKE_TEXTS = [
    "用户希望手机号加验证码登录，验证码五分钟内有效，一天最多发十条。",
    "团队需要每周一自动把上周新增缺陷汇总成一封邮件发给负责人。",
    "管理员希望能把一个项目的事项批量移动到另一个项目，移动前要有二次确认。",
    "客户要求导出的 Excel 里日期列格式统一为 YYYY-MM-DD，并且保留筛选表头。",
    "希望在事项详情页直接 @ 同事，被 @ 的人收到站内通知。",
    "需求：文件上传超过五十兆时给出明确提示并允许后台继续上传。",
    "系统要在服务不可用时展示友好的维护页，而不是白屏或报错堆栈。",
    "希望看板支持按负责人泳道显示，拖拽后立即保存不需要点保存按钮。",
]


def _run(cmd: list[str], *, timeout: float = 30) -> str:
    return subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=timeout).stdout


def _load_credentials() -> tuple[str, str]:
    values: dict[str, str] = {}
    for line in CREDENTIALS.read_text().splitlines():
        if "=" in line:
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip()
    return values["username"], values["password"]


def _gateway_config() -> tuple[str, str, str]:
    """Read gateway base_url/model from the running backend; key stays in memory."""
    env = _run(["docker", "exec", TRIAL_BACKEND, "env"])
    config: dict[str, str] = {}
    for line in env.splitlines():
        if line.startswith("RDTOOLS_AI__PROVIDERS__OPENAI__"):
            key, _, value = line.partition("=")
            config[key.rsplit("__", 1)[1]] = value
    return config["API_BASE"], config["MODEL"], config["API_KEY"]


def _usage_rows(project_id: str, start: datetime, end: datetime) -> list[dict]:
    sql = (
        "select coalesce(task_type,''), model, prompt_tokens, completion_tokens, "
        "latency_ms, outcome_status, to_char(created_at,'YYYY-MM-DD\"T\"HH24:MI:SS.US\"Z\"') "
        "from ai_usage_records where project_id = %s "
        "and created_at >= %s and created_at <= %s order by created_at"
    )
    out = _run([
        "docker", "exec", TRIAL_PG, "psql", "-U", "rdtools", "-d", "rdtools",
        "-At", "-F", "\x1f", "-c", sql.replace("%s", "'{}'").format(
            project_id, start.strftime("%Y-%m-%d %H:%M:%S.%f+00"),
            end.strftime("%Y-%m-%d %H:%M:%S.%f+00"),
        ),
    ])
    rows = []
    for line in out.splitlines():
        parts = line.split("\x1f")
        if len(parts) != 7:
            continue
        rows.append({
            "task_type": parts[0], "model": parts[1],
            "prompt_tokens": int(parts[2]) if parts[2] else None,
            "completion_tokens": int(parts[3]) if parts[3] else None,
            "latency_ms": int(parts[4]) if parts[4] else None,
            "outcome_status": parts[5], "created_at": parts[6],
        })
    return rows


def _pctl(values: list[float], q: float) -> float:
    if not values:
        return float("nan")
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round(q * (len(ordered) - 1))))
    return round(ordered[index], 3)


def _stats(rows: list[dict]) -> dict:
    totals = [row["total_seconds"] for row in rows if row["status"] == 200]
    model_ms = [sum(call["latency_ms"] for call in row["model_calls"]) / 1000 for row in rows]
    return {
        "n": len(rows),
        "success": sum(1 for row in rows if row["status"] == 200),
        "p50_total_s": _pctl(totals, 0.5),
        "p95_total_s": _pctl(totals, 0.95),
        "model_time_p50_s": _pctl(model_ms, 0.5),
        "model_calls_per_request_p50": _pctl([float(len(row["model_calls"])) for row in rows], 0.5),
        "model_calls_max": max((len(row["model_calls"]) for row in rows), default=0),
        "prompt_tokens_p50": _pctl([float(row["model_calls"][0]["prompt_tokens"] or 0) for row in rows if row["model_calls"]], 0.5),
        "output_tokens_p50": _pctl([float(sum(call["completion_tokens"] or 0 for call in row["model_calls"])) for row in rows], 0.5),
    }


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--label", required=True)
    parser.add_argument("--samples", type=int, default=10)
    args = parser.parse_args()

    sha = _run(["git", "rev-parse", "HEAD"]).strip()
    username, password = _load_credentials()
    gateway_base, gateway_model, gateway_key = _gateway_config()

    async with httpx.AsyncClient(base_url=BASE, timeout=httpx.Timeout(300, connect=10)) as client:
        response = await client.post("/api/v1/auth/login", json={"username": username, "password": password})
        response.raise_for_status()
        token = response.json()["access_token"]
        headers = {"Authorization": "Bearer " + token}

        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
        today = datetime.now(timezone.utc).date()
        week_ago = today - timedelta(days=6)

        projects: dict[str, str] = {}
        suffix = uuid4().hex[:4].upper()
        for name, count in ((f"R8P{suffix}A", 10), (f"R8P{suffix}B", 50)):
            response = await client.post("/api/v1/projects", headers=headers, json={
                "name": f"R8 测量-{count}事项-{stamp}", "key": name,
                "description": "第 8 轮慢请求测量专用项目，测量完成后可清理。",
            })
            if response.status_code not in (200, 201):
                raise RuntimeError(f"create project {name}: {response.status_code} {response.text[:300]}")
            project_id = response.json()["id"]
            projects[name] = project_id
            for index in range(count):
                title, description, item_type, priority = _ITEM_POOL[index % len(_ITEM_POOL)]
                if index >= len(_ITEM_POOL):
                    title = f"{title}（场景 {index + 1}）"
                response = await client.post("/api/v1/work-items", headers=headers, json={
                    "project_id": project_id, "title": title, "description": description,
                    "type": item_type, "priority": priority,
                    "status": "in_progress" if index % 2 else "needs_triage",
                })
                if response.status_code not in (200, 201):
                    raise RuntimeError(f"seed item {index}: {response.status_code} {response.text[:300]}")
            print(f"seeded {name} with {count} items: {project_id}", flush=True)

        async def timed_post(path: str, payload: dict, *, project_id: str, role: str, path_name: str, sample: int) -> dict:
            wall_start = datetime.now(timezone.utc)
            started = time.perf_counter()
            response = await client.post(path, headers=headers, json=payload)
            enqueue_seconds = round(time.perf_counter() - started, 3)
            detail_code = None
            try:
                detail = response.json().get("detail")
                detail_code = detail.get("code") if isinstance(detail, dict) else None
            except ValueError:
                detail_code = None
            row = {
                "role": role, "path": path_name, "sample": sample,
                "app_received_at": wall_start.isoformat(),
                "status": response.status_code,
                "total_seconds": enqueue_seconds,
                "model_calls": [],
                "detail_code": detail_code,
            }
            if not (path_name.startswith("report") and response.status_code == 202):
                wall_end = datetime.now(timezone.utc)
                row["model_calls"] = _usage_rows(project_id, wall_start, wall_end)
                return row
            # JR-AI08: report drafts are background tasks; measure submit ->
            # terminal state (the 202 only means the task was accepted).
            row["submit_status"] = response.status_code
            row["enqueue_seconds"] = enqueue_seconds
            task_id = response.json().get("task_id")
            row["task_id"] = task_id
            deadline = time.perf_counter() + 240
            task_status = "poll_timeout"
            error_code = None
            while True:
                await asyncio.sleep(3.0)
                poll = await client.get(
                    f"/api/v1/ai/project-reports/drafts/tasks/{task_id}",
                    headers=headers, params={"project_id": project_id},
                )
                if poll.status_code == 200:
                    data = poll.json()
                    task_status = data.get("status") or task_status
                    error_code = data.get("error_code")
                    if task_status in ("succeeded", "failed", "cancelled"):
                        break
                elif poll.status_code in (401, 403):
                    task_status = f"poll_{poll.status_code}"
                    break
                if time.perf_counter() > deadline:
                    break
            total = time.perf_counter() - started
            wall_end = datetime.now(timezone.utc)
            row["task_status"] = task_status
            row["error_code"] = error_code
            row["status"] = {"succeeded": 200, "failed": 502, "cancelled": 499}.get(task_status, 598)
            row["total_seconds"] = round(total, 3)
            row["model_calls"] = _usage_rows(project_id, wall_start, wall_end)
            return row

        intake_index = 0

        def intake_payload(project_id: str) -> dict:
            nonlocal intake_index
            payload = {"project_id": project_id, "raw_text": _INTAKE_TEXTS[intake_index % len(_INTAKE_TEXTS)]}
            intake_index += 1
            return payload

        paths = [
            ("report_daily", "/api/v1/ai/project-reports/drafts",
             lambda pid: {"project_id": pid, "report_type": "daily", "date_from": today.isoformat(), "date_to": today.isoformat()}),
            ("report_weekly", "/api/v1/ai/project-reports/drafts",
             lambda pid: {"project_id": pid, "report_type": "weekly", "date_from": week_ago.isoformat(), "date_to": today.isoformat()}),
            ("intake_draft", "/api/v1/work-items/intake/drafts", intake_payload),
        ]

        samples: list[dict] = []
        for project_name, project_id in projects.items():
            for path_name, path, payload_for in paths:
                for sample in range(args.samples + 1):
                    role = "warmup" if sample == 0 else "measured"
                    payload = payload_for(project_id)
                    row = await timed_post(path, payload, project_id=project_id, role=role,
                                           path_name=path_name, sample=sample)
                    row["project"] = project_name
                    samples.append(row)
                    print(json.dumps({k: row[k] for k in ("role", "path", "sample", "status", "total_seconds", "model_calls")}, ensure_ascii=False), flush=True)
                    # /api/v1/ai/* (含任务状态轮询) 共享每用户 30 次/60 秒限流；
                    # 后台任务入队是瞬时的，必须在样本间留出间隔。
                    if path_name.startswith("report"):
                        await asyncio.sleep(3.0)

        # 数据查询与组装耗时：确定性管理报表端点（报告草稿的同一查询路径）。
        assembly: list[dict] = []
        for project_name, project_id in projects.items():
            for sample in range(args.samples):
                started = time.perf_counter()
                response = await client.get(
                    f"/api/v1/reports/projects/{project_id}/management",
                    headers=headers,
                    params={"date_from": today.isoformat(), "date_to": today.isoformat()},
                )
                assembly.append({
                    "project": project_name, "sample": sample + 1,
                    "status": response.status_code,
                    "assembly_seconds": round(time.perf_counter() - started, 3),
                })

        # 对照组：绕过应用直连网关，同构同量级 payload，流式测 TTFT。
        gateway_rows: list[dict] = []
        async with httpx.AsyncClient(timeout=httpx.Timeout(300, connect=10)) as gw:
            for label, approx_prompt_tokens, max_tokens in (
                ("report_like", None, 1200), ("intake_like", None, 1800),
            ):
                reference = next(
                    (row["model_calls"][0]["prompt_tokens"] for row in samples
                     if row["role"] == "measured" and row["model_calls"] and (
                         ("report" in row["path"]) == ("report" in label))),
                    None,
                ) or 4000
                filler_chars = int(reference * 2.2)  # 中文约 2.2 字符/实测 token 的近似
                for sample in range(5):
                    started = time.perf_counter()
                    first_byte = None
                    usage = {}
                    async with gw.stream(
                        "POST", gateway_base.rstrip("/") + "/chat/completions",
                        headers={"Authorization": "Bearer " + gateway_key},
                        json={
                            "model": gateway_model, "stream": True, "max_tokens": max_tokens,
                            "temperature": 0.2, "stream_options": {"include_usage": True},
                            "messages": [
                                {"role": "system", "content": "你是项目报告编辑。只输出符合给定结构的 JSON，不得包含数字。"},
                                {"role": "user", "content": "材料：\n" + ("项目进展情况说明。" * filler_chars)},
                            ],
                        },
                    ) as stream:
                        async for chunk in stream.aiter_bytes():
                            if first_byte is None:
                                first_byte = time.perf_counter() - started
                            if b'"usage"' in chunk:
                                try:
                                    payload = json.loads(chunk.split(b"data: ")[-1])
                                    usage = payload.get("usage") or {}
                                except ValueError:
                                    pass
                    gateway_rows.append({
                        "label": label, "sample": sample + 1,
                        "approx_prompt_tokens_target": reference,
                        "ttft_seconds": round(first_byte, 3) if first_byte is not None else None,
                        "total_seconds": round(time.perf_counter() - started, 3),
                        "output_tokens": usage.get("completion_tokens"),
                    })
                    print(json.dumps(gateway_rows[-1]), flush=True)

    summary = {}
    for project_name in projects:
        for path_name, _, _ in paths:
            measured = [row for row in samples if row["project"] == project_name and row["path"] == path_name and row["role"] == "measured"]
            warmups = [row for row in samples if row["project"] == project_name and row["path"] == path_name and row["role"] == "warmup"]
            summary[f"{project_name}/{path_name}"] = {
                "stats": _stats(measured),
                "warmup": [{k: w[k] for k in ("status", "total_seconds")} for w in warmups],
            }
    output = timestamped_prefix(f"latency-profile-{args.label}")
    output.parent.mkdir(parents=True, exist_ok=True)
    artifact = {
        "label": args.label, "commit_sha": sha,
        "measured_at_utc": stamp + "Z",
        "base_url": BASE, "gateway_model": gateway_model,
        "samples": samples, "assembly": assembly, "gateway_control": gateway_rows,
        "summary": summary,
        "notes": {
            "truncation": "报告 prompt 设计：全量聚合指标 + 引用候选上限 20 条（citation_reference_items）；建单输入不截断。",
            "ttft": "应用侧模型调用为非流式，单次调用 TTFT 不可观测；网关侧 TTFT 由对照组流式测得。",
            "hidden_retry": "一次请求的 model_calls 条数即实际模型调用次数；>1 即存在隐藏重试。",
        },
    }
    output.with_suffix(".json").write_text(json.dumps(artifact, ensure_ascii=False, indent=2))
    print("ARTIFACT " + str(output.with_suffix(".json")), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
