"""Render the Markdown task cards from tasks.json; --check never writes."""
from pathlib import Path
import argparse
import json
import sys

p = Path(__file__).resolve().parent
d = json.loads((p / "tasks.json").read_text())
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--check", action="store_true")
args = parser.parse_args()
ids = {task["id"] for task in d["tasks"]}
assert len(ids) == len(d["tasks"]) == d["task_count"], "task count or IDs mismatch"
active = {task["id"] for task in d["tasks"] if task["status"] != "out_of_scope"}
assert len(active) == d["active_task_count"]
order = d["execution_order"]
assert len(order) == len(set(order)) and set(order) == active
positions = {task_id: n for n, task_id in enumerate(order)}
for task in d["tasks"]:
    assert task["status"] in d["status_values"]
    assert set(task["depends_on"]) <= ids
    if task["id"] in active:
        for dependency in task["depends_on"]:
            assert dependency in active, (task["id"], dependency)
            assert positions[dependency] < positions[task["id"]], (task["id"], dependency)

lines=['# RDTools 实施任务卡','','修订日期：2026-10-01。本文件由 [tasks.json](tasks.json) 同源生成；状态以 JSON 为准。历史状态未因规划修订升级。顺序与门禁见[计划总览](README.md)，边界见[产品范围](product-scope.md)。','','## 任务总览','','| ID | 阶段 | 优先级 | 状态 | 标题 | 依赖 |','|---|---|---|---|---|---|']
for t in d['tasks']:
 lines.append('| ['+t['id']+'](#'+t['id'].lower()+') | '+t['delivery_stage']+' | '+t['priority']+' | '+t['status']+' | '+t['title']+' | '+(', '.join(t['depends_on']) or '—')+' |')
for m,label in d['milestones'].items():
 lines+=['','## '+m+' '+label]
 for t in d['tasks']:
  if t['milestone']!=m:continue
  lines+=['','### '+t['id'],'','**'+t['title']+'**','',f"规模：{t['size']}；执行者：{'开发 Agent' if t['owner']=='agent' else '团队与验收人'}；状态：{t['status']}；优先级：{t['priority']}；阶段：{t['delivery_stage']}。",'', '依赖：'+(', '.join(t['depends_on']) or '无')+'。','','范围：'+'；'.join(t['scope'])+'。','','设计：'+t['design'],'','验收标准：','']
  lines+=['- '+x for x in t['acceptance']]
  lines+=['','门禁：'+', '.join(t['verification']['gates'])+'。','', '测试或验证入口：'+'；'.join(t['verification']['tests'])+'。','','回退：'+t['rollback'],'','建议提交信息：`'+t['suggested_commit']+'`。']
  if t.get('planning_note'):lines+=['','计划说明：'+t['planning_note']]

rendered = "\n".join(lines) + "\n"
target = p / "tasks.md"
if args.check:
    if target.read_text() != rendered:
        print("tasks.md differs from tasks.json; run render-tasks.py")
        sys.exit(1)
    print(f"Task cards and dependency order verified: {len(ids)} total, {len(active)} active")
else:
    target.write_text(rendered)
    print(f"Rendered {len(ids)} task cards")
