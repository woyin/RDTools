import React from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import App from '../App';
import { navigationGroups } from '../lib/navigation';

vi.mock('../hooks/useFeatures', () => ({
  default: () => ({ features: null }),
}));

vi.mock('../layouts/MainLayout', async () => {
  const { Outlet } = await import('react-router-dom');
  return { default: () => <Outlet /> };
});

vi.mock('../pages/Workspace', () => ({ default: () => <div>workspace-page</div> }));
vi.mock('../pages/Login', () => ({ default: () => <div>login-page</div> }));
vi.mock('../pages/ProjectWizard', () => ({ default: () => <div>project-wizard-page</div> }));
vi.mock('../pages/ProcessTemplates', () => ({ default: () => <div>process-templates-page</div> }));
vi.mock('../pages/Enterprise', () => ({ default: () => <div>enterprise-page</div> }));
vi.mock('../pages/AuditLogs', () => ({ default: () => <div>audit-logs-page</div> }));
vi.mock('../pages/Anomalies', () => ({ default: () => <div>anomalies-page</div> }));
vi.mock('../pages/SystemHealth', () => ({ default: () => <div>system-health-page</div> }));

function renderAt(path) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

describe('E21-E28 integration routes', () => {
  beforeEach(() => {
    localStorage.setItem('token', 'test-token');
  });

  const cases = [
    ['/projects/wizard', 'project-wizard-page'],
    ['/process-templates', 'process-templates-page'],
    ['/enterprise', 'enterprise-page'],
    ['/audit-logs', 'audit-logs-page'],
    ['/anomalies', 'anomalies-page'],
    ['/system-health', 'system-health-page'],
  ];

  it.each(cases)('resolves %s to its page component', async (path, marker) => {
    renderAt(path);
    expect(await screen.findByText(marker)).toBeInTheDocument();
  });

  it('keeps the existing /projects list route separate from the wizard route', async () => {
    renderAt('/projects/wizard');
    expect(await screen.findByText('project-wizard-page')).toBeInTheDocument();
    expect(screen.queryByText('workspace-page')).not.toBeInTheDocument();
  });

  it('redirects unknown paths back to the workspace', async () => {
    renderAt('/not-a-real-route');
    expect(await screen.findByText('workspace-page')).toBeInTheDocument();
  });

  it('redirects unauthenticated visitors to /login', async () => {
    localStorage.removeItem('token');
    renderAt('/process-templates');
    expect(await screen.findByText('login-page')).toBeInTheDocument();
    expect(screen.queryByText('process-templates-page')).not.toBeInTheDocument();
  });
});

describe('E21-E28 navigation entries', () => {
  const items = navigationGroups.flatMap((group) =>
    group.items.map((item) => ({ ...item, group: group.label })),
  );
  const byHref = (href) => items.find((item) => item.href === href);

  const expected = [
    ['/process-templates', '企业流程模板', '协作', true],
    ['/enterprise', '组织与隔离', '管理', true],
    ['/audit-logs', '审计日志', '管理', true],
    ['/anomalies', '异常中心', '管理', false],
    ['/system-health', '系统健康', '管理', true],
  ];

  it.each(expected)('exposes %s in the %s group', (href, name, group, adminOnly) => {
    const item = byHref(href);
    expect(item, `navigation item ${href}`).toBeTruthy();
    expect(item.name).toBe(name);
    expect(item.group).toBe(group);
    expect(Boolean(item.adminOnly)).toBe(adminOnly);
    expect(item.module).toBeUndefined();
  });

  it('keeps the new entries out of the optional-module set', () => {
    const modules = items.filter((item) => item.module).map((item) => item.module);
    expect(modules).not.toContain('process_templates');
    expect(modules).not.toContain('enterprise');
    expect(modules).not.toContain('audit_logs');
    expect(modules).not.toContain('anomalies');
    expect(modules).not.toContain('system_health');
  });
});
