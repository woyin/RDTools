"""Derive trusted generation controls without interpreting arbitrary business prose."""
from __future__ import annotations

import re
from copy import deepcopy

_CONTROL_SUFFIXES = (
    '请保留原意，不要补充未说明的业务规则。',
    '不要新增原文未要求的行为。',
    '事实不足时提出问题，不能违反父子层级规则。',
    '未说明负责人和工时，不得估填。',
)


def _business_text(text: str) -> str:
    patterns = (
        r'^请创建一条事项，.*?需求事实：',
        r'^请完善以下需求并指出待确认事项：',
        r'^请把较大事项拆成恰好\s*\d+\s*条可执行子事项：',
        r'^请?拆成恰好\s*\d+\s*条(?:可执行)?子事项：',
    )
    for pattern in patterns:
        text = re.sub(pattern, '', text, count=1)
    for suffix in _CONTROL_SUFFIXES:
        text = text.replace(suffix, '')
    return text.strip(' 。；;\n')


def _split_units_by_number(raw: str, shared: list[str]) -> list[dict]:
    """Parse explicit numbered sub-items; an unnumbered list yields no units."""
    matches = list(re.finditer(r'(?:^|[。；;]\s*)(\d+)\.\s*', raw))
    if not matches or [m.group(1) for m in matches] != [str(i + 1) for i in range(len(matches))]:
        return []
    units = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(raw)
        units.append(_numbered_unit(raw, match.end(), end, index, shared))
    return units


def _numbered_unit(raw: str, start: int, end: int, index: int, shared: list[str]) -> dict:
    """Build one sub-item, lifting its explicit fields and shared context out."""
    text = raw[start:end]
    fields = re.search(r'[（(]类别\s*(\w+)[，,]\s*优先级\s*(\w+)[）)]', text)
    explicit = {'type': fields[1], 'priority': fields[2]} if fields else {}
    if fields:
        text = text[:fields.start()] + text[fields.end():]
    text = _business_text(text)
    for marker in ('例外：', '讨论中'):
        if marker in text:
            text, context = text.split(marker, 1)
            shared.append(marker + context)
    return {'id': f'source-{index + 1}', 'text': text.strip(' 。；;'), 'fields': explicit}


def _single_unit(raw: str, kind: str) -> dict:
    """Fall back to one unit built from the whole request."""
    explicit = {}
    if kind == 'create' and raw.startswith('请创建一条事项'):
        for field, pattern in (('type', r'类别明确为\s*(\w+)'), ('priority', r'优先级明确为\s*(\w+)')):
            match = re.search(pattern, raw)
            if match:
                explicit[field] = match[1]
    return {'id': 'source-1', 'text': _business_text(raw), 'fields': explicit}


def _strip_withdrawals(units: list[dict], background: list[str]) -> None:
    """Only an explicit withdrawal is background; disputed prose stays business."""
    for unit in units:
        unit['text'] = re.sub(r'(?:[，,；;]\s*)?((?:早期|原先|此前)[^。；;]*?已撤回)',
                              lambda match: background.append(match[1]) or '', unit['text'])


def _append_existing_business(item: dict, business: list[str]) -> None:
    """Quote existing trusted business fields, never operational ones."""
    for field in ('title', 'acceptance_criteria', 'risk', 'execution_constraints'):
        value = item.get(field)
        if isinstance(value, str) and value.strip():
            business.append(_business_text(value))


def generation_spec(source: dict, kind: str) -> dict:
    """Only explicit input syntax supplies counts/fields; other prose stays intact."""
    item = source.get('work_item') or {}
    raw = source.get('raw_text', item.get('description') or item.get('title') or '')
    shared: list[str] = []
    background: list[str] = []
    units = (
        _split_units_by_number(raw, shared)
        if kind == 'create' and '每项各建一条事项' in raw
        else []
    )
    if not units:
        units = [_single_unit(raw, kind)]
    _strip_withdrawals(units, background)
    business = [u['text'] for u in units if u['text']]
    if kind != 'create':
        _append_existing_business(item, business)
    if source.get('project_context'):
        shared.append(source['project_context'])
    business += shared
    return {'revision': 4, 'operation': kind, 'source_units': units,
            'shared_context': shared, 'background_decisions': background, 'business_sources': business,
            'required_count': len(units) if kind == 'create' and (len(units) > 1 or raw.startswith('请创建一条事项')) else None,
            'field_metadata': {key: deepcopy(value) for key, value in item.items() if key in {'type', 'priority', 'revision', 'id'}}}


def resolve_source_path(source: dict, path: str):
    """Source field bindings point only to original trusted scalar fields."""
    allowed = {'work_item.type', 'work_item.priority', 'work_item.revision', 'work_item.id'}
    if path not in allowed:
        raise ValueError('unsupported_source_path')
    value = source
    for key in path.split('.'):
        if not isinstance(value, dict) or key not in value:
            raise ValueError('missing_source_path')
        value = value[key]
    return value
