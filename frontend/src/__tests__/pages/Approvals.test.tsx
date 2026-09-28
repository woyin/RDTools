import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { AxiosResponse } from 'axios';
import Approvals from '../../pages/Approvals';
import { approvalsApi, projectsApi } from '../../api/client';

vi.mock('../../api/client', () => ({
  projectsApi: { list: vi.fn() },
  approvalsApi: { list: vi.fn(), get: vi.fn(), create: vi.fn(), decide: vi.fn(), aiReview: vi.fn() },
}));

const approval = {
  id: 'approval-real', project_id: 'p1', entity_type: 'release',
  title: '真实发布审批', status: 'pending', description: '待确认的产物',
};
const response = <T,>(data: T) => ({ data }) as AxiosResponse<T>;
const api = vi.mocked(approvalsApi);

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(projectsApi.list).mockResolvedValue(response([{ id: 'p1', name: '真实项目' }]));
  api.list.mockResolvedValue(response([approval]));
});

function renderPage(path = '/approvals') {
  return render(<MemoryRouter initialEntries={[path]}><Approvals /></MemoryRouter>);
}

describe('approval decisions reflect server facts', () => {
  it('waits for the list before accepting writes that a late response could hide', async () => {
    api.list.mockImplementation(() => new Promise(() => {}));
    renderPage();
    await screen.findByRole('option', { name: '真实项目' });
    expect(screen.getByRole('button', { name: '发起审批' })).toBeDisabled();
  });

  it.each([403, 409, 500, 'network'])('keeps approval pending when decision fails with %s', async (status) => {
    api.decide.mockRejectedValue(status === 'network' ? new Error('offline') : {
      response: { status, data: { detail: '服务器未确认决定' } },
    });
    renderPage();
    await screen.findByRole('heading', { name: approval.title });
    await userEvent.click(screen.getByRole('button', { name: '通过' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('审批决定未确认');
    expect(screen.getByRole('button', { name: /真实发布审批.*待审批/ })).toBeInTheDocument();
    expect(screen.queryByText('审批通过。')).not.toBeInTheDocument();
  });

  it('preserves an unsaved request and does not add a record when creation fails', async () => {
    api.create.mockRejectedValue(new Error('network down'));
    renderPage();
    await screen.findByRole('heading', { name: approval.title });
    await userEvent.click(screen.getByRole('button', { name: '发起审批' }));
    await userEvent.type(screen.getAllByRole('textbox')[0], '待重试审批');
    await userEvent.click(screen.getByRole('button', { name: '提交' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('创建审批未确认');
    expect(screen.getByDisplayValue('待重试审批')).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: '待重试审批' })).not.toBeInTheDocument();
  });

  it('does not replace a failed AI review with an invented recommendation', async () => {
    api.aiReview.mockRejectedValue(new Error('provider down'));
    renderPage();
    await screen.findByRole('heading', { name: approval.title });
    await userEvent.click(screen.getByRole('button', { name: 'AI 审查' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('AI 审查失败');
    expect(screen.getByText('尚未生成 AI 审查建议')).toBeInTheDocument();
    expect(screen.queryByText(/材料满足基础审查条件/)).not.toBeInTheDocument();
  });

  it('shows an initial loading failure without demo approvals and can retry', async () => {
    api.list.mockRejectedValueOnce(new Error('down'));
    renderPage();
    expect(await screen.findByRole('alert')).toHaveTextContent('审批加载失败');
    expect(screen.queryByText('v1.0.0 发布上线审批')).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: '刷新' }));
    expect(await screen.findByRole('heading', { name: approval.title })).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('opens the server approval from a deep link even outside the first project', async () => {
    vi.mocked(projectsApi.list).mockResolvedValue(response([
      { id: 'p1', name: '真实项目' }, { id: 'p2', name: '第二项目' },
    ]));
    const linked = { ...approval, id: 'linked', project_id: 'p2', title: '链接目标审批' };
    api.get.mockResolvedValue(response(linked));
    api.list.mockResolvedValue(response([]));
    renderPage('/approvals?approval_id=linked');
    expect(await screen.findByRole('heading', { name: linked.title })).toBeInTheDocument();
    expect(screen.getByRole('combobox', { name: '项目' })).toHaveValue('p2');
    expect(screen.queryByRole('heading', { name: approval.title })).not.toBeInTheDocument();
  });

  it('keeps old approvals explicitly stale when refresh fails', async () => {
    renderPage();
    await screen.findByRole('heading', { name: approval.title });
    api.list.mockRejectedValueOnce(new Error('down'));
    await userEvent.click(screen.getByRole('button', { name: '刷新' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('数据已过期');
    expect(screen.getByRole('heading', { name: approval.title })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '通过' })).toBeDisabled();
  });

  it('distinguishes no projects from a failed projects request', async () => {
    vi.mocked(projectsApi.list).mockRejectedValueOnce(new Error('down')).mockResolvedValue(response([]));
    renderPage();
    expect(await screen.findByRole('alert')).toHaveTextContent('项目加载失败');
    expect(screen.queryByText('暂无可用项目')).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: '刷新' }));
    expect(await screen.findByText('暂无可用项目')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: '发起审批' })).toBeDisabled();
  });

  it('displays an empty approval list without invented entries', async () => {
    api.list.mockResolvedValue(response([]));
    renderPage();
    expect(await screen.findByText('暂无审批')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '通过' })).not.toBeInTheDocument();
  });

  it('shows the server decision and retains it on refresh', async () => {
    const accepted = { ...approval, status: 'approved', decision_notes: '服务器决定' };
    api.decide.mockResolvedValue(response(accepted));
    renderPage();
    await screen.findByRole('heading', { name: approval.title });
    await userEvent.click(screen.getByRole('button', { name: '通过' }));
    expect(await screen.findByText('服务器决定')).toBeInTheDocument();
    api.list.mockResolvedValue(response([accepted]));
    await userEvent.click(screen.getByRole('button', { name: '刷新' }));
    await waitFor(() => expect(screen.queryByRole('status')).not.toBeInTheDocument());
    expect(screen.getByRole('button', { name: /真实发布审批.*已通过/ })).toBeInTheDocument();
  });

  it('requires a separate reason to approve a blocking code review', async () => {
    const risky = {
      ...approval,
      payload: {
        tool: 'open_pr', review_status: 'completed', coverage_status: 'complete',
        snapshot_id: 'snapshot:v1:test', covered_files: ['secrets.py'],
        omitted_files: [], blocking: true, auto_approvable: false,
        findings: [{ severity: 'error', action: 'ask-user', description: '硬编码凭据' }],
      },
    };
    const accepted = {
      ...risky,
      status: 'approved',
      decision_notes: '审批通过。\n风险例外原因：密钥将在合并前轮换',
    };
    api.list.mockResolvedValue(response([risky]));
    api.decide.mockResolvedValue(response(accepted));

    renderPage();
    await screen.findByRole('heading', { name: risky.title });
    expect(screen.getByText(/审查状态：completed；覆盖：complete/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '通过' })).toBeDisabled();

    await userEvent.type(
      screen.getByRole('textbox', { name: '风险例外原因' }),
      '密钥将在合并前轮换',
    );
    await userEvent.click(screen.getByRole('button', { name: '通过' }));

    await screen.findByText(/风险例外原因：密钥将在合并前轮换/);
    expect(api.decide).toHaveBeenCalledWith(risky.id, expect.objectContaining({
      status: 'approved',
      risk_override_reason: '密钥将在合并前轮换',
    }));
  });

  it('shows the exact input and delivery scope carried by a managed approval', async () => {
    const scoped = {
      ...approval,
      entity_type: 'custom',
      approval_manifest_hash: 'manifest-sha256',
      approval_manifest: {
        input_version: 'input-v1',
        target: { project_id: 'p1', branch: 'release/2026.09', remote_publish: false },
        tree_digest: 'tree-sha256',
        review_id: 'review-record-id',
      },
    };
    api.list.mockResolvedValue(response([scoped]));
    renderPage();
    const binding = await screen.findByRole('region', { name: '批准绑定' });
    expect(binding).toHaveTextContent('目标分支：release/2026.09');
    expect(binding).toHaveTextContent('输入版本：input-v1');
    expect(binding).toHaveTextContent('文件树摘要：tree-sha256');
    expect(binding).toHaveTextContent('审查记录：review-record-id');
    expect(binding).toHaveTextContent('远端发布权限：未授权');
    expect(binding).toHaveTextContent('manifest-sha256');
  });

  it('states that a clean model review still needs a human approval', async () => {
    api.list.mockResolvedValue(response([{
      ...approval,
      payload: {
        tool: 'open_pr', review_status: 'completed', coverage_status: 'complete',
        findings: [], auto_approvable: true,
      },
    }]));
    renderPage();
    expect(await screen.findByText('审查未发现需处理项，但仍需要人工审批。')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '通过' })).toBeEnabled();
  });

  it('does not approve a different object when the deep link cannot be read', async () => {
    api.get.mockRejectedValue({ response: { status: 404 } });
    renderPage('/approvals?approval_id=missing');
    expect(await screen.findByRole('alert')).toHaveTextContent('关联审批加载失败');
    expect(screen.queryByRole('button', { name: '通过' })).not.toBeInTheDocument();
  });

  it('creates a request only from the successful response', async () => {
    const created = { ...approval, id: 'new-server-id', title: '新审批' };
    api.create.mockResolvedValue(response(created));
    api.list.mockResolvedValue(response([]));
    renderPage();
    await screen.findByText('暂无审批');
    await userEvent.click(screen.getByRole('button', { name: '发起审批' }));
    await userEvent.type(screen.getAllByRole('textbox')[0], '新审批');
    await userEvent.click(screen.getByRole('button', { name: '提交' }));
    expect(await screen.findByRole('heading', { name: '新审批' })).toBeInTheDocument();
    api.list.mockResolvedValue(response([created]));
    await userEvent.click(screen.getByRole('button', { name: '刷新' }));
    await waitFor(() => expect(screen.queryByRole('status')).not.toBeInTheDocument());
    expect(screen.getByRole('heading', { name: '新审批' })).toBeInTheDocument();
  });
});
