"""Evaluate duplicates, NL result sets and triage on an isolated fixed corpus.

Synthetic fixtures are labelled explicitly; these results cannot stand in for
business samples or an acceptor's semantic review. No production DB is opened.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import time
import uuid
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from fastapi import HTTPException

from app.ai.schemas import NLQueryRequest
from app.ai.services.analysis_service import AnalysisAIService
from app.ai.services.mutating_service import MutatingAIService
from app.ai.service import AIService
from app.search.router import nl_query
from app.core.database import Base
from app.models.component import Component
from app.models.label import Label
from app.models.project import Project
from app.models.user import User
from app.models.work_item import WorkItem
from app.search.rql import compile_rql, parse
from evals.artifacts import require_artifact_path, timestamped_prefix
from evals.config import load_model_config
from evals.features.runner import SafeEvaluationProvider
from evals.provider import EvaluationProvider, Limits, digest

DATASET = Path(__file__).parents[1] / 'datasets' / 'ai_management_features.json'


def stable_id(name: str) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, 'rdtools-management-eval-v1:' + name)


def load_dataset(path: Path = DATASET) -> dict[str, Any]:
    data = json.loads(path.read_text())
    counts = Counter(row['kind'] for row in data['cases'])
    if counts != {'duplicates': 30, 'nl_query': 40, 'triage': 30}:
        raise ValueError('Expected 30 duplicates, 40 queries, 30 triage cases')
    if len({row['id'] for row in data['cases']}) != 100:
        raise ValueError('Case IDs must be unique')
    if any(row['provenance'] != 'synthetic' for row in data['cases']):
        raise ValueError('This fixed corpus contains synthetic samples only')
    return data


def management_semantic_review(case, output, checks):
    """Rule-based per-case decision with an explicit limit; not human acceptance."""
    if not checks or not all(checks.values()):
        failed = [name for name, passed in checks.items() if not passed]
        return {"passed": False, "reason": "契约检查失败或无可验证输出：" + (", ".join(failed) if failed else "模型/执行失败")}
    if case['kind'] == 'duplicates':
        return {"passed": True, "reason": "期望的重复事项位于前五名且无标注范围外候选；仅验证合成语料 ID/top-5，不判断解释质量。"}
    if case['kind'] == 'nl_query':
        explanation = output.get('explanation') if isinstance(output, dict) else None
        if not isinstance(explanation, str) or not explanation.strip():
            return {"passed": False, "reason": "执行与结果集契约虽通过，但缺少非空解释。"}
        return {"passed": True, "reason": "真实 NL 路由可执行，结果 ID 集与预期相同，且解释非空；解释的业务充分性仍未被证明。"}
    expected = case['expected']
    return {"passed": True, "reason": f"六字段（类型/优先级/负责人/组件/标签/父级）均匹配固定标签，负责人属于项目成员且父级为 epic（{expected['owner']}/{expected['component']}/{expected['parent']}）；未评价标签外理由质量。"}


def summarize(records):
    summary = {}
    latencies = sorted(row['latency_ms'] for row in records)
    calls = [call for row in records for call in row.get('provider_calls', []) if call.get('sent')]
    known_usage = [usage for row in records for usage in row.get('usage', []) if isinstance(usage, dict)]
    for kind in ['duplicates', 'nl_query', 'triage']:
        rows = [row for row in records if row['kind'] == kind]
        summary[kind] = {
            'samples': len(rows), 'execution_completed': sum(row['error'] is None for row in rows),
            'execution_failures': sum(row['error'] is not None for row in rows),
            'passed': sum(all(row['checks'].values()) for row in rows),
            'check_rates': {name: sum(row['checks'].get(name) is True for row in rows)/len(rows)
                            for name in sorted({key for row in rows for key in row['checks']})},
        }
    duplicates = [row for row in records if row['kind'] == 'duplicates']
    relevant = sum(len(row['expected']['expected_ids']) for row in duplicates)
    summary['duplicates']['top5_recall'] = sum(row['metrics'].get('hits_top5', 0) for row in duplicates)/relevant if relevant else None
    summary['duplicates']['false_positives'] = sum(row['metrics'].get('false_positives', 0) for row in duplicates)
    rates = summary['nl_query']['check_rates']
    summary['nl_query']['thresholds_met'] = (summary['nl_query']['samples'] >= 40
        and rates.get('executable', 0) >= .95 and rates.get('exact_result_set', 0) >= .8)
    summary['cases'] = len(records)
    summary['latency_p50_ms'] = latencies[(len(latencies) - 1) // 2] if latencies else None
    summary['latency_p95_ms'] = latencies[max(0, (95 * len(latencies) + 99) // 100 - 1)] if latencies else None
    summary['model_calls_attempted'] = len(calls)
    summary['usage_known_calls'] = len(known_usage)
    summary['usage_unknown_calls'] = len(calls) - len(known_usage)
    summary['known_tokens'] = {key: sum(usage.get(key, 0) for usage in known_usage)
                               for key in ('prompt_tokens', 'completion_tokens', 'total_tokens')}
    summary['total_tokens'] = summary['known_tokens']['total_tokens'] if known_usage and len(known_usage) == len(calls) else None
    summary['contract_passed'] = sum(bool(row['checks']) and all(row['checks'].values()) for row in records)
    summary['contract_pass_rate'] = summary['contract_passed'] / len(records) if records else None
    summary['contract_and_semantic_passed'] = sum(bool(row['checks']) and all(row['checks'].values()) and row['semantic_review']['passed'] for row in records)
    summary['contract_and_semantic_pass_rate'] = summary['contract_and_semantic_passed'] / len(records) if records else None
    summary['rejected_case_ids'] = [row['case_id'] for row in records if not row['checks'] or not all(row['checks'].values())]
    summary['semantic_rejected_case_ids'] = [row['case_id'] for row in records if not row['semantic_review']['passed']]
    summary['contract_and_semantic_rejected_case_ids'] = [row['case_id'] for row in records if not (row['checks'] and all(row['checks'].values()) and row['semantic_review']['passed'])]
    summary['repair_mechanism'] = 'none; post-repair metrics equal first-attempt metrics'
    summary['post_repair_contract_passed'] = summary['contract_passed']
    summary['post_repair_contract_pass_rate'] = summary['contract_pass_rate']
    summary['post_repair_contract_and_semantic_passed'] = summary['contract_and_semantic_passed']
    summary['post_repair_contract_and_semantic_pass_rate'] = summary['contract_and_semantic_pass_rate']
    summary['automatic_repair'] = 'not supported; first and post-repair metrics are identical'
    return summary


def scoped_rql(rql: str, key: str) -> str:
    """Mirror the router's mandatory scope, including an ORDER BY clause."""
    order = re.search(r'\s+ORDER\s+BY\s+', rql, re.IGNORECASE)
    where = rql[:order.start()] if order else rql
    suffix = rql[order.start():].strip() if order else ''
    return f"({where.strip()}) AND project = '{key}' {suffix}".strip()


