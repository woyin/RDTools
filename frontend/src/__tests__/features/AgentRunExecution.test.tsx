/** R20: Agent Run Stream hook and Execution Panel tests —
 * cursor recovery, polling deduplication, and cancellation affordance.
 */

import { act, render, renderHook, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import type { AxiosResponse } from 'axios';
import { useAgentRunStream } from '../../features/agent-runs/useAgentRunStream';
import { AgentRunExecutionPanel } from '../../features/agent-runs/AgentRunExecutionPanel';
import { agentApi } from '../../api/client';

vi.mock('../../api/client', () => ({
  agentApi: {
    get: vi.fn(),
    cancel: vi.fn(),
    replayEvents: vi.fn(),
  },
}));

const mockedAgent = vi.mocked(agentApi);

function response<T>(data: T): AxiosResponse<T> {
  return { data } as unknown as AxiosResponse<T>;
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((resolvePromise, rejectPromise) => {
    resolve = resolvePromise;
    reject = rejectPromise;
  });
  return { promise, resolve, reject };
}

const SAMPLE_RUN = {
  id: 'run-101',
  goal: '重构登录模块并添加单元测试',
  status: 'running',
  step_count: 2,
};

const SAMPLE_REPLAY_RESPONSE = {
  events: [
    { seq: 1, type: 'started', payload: { worker: 'worker-1' } },
    { seq: 2, type: 'tool_call', payload: { tool: 'edit_file', path: 'auth.py' } },
  ],
  last_seq: 2,
  has_more: false,
};

beforeEach(() => {
  vi.clearAllMocks();
  mockedAgent.get.mockResolvedValue(response(SAMPLE_RUN));
  mockedAgent.replayEvents.mockResolvedValue(response(SAMPLE_REPLAY_RESPONSE));
});

describe('useAgentRunStream & AgentRunExecutionPanel (R20)', () => {
  it('loads run details and replays event stream deduplicating seq numbers', async () => {
    const { result } = renderHook(() => useAgentRunStream('run-101'));

    await waitFor(() => {
      expect(result.current.run?.goal).toBe('重构登录模块并添加单元测试');
      expect(result.current.events).toHaveLength(2);
      expect(result.current.events[0].seq).toBe(1);
    });

    expect(mockedAgent.replayEvents).toHaveBeenCalledWith('run-101', 0);
  });

  it('isolates the cursor and ignores late responses when switching runs', async () => {
    const runA = deferred<AxiosResponse<typeof SAMPLE_RUN>>();
    const replayA = deferred<AxiosResponse<{
      events: Array<{ seq: number; type: string; payload: Record<string, unknown> }>;
      last_seq: number;
      has_more: boolean;
    }>>();
    mockedAgent.get.mockImplementation((id) => id === 'run-A'
      ? runA.promise
      : Promise.resolve(response({ ...SAMPLE_RUN, id: 'run-B' })));
    mockedAgent.replayEvents.mockImplementation((id) => id === 'run-A'
      ? replayA.promise
      : Promise.resolve(response({
        events: [{ seq: 1, type: 'started', payload: { run: 'B' }, attempt: 1 }],
        last_seq: 1,
        has_more: false,
      })));

    const { result, rerender } = renderHook(
      ({ id }) => useAgentRunStream(id), { initialProps: { id: 'run-A' as string | null } },
    );
    rerender({ id: 'run-B' });

    await waitFor(() => {
      expect(result.current.run?.id).toBe('run-B');
      expect(result.current.events.map((event) => event.seq)).toEqual([1]);
      expect(result.current.lastSeq).toBe(1);
    });
    expect(mockedAgent.replayEvents).toHaveBeenCalledWith('run-B', 0);

    await act(async () => {
      runA.resolve(response({ ...SAMPLE_RUN, id: 'run-A' }));
      replayA.resolve(response({
        events: [{ seq: 9, type: 'done', payload: { run: 'A' } }],
        last_seq: 9,
        has_more: false,
      }));
      await Promise.all([runA.promise, replayA.promise]);
    });

    expect(result.current.run?.id).toBe('run-B');
    expect(result.current.events.map((event) => event.seq)).toEqual([1]);
    expect(result.current.lastSeq).toBe(1);
  });

  it('marks the stream stale on a replay failure and resumes from the last cursor', async () => {
    mockedAgent.replayEvents
      .mockResolvedValueOnce(response({
        events: [{ seq: 1, type: 'started', payload: {}, attempt: 1 }],
        last_seq: 1,
        has_more: false,
      }))
      .mockRejectedValueOnce(new Error('offline'))
      .mockResolvedValueOnce(response({
        events: [{ seq: 2, type: 'step', payload: {}, attempt: 2 }],
        last_seq: 2,
        has_more: false,
      }));
    const { result } = renderHook(() => useAgentRunStream('run-101'));

    await waitFor(() => expect(result.current.lastSeq).toBe(1));
    await act(async () => {
      result.current.refresh();
      await Promise.resolve();
    });
    await waitFor(() => expect(result.current.connectionState).toBe('stale'));

    await act(async () => {
      result.current.refresh();
      await Promise.resolve();
    });
    await waitFor(() => expect(result.current.lastSeq).toBe(2));
    expect(result.current.events.map((event) => [event.seq, event.attempt])).toEqual([
      [1, 1], [2, 2],
    ]);
    expect(result.current.connectionState).toBe('live');
    expect(mockedAgent.replayEvents).toHaveBeenLastCalledWith('run-101', 1);
  });

  it('does not keep polling after the server reports a terminal status', async () => {
    vi.useFakeTimers();
    mockedAgent.get.mockResolvedValue(response({ ...SAMPLE_RUN, status: 'completed' }));
    mockedAgent.replayEvents.mockResolvedValue(response({
      events: [], last_seq: 0, has_more: false,
    }));
    const { result, unmount } = renderHook(() => useAgentRunStream('run-101'));

    try {
      await act(async () => {
        await Promise.resolve();
        await Promise.resolve();
      });
      expect(result.current.run?.status).toBe('completed');
      const detailsCalls = mockedAgent.get.mock.calls.length;
      await act(async () => {
        await vi.advanceTimersByTimeAsync(5000);
      });
      expect(mockedAgent.get).toHaveBeenCalledTimes(detailsCalls);
      expect(result.current.connectionState).toBe('terminal');
    } finally {
      unmount();
      vi.useRealTimers();
    }
  });

  it('keeps a cancellation request pending until the server confirms a terminal state', async () => {
    const cancellation = deferred<AxiosResponse<{ status: string; cancel_requested: boolean }>>();
    mockedAgent.cancel.mockReturnValue(cancellation.promise);
    const onClose = vi.fn();
    const user = userEvent.setup();

    render(<AgentRunExecutionPanel runId="run-101" onClose={onClose} />);

    await waitFor(() => {
      expect(screen.getByTestId('agent-run-execution-panel')).toBeInTheDocument();
      expect(screen.getByTestId('run-status')).toHaveTextContent('运行中');
      expect(screen.getByText('重构登录模块并添加单元测试')).toBeInTheDocument();
      expect(screen.getByTestId('event-item-1')).toBeInTheDocument();
      expect(screen.getByTestId('event-item-2')).toBeInTheDocument();
    });

    const cancelBtn = screen.getByRole('button', { name: /请求取消/ });
    await user.click(cancelBtn);
    expect(screen.getByRole('button', { name: /正在提交取消/ })).toBeDisabled();

    await act(async () => {
      cancellation.resolve(response({ status: 'cancel_requested', cancel_requested: true }));
      await cancellation.promise;
    });

    await waitFor(() => {
      expect(mockedAgent.cancel).toHaveBeenCalledWith('run-101');
      expect(screen.getByTestId('run-status')).toHaveTextContent('运行中');
      expect(screen.getByTestId('cancel-pending')).toHaveTextContent('等待 worker 确认停止');
      expect(screen.getByRole('button', { name: /等待停止确认/ })).toBeDisabled();
    });

    mockedAgent.get.mockResolvedValue(response({
      ...SAMPLE_RUN, status: 'cancelled', cancel_requested: true,
    }));
    await user.click(screen.getByRole('button', { name: /刷新/ }));
    await waitFor(() => {
      expect(screen.getByTestId('run-status')).toHaveTextContent('已取消');
      expect(screen.queryByTestId('cancel-pending')).not.toBeInTheDocument();
      expect(screen.queryByRole('button', { name: /等待停止确认/ })).not.toBeInTheDocument();
    });
  });

  it('shows cancellation failures without changing the server run state', async () => {
    mockedAgent.cancel.mockRejectedValue({ response: { data: { detail: '无权取消此运行' } } });
    const user = userEvent.setup();
    render(<AgentRunExecutionPanel runId="run-101" onClose={vi.fn()} />);

    await user.click(await screen.findByRole('button', { name: /请求取消/ }));

    expect(await screen.findByRole('alert')).toHaveTextContent('无权取消此运行');
    expect(screen.getByTestId('run-status')).toHaveTextContent('运行中');
    expect(screen.getByRole('button', { name: /请求取消/ })).toBeEnabled();
  });

  it('offers an approval deep link and explains reconciliation or budget blockers', async () => {
    mockedAgent.get.mockResolvedValue(response({
      ...SAMPLE_RUN,
      status: 'awaiting_approval',
      approval_request_id: 'approval-19',
    }));
    const { rerender } = render(<AgentRunExecutionPanel runId="run-101" onClose={vi.fn()} />);

    expect(await screen.findByRole('link', { name: /打开审批/ })).toHaveAttribute(
      'href', '/approvals?approval_id=approval-19',
    );

    mockedAgent.get.mockResolvedValue(response({
      ...SAMPLE_RUN, id: 'run-102', status: 'failed', error_code: 'reconciliation_required',
    }));
    rerender(<AgentRunExecutionPanel runId="run-102" onClose={vi.fn()} />);
    expect(await screen.findByTestId('run-blocker')).toHaveTextContent('人工核对');

    mockedAgent.get.mockResolvedValue(response({
      ...SAMPLE_RUN, id: 'run-103', status: 'failed', error_code: 'budget_exceeded',
    }));
    rerender(<AgentRunExecutionPanel runId="run-103" onClose={vi.fn()} />);
    expect(await screen.findByTestId('run-blocker')).toHaveTextContent('预算上限');
  });
});
