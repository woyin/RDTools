import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const { systemHealthApi, agentRunsApi } = vi.hoisted(() => ({
  systemHealthApi: { get: vi.fn() },
  agentRunsApi: { list: vi.fn(), trace: vi.fn(), events: vi.fn() },
}));

vi.mock('../../api/client', async (original) => ({
  ...(await original()),
  systemHealthApi,
  agentRunsApi,
}));

import SystemHealth from '../../pages/SystemHealth';

const response = (data: unknown) => ({ data }) as never;

// Synthetic fixtures only — no real credentials are referenced in this test.
const FAKE_BEARER = 'Bearer ' + 'synthetic-bearer-value-12345678';

const HEALTH = {
  components: {
    database: { ok: true, latency_ms: 1.25 },
    redis: { ok: true, latency_ms: 0.4, configured: true },
    queue: { ok: true },
  },
  queue: {
    ok: true,
    pending: 3,
    oldest_pending_seconds: 65,
    leased_timeout_count: 0,
    failure_rate_1h: 0.25,
  },
  scheduler: { last_tick_at: '2026-12-24T10:00:00Z', last_kind: 'anomaly_scan' },
  recent_failed_jobs: [
    { id: 'job-1234567890abcdef', action: 'ai_agent', error_code: 'timeout', finished_at: '2026-12-24T09:00:00Z' },
  ],
};

const RUN = {
  id: 'run-1',
  status: 'completed',
  goal: '修复登录重试',
  error_code: null,
  created_at: '2026-12-24T08:00:00Z',
};

const TRACE = {
  run: RUN,
  steps: [
    {
      index: 0,
      thought: '检查接口返回',
      tool: 'read_file',
      arguments: { path: 'src/auth.ts', api_key: 'leaked-api-key-value' },
      observation: `Authorization: ${FAKE_BEARER}`,
      error: null,
      created_at: '2026-12-24T08:00:01Z',
    },
  ],
  attempts: [
    { id: 'att-1', status: 'succeeded', error_code: '', retry_count: 0, started_at: '2026-12-24T08:00:00Z', finished_at: '2026-12-24T08:00:05Z' },
  ],
  approvals: [],
  artifacts: [
    { id: 'art-1', kind: 'patch', url: '', sha256: 'abcdef0123456789', size_bytes: 2048, attempt_id: 'att-1' },
    { id: 'art-2', kind: 'pull_request', url: '', pr_url: 'https://github.com/acme/repo/pull/7', sha256: 'fedcba0987654321', size_bytes: 512, attempt_id: 'att-1' },
  ],
  summary: {
    duration_ms: 5000,
    step_count: 1,
    failed_step_count: 0,
    retry_count: 0,
    total_tokens: null,
    cost_usd: null,
  },
};

const EVENTS = [
  { id: 'evt-1', seq: 1, kind: 'started', payload: { access_token: 'leaked-access-token-value' }, created_at: '2026-12-24T08:00:00Z' },
];

