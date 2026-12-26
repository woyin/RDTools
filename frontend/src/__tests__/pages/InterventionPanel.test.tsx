import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import InterventionPanel from '../../components/InterventionPanel';
import api from '../../api/client';

vi.mock('../../api/client', () => ({
  default: { get: vi.fn(), post: vi.fn(), put: vi.fn() },
}));

const mockedGet = vi.mocked(api.get);
const mockedPost = vi.mocked(api.post);
const mockedPut = vi.mocked(api.put);

function intervention(overrides: Record<string, unknown> = {}) {
  return {
    id: 'risk-1',
    risk_id: 'risk-1',
    project_id: 'proj-1',
    fingerprint: 'waiting:wi-1',
    kind: 'waiting',
    kind_label: '长时间等待',
    work_item_id: 'wi-1',
    work_item_title: '支付回调幂等改造',
    severity: 'critical',
    state: 'escalated',
    status: 'active',
    reasons: ['等待超过 7 天'],
    waiting_days: 9.5,
    transition_count: 2,
    rework_count: 1,
    owner_id: 'user-1',
    reporter_id: 'user-2',
    detected_at: '2026-01-01T00:00:00Z',
    last_seen_at: '2026-01-02T00:00:00Z',
    notified_recipients: ['user-1'],
    escalated_recipients: ['owner-1'],
    scan_count: 2,
    ...overrides,
  };
}

function scanResult(overrides: Record<string, unknown> = {}) {
  return {
    project_id: 'proj-1',
    dry_run: true,
    generated_at: '2026-01-03T00:00:00Z',
    created: 1,
    updated: 0,
    recovered: 1,
    notifications: 1,
    escalations: 1,
    findings: [intervention()],
    recovered_items: [
      intervention({
        id: 'risk-2',
        risk_id: 'risk-2',
        state: 'recovered',
        status: 'resolved',
        recovered_at: '2026-01-03T00:00:00Z',
        outcome: 'recovered_without_retrospective',
        work_item_title: '已恢复事项',
      }),
    ],
    auto_scan: { enabled: false, interval_minutes: 60 },
    ...overrides,
  };
}

function mockLoad(options: {
  items?: unknown[];
  config?: unknown;
  listError?: unknown;
  configError?: unknown;
} = {}) {
  mockedGet.mockImplementation((url: string) => {
    if (url.endsWith('/interventions/config')) {
      if (options.configError) return Promise.reject(options.configError);
      return Promise.resolve({
        data: options.config ?? { enabled: true, interval_minutes: 30, last_scan_at: '2026-01-02T00:00:00Z' },
      });
    }
    if (url.endsWith('/interventions')) {
      if (options.listError) return Promise.reject(options.listError);
      return Promise.resolve({ data: options.items ?? [intervention()] });
    }
    return Promise.reject(new Error(`unexpected url ${url}`));
  });
}