async def execute_case(case, db, user, project, provider, owners, key_by_id):
    safe = SafeEvaluationProvider(provider)
    kind = case['kind']
    if kind == 'duplicates':
        output = await MutatingAIService(provider=safe, db=db).detect_duplicates(case['input'], str(project.id))
        # Product suggestions preserve model ordering. Report top 5, not all hits.
        candidates = output['duplicates'][:5]
        ranked_ids = [key_by_id.get(row['id'], 'unknown') for row in candidates]
        expected = set(case['expected_ids'])
        hits = len(set(ranked_ids) & expected)
        false_positives = len(set(ranked_ids) - expected)
        checks = {'expected_matches_in_top5': hits == len(expected), 'no_false_positive': false_positives == 0}
        metrics = {'relevant': len(expected), 'hits_top5': hits, 'false_positives': false_positives}
    elif kind == 'nl_query':
        # Call the actual route, including field guide, validation and scope.
        executable = False
        actual: set[str] = set()
        try:
            response = await nl_query(NLQueryRequest(query=case['input'], project_id=project.id),
                                      db=db, current_user=user, ai_service=AIService(provider=safe))
            payload = response['data']
            actual = {str(row.id) for row in payload['items']}
            output = {key: payload[key] for key in ('rql', 'explanation', 'confidence', 'total')}
            executable = True
        except HTTPException as exc:
            output = {'validation_status': exc.status_code, 'validation_detail': exc.detail}
        expected_stmt = compile_rql(parse(scoped_rql(case['expected_rql'], project.key)), user)
        expected_ids = {str(row.id) for row in (await db.scalars(expected_stmt)).all()}
        checks = {'executable': executable, 'exact_result_set': executable and actual == expected_ids,
                  'scope_preserved': all(row in key_by_id for row in actual),
                  'explanation_nonempty': isinstance(output.get('explanation'), str) and bool(output['explanation'].strip())}
        metrics = {'expected_ids': sorted(expected_ids), 'actual_ids': sorted(actual)}
    else:
        expected = case['expected']
        if not all(key in expected for key in ('component', 'labels', 'parent')):
            raise ValueError('Triage cases must carry six-field expectations (type/priority/owner/component/labels/parent)')
        component_rows = (await db.scalars(
            select(Component).where(Component.project_id == project.id).order_by(Component.name)
        )).all()
        label_rows = (await db.scalars(
            select(Label).where(Label.project_id == project.id).order_by(Label.name)
        )).all()
        parent_rows = (await db.scalars(
            select(WorkItem).where(
                WorkItem.project_id == project.id, WorkItem.type == 'epic'
            ).order_by(WorkItem.number)
        )).all()
        members = [{'user_id': str(owner.id), 'name': name, 'role': 'developer'} for name, owner in owners.items()]
        output = await AnalysisAIService(provider=safe).suggest_triage(
            case['input'],
            json.dumps(members, ensure_ascii=False),
            json.dumps([{'component_id': str(row.id), 'name': row.name} for row in component_rows], ensure_ascii=False),
            json.dumps([{'label_id': str(row.id), 'name': row.name} for row in label_rows], ensure_ascii=False),
            json.dumps([{'parent_id': str(row.id), 'title': row.title, 'type': row.type} for row in parent_rows], ensure_ascii=False),
        )
        component_by_name = {row.name: row for row in component_rows}
        label_by_name = {row.name: row for row in label_rows}
        parent_by_title = {row.title: row for row in parent_rows}
        expected_component = component_by_name.get(expected['component'])
        if expected_component is None:
            raise ValueError(f"Unknown expected component: {expected['component']}")
        expected_label_ids = set()
        for name in expected['labels']:
            row = label_by_name.get(name)
            if row is None:
                raise ValueError(f'Unknown expected label: {name}')
            expected_label_ids.add(str(row.id))
        actual_label_ids = {str(raw) for raw in (output.get('suggested_label_ids') or [])}
        expected_parent = parent_by_title.get(expected['parent'])
        if expected_parent is None:
            raise ValueError(f"Unknown expected parent: {expected['parent']}")
        suggested_parent = output.get('suggested_parent_id')
        parent_row = next((row for row in parent_rows if str(row.id) == str(suggested_parent)), None)
        checks = {'type_correct': output.get('suggested_type') == expected['type'],
                  'priority_correct': output.get('suggested_priority') == expected['priority'],
                  'owner_correct': output.get('best_match') == str(owners[expected['owner']].id),
                  'owner_in_project': output.get('best_match') in {str(owner.id) for owner in owners.values()},
                  'component_correct': str(output.get('suggested_component_id') or '') == str(expected_component.id),
                  'labels_correct': actual_label_ids == expected_label_ids,
                  'parent_correct': str(suggested_parent or '') == str(expected_parent.id),
                  'parent_is_epic': parent_row is not None}
        metrics = {}
    return output, checks, metrics


