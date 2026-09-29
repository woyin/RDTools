import { describe, it, expect } from 'vitest';
import { navigationGroups, filterNavigation } from '../../lib/navigation';

const ALL_OFF = Object.fromEntries(
  [
    'insights',
    'repos',
    'traceability',
    'gantt',
    'lean_kanban',
    'ai_agent',
    'ai_sdlc',
    'five_whys',
    'value_map',
    'pm_assessment',
    'processes',
    'defect_analysis',
    'custom_dashboard',
    'metrics',
  ].map((name) => [name, false]),
);

const allModules = navigationGroups.flatMap((g) => g.items.filter((i) => i.module).map((i) => i.module));

describe('filterNavigation (JR-B01)', () => {
  it('defines exactly the 14 optional modules', () => {
    expect(allModules.sort()).toEqual(
      [
        'insights',
        'repos',
        'traceability',
        'gantt',
        'lean_kanban',
        'ai_agent',
        'ai_sdlc',
        'five_whys',
        'value_map',
        'pm_assessment',
        'processes',
        'defect_analysis',
        'custom_dashboard',
        'metrics',
      ].sort(),
    );
  });

  it('hides every optional module when its flag is false', () => {
    const filtered = filterNavigation(navigationGroups, ALL_OFF);
    const names = filtered.flatMap((g) => g.items.map((i) => i.name));
    expect(names).not.toContain('洞察');
    expect(names).not.toContain('代码');
    expect(names).not.toContain('追踪矩阵');
    expect(names).not.toContain('甘特图');
    expect(names).not.toContain('精益看板');
    expect(names).not.toContain('AI Agent');
    expect(names).not.toContain('AI SDLC');
    expect(names).not.toContain('五问法');
    expect(names).not.toContain('价值地图');
    expect(names).not.toContain('PM考核');
    expect(names).not.toContain('流程管理');
    expect(names).not.toContain('缺陷分析');
    expect(names).not.toContain('自定义看板');
    expect(names).not.toContain('开发指标');
  });

  it('keeps core modules when optional modules are off', () => {
    const filtered = filterNavigation(navigationGroups, ALL_OFF);
    const names = filtered.flatMap((g) => g.items.map((i) => i.name));
    for (const core of ['工作台', '仪表盘', '事项池', '计划', '验证', '测试执行', '发布', '知识', '项目', '审批中心', 'AI助手']) {
      expect(names).toContain(core);
    }
  });

  it('restores navigation items once the feature flag is enabled', () => {
    const enabled = { ...ALL_OFF, insights: true, repos: true };
    const names = filterNavigation(navigationGroups, enabled).flatMap((g) => g.items.map((i) => i.name));
    expect(names).toContain('洞察');
    expect(names).toContain('代码');
    expect(names).not.toContain('追踪矩阵');
  });

  it('keeps module items visible while features are unknown (null)', () => {
    const names = filterNavigation(navigationGroups, null).flatMap((g) => g.items.map((i) => i.name));
    expect(names).toContain('洞察');
    expect(names).toContain('五问法');
  });

  it('keeps module items visible for undefined flags', () => {
    const names = filterNavigation(navigationGroups, {}).flatMap((g) => g.items.map((i) => i.name));
    expect(names).toContain('开发指标');
  });

  it('drops groups that become empty', () => {
    const groups = [
      { label: 'A', items: [{ name: 'x', href: '/x', icon: 'chart', module: 'insights' }] },
      { label: 'B', items: [{ name: 'y', href: '/y', icon: 'file' }] },
    ];
    const filtered = filterNavigation(groups, { insights: false });
    expect(filtered.map((g) => g.label)).toEqual(['B']);
  });
});
