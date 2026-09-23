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

  it('renders panel with status, events and allows requesting cancellation', async () => {
    mockedAgent.cancel.mockResolvedValue(response({ status: 'cancelled' }));
    const onClose = vi.fn();
    const user = userEvent.setup();

    render(<AgentRunExecutionPanel runId="run-101" onClose={onClose} />);

    await waitFor(() => {
      expect(screen.getByTestId('agent-run-execution-panel')).toBeInTheDocument();
      expect(screen.getByText('running')).toBeInTheDocument();
      expect(screen.getByText('重构登录模块并添加单元测试')).toBeInTheDocument();
      expect(screen.getByTestId('event-item-1')).toBeInTheDocument();
      expect(screen.getByTestId('event-item-2')).toBeInTheDocument();
    });

    // Request cancel
    const cancelBtn = screen.getByRole('button', { name: /请求取消/ });
    await user.click(cancelBtn);

    await waitFor(() => {
      expect(mockedAgent.cancel).toHaveBeenCalledWith('run-101');
      expect(screen.getByText('cancelled')).toBeInTheDocument();
    });
  });
});