describe('SystemHealth page (E28)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    systemHealthApi.get.mockResolvedValue(response(HEALTH));
    agentRunsApi.list.mockResolvedValue(response({ items: [RUN], total: 1 }));
    agentRunsApi.trace.mockResolvedValue(response(TRACE));
    agentRunsApi.events.mockResolvedValue(response(EVENTS));
  });

  it('renders components, queue waterline, scheduler tick and failed jobs', async () => {
    render(<SystemHealth />);

    expect(await screen.findByTestId('health-component-数据库')).toHaveTextContent('正常');
    expect(screen.getByTestId('health-component-数据库')).toHaveTextContent('1.25 ms');
    expect(screen.getByTestId('health-component-Redis')).toHaveTextContent('正常');
    expect(screen.getByTestId('health-component-队列')).toHaveTextContent('正常');

    const queue = screen.getByTestId('health-queue');
    expect(queue).toHaveTextContent('3');
    expect(queue).toHaveTextContent('1.1 分钟');
    expect(queue).toHaveTextContent('25.0%');

    expect(screen.getByTestId('health-scheduler')).toHaveTextContent('异常扫描');
    expect(screen.getByTestId('health-failed-job-row')).toHaveTextContent('timeout');
  });

  it('labels an unconfigured Redis as healthy-by-default and shows an empty failed-jobs state', async () => {
    systemHealthApi.get.mockResolvedValue(response({
      ...HEALTH,
      components: { ...HEALTH.components, redis: { ok: true, latency_ms: 0, configured: false } },
      recent_failed_jobs: [],
    }));
    render(<SystemHealth />);

    expect(await screen.findByTestId('health-component-Redis')).toHaveTextContent('未配置');
    expect(screen.getByText('近期没有失败作业。')).toBeInTheDocument();
  });

  it('shows a 403 error with retry and recovers', async () => {
    systemHealthApi.get
      .mockRejectedValueOnce({ response: { status: 403, data: { detail: '需要管理员权限' } } })
      .mockResolvedValueOnce(response(HEALTH));
    render(<SystemHealth />);

    expect(await screen.findByRole('alert')).toHaveTextContent('需要管理员权限');
    await userEvent.click(screen.getByRole('button', { name: '重试' }));
    expect(await screen.findByTestId('health-component-数据库')).toBeInTheDocument();
  });

  it('hides unavailable artifact links and renders a valid pr_url as a safe link', async () => {
    render(<SystemHealth />);
    await screen.findByTestId('health-component-数据库');

    await userEvent.click(await screen.findByRole('button', { name: '查看运行 run-1 追踪' }));

    const detail = await screen.findByTestId('trace-detail');
    expect(screen.getAllByTestId('trace-artifact-row')).toHaveLength(2);
    expect(screen.getAllByTestId('artifact-link-unavailable')).toHaveLength(2);
    expect(screen.queryByRole('link', { name: /下载制品/ })).not.toBeInTheDocument();

    const prLink = screen.getByRole('link', { name: /查看 PR/ });
    expect(prLink).toHaveAttribute('href', 'https://github.com/acme/repo/pull/7');
    expect(prLink).toHaveAttribute('target', '_blank');
    expect(prLink).toHaveAttribute('rel', 'noopener noreferrer');
    expect(detail).toHaveTextContent('patch');
  });

  it('masks sensitive fields and hides token/cost when the caller lacks ai_finops', async () => {
    render(<SystemHealth />);
    await screen.findByTestId('health-component-数据库');
    await userEvent.click(await screen.findByRole('button', { name: '查看运行 run-1 追踪' }));
    await screen.findByTestId('trace-detail');

    const body = document.body.textContent || '';
    expect(body).not.toContain('leaked-api-key-value');
    expect(body).not.toContain('synthetic-bearer-value-12345678');
    expect(body).not.toContain('leaked-access-token-value');
    expect(body).toContain('***');

    expect(screen.getByTestId('trace-cost-hidden')).toHaveTextContent('ai_finops');
    const summaryCards = screen.getAllByTestId('trace-summary-card');
    const tokenCard = summaryCards.find((card) => card.textContent?.includes('总 Token'));
    expect(tokenCard).toHaveTextContent('—');
  });

  it('shows token and cost values when the API returns them', async () => {
    agentRunsApi.trace.mockResolvedValue(response({
      ...TRACE,
      summary: { ...TRACE.summary, total_tokens: 1234, cost_usd: 0.4321 },
    }));
    render(<SystemHealth />);
    await screen.findByTestId('health-component-数据库');
    await userEvent.click(await screen.findByRole('button', { name: '查看运行 run-1 追踪' }));

    const summaryCards = await screen.findAllByTestId('trace-summary-card');
    const tokenCard = summaryCards.find((card) => card.textContent?.includes('总 Token'));
    expect(tokenCard).toHaveTextContent('1234');
    const costCard = summaryCards.find((card) => card.textContent?.includes('成本'));
    expect(costCard).toHaveTextContent('$0.4321');
    expect(screen.queryByTestId('trace-cost-hidden')).not.toBeInTheDocument();
  });

  it('surfaces a run list failure with retry inside the trace panel', async () => {
    agentRunsApi.list
      .mockRejectedValueOnce({ response: { status: 403, data: { detail: '缺少项目查看权限' } } })
      .mockResolvedValueOnce(response({ items: [RUN], total: 1 }));
    render(<SystemHealth />);
    await screen.findByTestId('health-component-数据库');

    expect(await screen.findByText('运行列表加载失败：缺少项目查看权限')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: '重试' }));
    await waitFor(() => expect(screen.getByTestId('agent-run-row')).toBeInTheDocument());
  });
});