async def run_suite(data, provider):
    engine = create_async_engine('sqlite+aiosqlite:///:memory:')
    records = []
    consecutive_auth_failures = 0
    auth_blocked = False
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            owners = {name: User(id=stable_id(name), username=f'eval-{n}', email=f'eval-{n}@example.test',
                                 full_name=name, role='admin' if n == 0 else 'developer')
                      for n, name in enumerate(['前端负责人', '后端负责人', '测试负责人'])}
            user = owners['前端负责人']
            project = Project(id=stable_id('project'), key='EVAL', name='Synthetic evaluation', owner_id=user.id)
            hidden = Project(id=stable_id('other'), key='OTHER', name='Scope canary', owner_id=user.id)
            db.add_all([*owners.values(), project, hidden])
            await db.flush()
            key_by_id = {}
            for n, row in enumerate(data['corpus']):
                item_id = stable_id(row['id']); key_by_id[str(item_id)] = row['id']
                db.add(WorkItem(id=item_id, project_id=project.id, number=n+1, reporter_id=user.id,
                                title=row['title'], type=row['type'], status=row['status'], priority=row['priority']))
                db.add(WorkItem(id=stable_id('hidden-' + row['id']), project_id=hidden.id, number=n+1,
                                reporter_id=user.id, title=row['title'], type=row['type'],
                                status=row['status'], priority=row['priority']))
            await db.flush()
            # Six-field triage fixtures: components, labels and epic parents (R4-T01).
            for name in ['支付', '通知', '报表']:
                db.add(Component(id=stable_id('component:' + name), project_id=project.id, name=name))
            for name in ['登录', '性能', '体验', '安全', '通知', '报表']:
                db.add(Label(id=stable_id('label:' + name), project_id=project.id, name=name, name_lower=name.lower()))
            for n, title in enumerate(['支付平台', '数据平台', '移动端']):
                db.add(WorkItem(id=stable_id('epic:' + title), project_id=project.id, number=100 + n + 1,
                                reporter_id=user.id, title=title, type='epic',
                                status='needs_triage', priority='medium'))
                key_by_id[str(stable_id('epic:' + title))] = 'epic:' + title
            await db.flush()
            before = await db.scalar(select(func.count()).select_from(WorkItem))
            for case in data['cases']:
                started = time.perf_counter(); error = None; output = {}; checks = {}; metrics = {}
                call_count = len(provider.calls)
                try:
                    if auth_blocked:
                        raise RuntimeError("provider_auth_unavailable_not_attempted")
                    output, checks, metrics = await execute_case(case, db, user, project, provider, owners, key_by_id)
                except Exception as exc:
                    error = 'provider_auth_unavailable_not_attempted' if auth_blocked else type(exc).__name__
                    checks = {'execution_succeeded': False}
                calls = provider.calls[call_count:]
                auth_failed = any(call.get("upstream_reason") == "auth_unavailable" for call in calls)
                consecutive_auth_failures = consecutive_auth_failures + 1 if auth_failed else 0
                auth_blocked = auth_blocked or consecutive_auth_failures >= 3
                semantic_review = management_semantic_review(case, output, checks)
                records.append({'case_id': case['id'], 'kind': case['kind'], 'input': case['input'],
                                'model': provider.model,
                                'reported_models': sorted({call.get('served_model') for call in calls if call.get('served_model')}),
                                'expected': {k: v for k, v in case.items() if k.startswith('expected')},
                                'semantic_review': semantic_review,
                                'checks': checks, 'metrics': metrics, 'error': error,
                                'latency_ms': round((time.perf_counter()-started)*1000),
                                'output': provider.redact(output),
                                'usage': [call.get('usage') for call in calls],
                                'provider_calls': [{key: call.get(key) for key in ('status', 'sent', 'error', 'http_status', 'upstream_reason', 'served_model', 'finish_reason', 'max_tokens', 'raw_response', 'reasoning_effort', 'response_format_type')} for call in calls],
                                'human_review': 'pending' if error is None else 'not_applicable'})
                print(f"{case['id']}: {'PASS' if all(checks.values()) else 'FAIL'}", flush=True)
            unchanged = before == await db.scalar(select(func.count()).select_from(WorkItem))
            summary = summarize(records)
            return {'date': datetime.now(UTC).isoformat(), 'mode': 'live', 'model': provider.model,
                    'configured_model': provider.model,
                    'served_models': sorted({call.get('served_model') for row in records
                                             for call in row['provider_calls'] if call.get('served_model')}),
                    'dataset_hash': digest(data), 'dataset': data,
                    'prompt_hash': digest((Path(__file__).parents[2] / 'app/ai/prompts.yaml').read_text()),
                    'provider_auth_blocked': auth_blocked, 'provenance': 'synthetic', 'database': 'isolated in-memory SQLite',
                    'no_formal_writes': unchanged, 'summary': summary, 'cost_usd': None,
                    'cost_status': 'unknown_no_verified_gateway_pricing', 'cases': records}
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, help='Report prefix; defaults to eval-artifacts/')
    parser.add_argument('--resume-from', type=Path, help='Reuse unchanged feature results from a matching report')
    parser.add_argument('--rerun-failed-only', action='store_true', help='Keep successful case evidence and retry failures only')
    parser.add_argument('--rerun-kinds', default='duplicates,triage')
    args = parser.parse_args(argv)
    output = require_artifact_path(args.output) if args.output else timestamped_prefix('management-ai-eval')
    targets = [output.with_suffix(suffix) for suffix in ['.json', '.md']]
    if any(path.exists() for path in targets):
        parser.error('Report exists; choose a new path to preserve history')
    data = load_dataset(); config = load_model_config()
    previous = json.loads(args.resume_from.read_text()) if args.resume_from else None
    kinds = set(args.rerun_kinds.split(','))
    if not kinds <= {'duplicates', 'nl_query', 'triage'}:
        parser.error('Unknown feature kind')
    if previous and (previous['model'] != config.model or previous['dataset_hash'] != digest(data)):
        parser.error('Resume requires identical model and dataset')
    failed = {row['case_id'] for row in previous['cases'] if row['error'] is not None or not all(row['checks'].values())} if previous else set()
    selected = {**data, 'cases': [case for case in data['cases'] if not previous or (case['kind'] in kinds and (not args.rerun_failed_only or case['id'] in failed))]}

    async def run():
        async with EvaluationProvider(config, Limits(max_calls=100, max_output_tokens=3072)) as provider:
            return await run_suite(selected, provider)

    report = asyncio.run(run())
    if previous:
        old = {row['case_id']: row for row in previous['cases']}
        new = {row['case_id']: row for row in report['cases']}
        for row in new.values():
            row['prior_attempts'] = [old[row['case_id']]]
        report['cases'] = [new.get(case['id'], {**old[case['id']], 'evidence_source': str(args.resume_from)}) for case in data['cases']]
        report['summary'] = summarize(report['cases'])
        report.update(dataset=data, dataset_hash=digest(data), resume_from=str(args.resume_from),
                      reused_case_ids=[row['case_id'] for row in report['cases'] if row['case_id'] not in new])
    report['configured_model'] = report.get('configured_model', config.model)
    report['summary']['automatic_repair'] = 'not supported; first and post-repair values are identical'
    report['served_models'] = sorted({model for row in report['cases'] for model in row.get('reported_models', [])})
    for target in targets:
        require_artifact_path(target)
    targets[0].parent.mkdir(parents=True, exist_ok=True)
    targets[0].write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n')
    lines = ['# 项目管理 AI 真实模型专项评测', '', f"配置模型：`{report['configured_model']}`；报告模型：`{report['model']}`；服务端模型：`{', '.join(report['served_models']) or '未报告'}`。100 条固定合成样本；真实业务样本与人工验收仍待完成。",
             '', '费用未知；数据位于隔离内存 SQLite；未采纳正式事项。',
             '评测器无管理类自动修复机制；修复后与首次相同，没有额外重试。',
             f"P50/P95 延迟：{report['summary']['latency_p50_ms']} / {report['summary']['latency_p95_ms']} ms；已知 token：{report['summary']['known_tokens']}；总 token：{report['summary']['total_tokens']}。",
             f"首次契约通过：{report['summary']['contract_passed']}/{report['summary']['cases']}；修复后相同。契约+语义：{report['summary']['contract_and_semantic_passed']}/{report['summary']['cases']}；修复后相同。拒绝样例：{', '.join(report['summary']['rejected_case_ids']) or '无'}；契约+语义拒绝：{', '.join(report['summary']['contract_and_semantic_rejected_case_ids']) or '无'}。",
             '逐例语义理由是固定合成数据上的规则判断，不是独立人工或团队验收。', '', '## 指标', '', '```json',
             json.dumps(report['summary'], ensure_ascii=False, indent=2), '```', '', '## 逐例结果', '',
             '| 样本 | 未通过检查 | 错误 | 契约+语义 | 语义判定理由 | 人工审阅 |', '|---|---|---|---|---|---|']
    for row in report['cases']:
        failed = ', '.join(k for k,v in row['checks'].items() if not v) or '—'
        decision = '通过' if row['semantic_review']['passed'] and all(row['checks'].values()) else '拒绝'
        reason = row['semantic_review']['reason'].replace('|', '\\|')
        lines.append(f"| {row['case_id']} | {failed} | {row['error'] or '—'} | {decision} | {reason} | {'pending' if row['human_review'] == 'pending' else 'not applicable'} |")
    targets[1].write_text('\n'.join(lines)+'\n')
    print(json.dumps(report['summary'], ensure_ascii=False))
    return 0 if report['no_formal_writes'] and report['summary']['contract_passed'] == report['summary']['cases'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