function renderPanel(projectId = 'proj-1') {
  return render(
    <MemoryRouter>
      <InterventionPanel projectId={projectId} />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe('InterventionPanel', () => {
  it('renders list, escalation and recovery tracking, and links work items', async () => {
    mockLoad({
      items: [
        intervention(),
        intervention({
          id: 'risk-2',
          risk_id: 'risk-2',
          work_item_id: 'wi-2',
          work_item_title: '已恢复事项',
          state: 'recovered',
          status: 'resolved',
          recovered_at: '2026-01-03T00:00:00Z',
          outcome: 'recovered_after_retrospective',
          retrospective_work_item_id: 'wi-retro',
        }),
      ],
    });
    renderPanel();

    expect(await screen.findByRole('link', { name: '支付回调幂等改造' })).toHaveAttribute(
      'href',
      '/work-items?focus=wi-1',
    );
    expect(screen.getAllByText('等待超过 7 天').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText(/升级接收人：owner-1/).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText(/已提醒：user-1/).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('已升级').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/恢复时间：/)).toBeInTheDocument();
    expect(screen.getByText(/复盘后恢复/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: '定位复盘事项' })).toHaveAttribute(
      'href',
      '/work-items?focus=wi-retro',
    );
    const calls = mockedGet.mock.calls.map(([url]) => url);
    expect(calls).toContain('/ai-governance/projects/proj-1/interventions');
    expect(calls).toContain('/ai-governance/projects/proj-1/interventions/config');
  });

  it('runs a dry-run scan without confirmation and shows summary', async () => {
    mockLoad();
    mockedPost.mockResolvedValue({ data: scanResult() });
    const user = userEvent.setup();
    renderPanel();
    await screen.findByRole('link', { name: '支付回调幂等改造' });

    await user.click(screen.getByRole('button', { name: /试运行扫描/ }));
    expect(await screen.findByText(/试运行结果（未写入任何数据）/)).toBeInTheDocument();
    expect(mockedPost).toHaveBeenCalledWith('/ai-governance/projects/proj-1/interventions/scan', {
      dry_run: true,
    });
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(screen.getByText('恢复追踪')).toBeInTheDocument();
  });

  it('requires second confirmation before actual scan and refreshes list', async () => {
    mockLoad();
    mockedPost.mockResolvedValue({ data: scanResult({ dry_run: false }) });
    const user = userEvent.setup();
    renderPanel();
    await screen.findByRole('link', { name: '支付回调幂等改造' });

    await user.click(screen.getByRole('button', { name: /实际扫描/ }));
    const dialog = await screen.findByRole('dialog', { name: '确认执行实际扫描' });
    expect(mockedPost).not.toHaveBeenCalled();
    await user.click(within(dialog).getByRole('button', { name: '取消' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(mockedPost).not.toHaveBeenCalled();

    await user.click(screen.getByRole('button', { name: /实际扫描/ }));
    await user.click(await screen.findByRole('button', { name: '确认执行扫描' }));
    await waitFor(() => {
      expect(mockedPost).toHaveBeenCalledWith('/ai-governance/projects/proj-1/interventions/scan', {
        dry_run: false,
      });
    });
    expect(await screen.findByText('实际扫描结果')).toBeInTheDocument();
    await waitFor(() => {
      const listCalls = mockedGet.mock.calls.filter(([url]) =>
        String(url).endsWith('/interventions'),
      );
      expect(listCalls.length).toBeGreaterThanOrEqual(2);
    });
  });

  it('saves auto-scan config only after explicit confirmation and never triggers a scan', async () => {
    mockLoad();
    mockedPut.mockResolvedValue({ data: { enabled: false, interval_minutes: 45 } });
    const user = userEvent.setup();
    renderPanel();
    await screen.findByRole('checkbox', { name: '启用周期扫描' });

    const checkbox = screen.getByRole('checkbox', { name: '启用周期扫描' });
    expect(checkbox).toBeChecked();
    await user.click(checkbox);
    const interval = screen.getByLabelText('扫描间隔（分钟）');
    await user.clear(interval);
    await user.type(interval, '45');
    await user.click(screen.getByRole('button', { name: '保存周期扫描配置' }));

    const dialog = await screen.findByRole('dialog', { name: '确认保存周期扫描配置' });
    expect(mockedPut).not.toHaveBeenCalled();
    await user.click(within(dialog).getByRole('button', { name: '确认保存配置' }));

    await waitFor(() => {
      expect(mockedPut).toHaveBeenCalledWith('/ai-governance/projects/proj-1/interventions/config', {
        enabled: false,
        interval_minutes: 45,
      });
    });
    expect(await screen.findByText('周期扫描配置已保存（未触发扫描）')).toBeInTheDocument();
    expect(mockedPost).not.toHaveBeenCalled();
    expect(screen.getByLabelText('扫描间隔（分钟）')).toHaveValue(45);
  });

  it('rejects invalid interval before opening confirmation', async () => {
    mockLoad();
    const user = userEvent.setup();
    renderPanel();
    await screen.findByLabelText('扫描间隔（分钟）');
    const interval = screen.getByLabelText('扫描间隔（分钟）');
    await user.clear(interval);
    await user.type(interval, '0');
    await user.click(screen.getByRole('button', { name: '保存周期扫描配置' }));
    expect(await screen.findByText('扫描间隔必须是 1 到 1440 之间的整数分钟')).toBeInTheDocument();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(mockedPut).not.toHaveBeenCalled();
  });

  it('explicitly creates a retrospective and locates the bound work item', async () => {
    mockLoad();
    mockedPost.mockResolvedValue({
      data: {
        risk_id: 'risk-1',
        work_item_id: 'wi-retro-1',
        created: true,
        intervention: intervention({ retrospective_work_item_id: 'wi-retro-1' }),
      },
    });
    const user = userEvent.setup();
    renderPanel();
    await screen.findByRole('link', { name: '支付回调幂等改造' });

    await user.click(screen.getByRole('button', { name: '为支付回调幂等改造创建复盘' }));
    await waitFor(() => {
      expect(mockedPost).toHaveBeenCalledWith(
        '/ai-governance/projects/proj-1/interventions/risk-1/retrospective',
        { title: '', description: '' },
      );
    });
    expect(await screen.findByText('复盘事项已创建。')).toBeInTheDocument();
    const links = screen.getAllByRole('link', { name: '定位复盘事项' });
    expect(links.some((link) => link.getAttribute('href') === '/work-items?focus=wi-retro-1')).toBe(true);
  });

  it('shows empty and independent error states', async () => {
    mockLoad({
      items: [],
      listError: { response: { data: { detail: '项目无权访问' } } },
      configError: { response: { data: { error: '配置服务不可用' } } },
    });
    renderPanel();
    const alerts = await screen.findAllByRole('alert');
    expect(alerts.map((alert) => alert.textContent).join(' ')).toContain('项目无权访问');
    expect(alerts.map((alert) => alert.textContent).join(' ')).toContain('配置服务不可用');

    mockLoad({ items: [] });
    renderPanel('proj-empty');
    expect(await screen.findByText(/当前项目暂无风险干预记录/)).toBeInTheDocument();
  });

  it('isolates state when switching projects', async () => {
    let resolveOld!: (value: { data: { enabled: boolean; interval_minutes: number } }) => void;
    const pending = new Promise<Parameters<typeof resolveOld>[0]>(resolve => { resolveOld = resolve; });
    mockedGet.mockImplementation((url: string) => {
      if (url.endsWith('/interventions/config')) {
        if (url.includes('proj-old')) {
          return pending;
        }
        return Promise.resolve({ data: { enabled: false, interval_minutes: 60 } });
      }
      if (url.includes('proj-old')) {
        return Promise.resolve({ data: [intervention({ id: 'old-risk', risk_id: 'old-risk', work_item_title: '旧项目风险' })] });
      }
      return Promise.resolve({
        data: [intervention({ id: 'new-risk', risk_id: 'new-risk', work_item_title: '新项目风险' })],
      });
    });

    const { rerender } = renderPanel('proj-old');
    expect(await screen.findByText('旧项目风险')).toBeInTheDocument();

    rerender(
      <MemoryRouter>
        <InterventionPanel projectId="proj-new" />
      </MemoryRouter>,
    );
    expect(await screen.findByText('新项目风险')).toBeInTheDocument();
    expect(screen.queryByText('旧项目风险')).not.toBeInTheDocument();

    resolveOld({ data: { enabled: true, interval_minutes: 120 } });
    await pending;
    await waitFor(() => {
      expect(screen.getByRole('checkbox', { name: '启用周期扫描' })).not.toBeChecked();
    });
    expect(screen.queryByText('旧项目风险')).not.toBeInTheDocument();
    expect(screen.getByText('新项目风险')).toBeInTheDocument();
  });
});
