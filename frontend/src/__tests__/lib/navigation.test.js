import { describe, it, expect } from 'vitest';
import { navigationGroups, filterNavigation } from '../../lib/navigation';

const ALL_OFF = Object.fromEntries(
  [
    'insights',
    'repos',
    'traceability',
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
  it('defines exactly the 13 optional modules', () => {
    expect(allModules.sort()).toEqual(
      [
        'insights',
        'repos',
        'traceability',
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
    expect(names).toContain('时间线');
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
    for (const core of ['工作台', '仪表盘', '事项池', '计划', '时间线', '验证', '测试执行', '发布', '知识', '项目', '审批中心', 'AI助手']) {
      expect(names).toContain(core);
    }
  });

  it('exposes the notification center to every member (not the admin group)', () => {
    const item = navigationGroups
      .flatMap((g) => g.items.map((i) => ({ ...i, group: g.label })))
      .find((i) => i.href === '/notifications');
    expect(item, '通知中心 stays in the navigation').toBeTruthy();
    expect(item.name).toBe('通知中心');
    expect(item.group).not.toBe('管理');
    expect(item.adminOnly).toBeFalsy();
    expect(item.module).toBeUndefined();
    // The sidebar hides the whole 管理 group for non-admins, so a member
    // sees 通知中心 only while it lives outside that group.
    const memberVisible = filterNavigation(
      navigationGroups.map((g) => (g.label === '管理' ? { ...g, items: [] } : g)),
      ALL_OFF,
    ).flatMap((g) => g.items.map((i) => i.name));
    expect(memberVisible).toContain('通知中心');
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
