import { cleanup, render, screen, fireEvent, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import OrgBackfillPanel from '../../components/OrgBackfillPanel';
import { organizationsApi } from '../../api/client';

const authState = vi.hoisted(() => ({ role: 'admin' as string | undefined }));

vi.mock('../../hooks/useAuth', () => ({
  default: () => ({ user: { role: authState.role } }),
}));

vi.mock('../../api/client', () => ({
  organizationsApi: { backfill: vi.fn() },
}));

const mockBackfill = vi.mocked(organizationsApi.backfill);

const orgA = '11111111-1111-4111-8111-111111111111';
const orgB = '22222222-2222-4222-8222-222222222222';
const user1 = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa';

const organizations = [
  { id: orgA, name: '组织A', isolation_mode: 'portfolio_logical' },
  { id: orgB, name: '组织B', isolation_mode: 'strict' },
];

function previewResult(overrides: Record<string, unknown> = {}) {
  return {
    dry_run: true,
    digest: 'deadbeef'.repeat(8),
    counts: { assign: 1, reassign: 0, unchanged: 0, conflict: 0 },
    strict_organizations: [] as string[],
    items: [
      {
        kind: 'user',
        id: user1,
        organization_id: orgA,
        current_organization_id: null,
        action: 'assign',
      },
    ],
    applied: 0,
    ...overrides,
  };
}

function fillRow() {
  fireEvent.change(screen.getByLabelText('第 1 行记录 ID'), { target: { value: user1 } });
  fireEvent.change(screen.getByLabelText('第 1 行目标组织'), { target: { value: orgA } });
}

afterEach(() => {
  cleanup();
});

beforeEach(() => {
  vi.clearAllMocks();
  authState.role = 'admin';
});

describe('OrgBackfillPanel', () => {
  it('hides the form from non-admins and never calls the API', () => {
    authState.role = 'developer';
    render(<OrgBackfillPanel organizations={organizations} />);
    expect(screen.getByTestId('org-backfill-guard')).toBeInTheDocument();
    expect(screen.queryByTestId('org-backfill-panel')).not.toBeInTheDocument();
    expect(mockBackfill).not.toHaveBeenCalled();
  });

  it('validates explicit UUID mappings locally before calling the API', async () => {
    render(<OrgBackfillPanel organizations={organizations} />);
    fireEvent.change(screen.getByLabelText('第 1 行记录 ID'), { target: { value: 'not-a-uuid' } });
    fireEvent.click(screen.getByRole('button', { name: /预演/ }));
    expect(await screen.findByRole('alert')).toHaveTextContent('记录 ID 必须是完整 UUID');
    expect(mockBackfill).not.toHaveBeenCalled();
  });

  it('previews as dry run, requires a second confirmation, then applies with the digest', async () => {
    mockBackfill
      .mockResolvedValueOnce({ data: previewResult() } as never)
      .mockResolvedValueOnce({
        data: { ...previewResult({ dry_run: false }), applied: 1 },
      } as never);
    render(<OrgBackfillPanel organizations={organizations} />);
    fillRow();
    fireEvent.click(screen.getByRole('button', { name: /预演/ }));

    const preview = await screen.findByTestId('backfill-preview');
    expect(preview).toHaveTextContent('预演结果（未写入任何数据）');
    expect(screen.getByTestId('backfill-digest')).toHaveTextContent('deadbeef');
    expect(screen.getByTestId('backfill-outcome')).toHaveTextContent('组织A');
    expect(mockBackfill).toHaveBeenCalledTimes(1);
    expect(mockBackfill).toHaveBeenLastCalledWith({
      items: [{ kind: 'user', id: user1, organization_id: orgA, expected_organization_id: null }],
      apply: false,
      acknowledge_strict: false,
    });

    fireEvent.click(screen.getByRole('button', { name: '核对完毕，进入二次确认' }));
    expect(mockBackfill).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId('backfill-confirm')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '确认执行回填' }));
    await waitFor(() => expect(mockBackfill).toHaveBeenCalledTimes(2));
    expect(mockBackfill).toHaveBeenLastCalledWith({
      items: [{ kind: 'user', id: user1, organization_id: orgA, expected_organization_id: null }],
      apply: true,
      confirm: 'deadbeef'.repeat(8),
      acknowledge_strict: false,
    });
    expect(await screen.findByTestId('backfill-result')).toHaveTextContent('已写入 1 条记录');
  });

  it('blocks preview for strict targets until acknowledge_strict is checked', async () => {
    mockBackfill.mockResolvedValueOnce({
      data: previewResult({
        strict_organizations: [orgB],
        items: [
          { kind: 'project', id: user1, organization_id: orgB, current_organization_id: null, action: 'assign' },
        ],
      }),
    } as never);
    render(<OrgBackfillPanel organizations={organizations} />);
    fireEvent.change(screen.getByLabelText('第 1 行类型'), { target: { value: 'project' } });
    fireEvent.change(screen.getByLabelText('第 1 行记录 ID'), { target: { value: user1 } });
    fireEvent.change(screen.getByLabelText('第 1 行目标组织'), { target: { value: orgB } });

    fireEvent.click(screen.getByRole('button', { name: /预演/ }));
    expect(await screen.findByText(/需先勾选确认 strict 隔离影响/)).toBeInTheDocument();
    expect(mockBackfill).not.toHaveBeenCalled();

    fireEvent.click(screen.getByLabelText(/acknowledge_strict/));
    fireEvent.click(screen.getByRole('button', { name: /预演/ }));
    await screen.findByTestId('backfill-preview');
    expect(mockBackfill).toHaveBeenLastCalledWith(
      expect.objectContaining({ apply: false, acknowledge_strict: true }),
    );
  });

  it('shows per-item conflicts and disables confirmation when the preview has conflicts', async () => {
    mockBackfill.mockResolvedValueOnce({
      data: previewResult({
        counts: { assign: 0, reassign: 0, unchanged: 0, conflict: 1 },
        items: [
          {
            kind: 'user',
            id: user1,
            organization_id: orgA,
            current_organization_id: orgB,
            action: 'conflict',
            conflict: 'original_value_mismatch',
          },
        ],
      }),
    } as never);
    render(<OrgBackfillPanel organizations={organizations} />);
    fillRow();
    fireEvent.click(screen.getByRole('button', { name: /预演/ }));

    const outcome = await screen.findByTestId('backfill-outcome');
    expect(outcome).toHaveTextContent('原值与声明不符');
    expect(outcome).toHaveTextContent('组织B');
    expect(screen.getByText(/预览包含冲突/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '核对完毕，进入二次确认' })).toBeDisabled();
  });

  it('surfaces a 409 conflict result on apply and reports the batch rollback', async () => {
    mockBackfill
      .mockResolvedValueOnce({ data: previewResult() } as never)
      .mockRejectedValueOnce({
        response: {
          status: 409,
          data: previewResult({
            dry_run: false,
            counts: { assign: 0, reassign: 0, unchanged: 0, conflict: 1 },
            items: [
              {
                kind: 'user',
                id: user1,
                organization_id: orgA,
                current_organization_id: orgA,
                action: 'conflict',
                conflict: 'record_not_found',
              },
            ],
          }),
        },
      });
    render(<OrgBackfillPanel organizations={organizations} />);
    fillRow();
    fireEvent.click(screen.getByRole('button', { name: /预演/ }));
    await screen.findByTestId('backfill-preview');
    fireEvent.click(screen.getByRole('button', { name: '核对完毕，进入二次确认' }));
    fireEvent.click(screen.getByRole('button', { name: '确认执行回填' }));

    expect(await screen.findByText(/回填被拒绝：存在冲突，整批已回滚/)).toBeInTheDocument();
    expect(screen.getByTestId('backfill-outcome')).toHaveTextContent('记录不存在');
    expect(screen.queryByTestId('backfill-result')).not.toBeInTheDocument();
    expect(screen.queryByTestId('backfill-confirm')).not.toBeInTheDocument();
  });

  it('shows the 422 detail and drops the stale preview when confirm mismatches', async () => {
    mockBackfill
      .mockResolvedValueOnce({ data: previewResult() } as never)
      .mockRejectedValueOnce({
        response: {
          status: 422,
          data: { detail: 'confirm 摘要与本次映射不匹配，请重新 dry run 预览后确认' },
        },
      });
    render(<OrgBackfillPanel organizations={organizations} />);
    fillRow();
    fireEvent.click(screen.getByRole('button', { name: /预演/ }));
    await screen.findByTestId('backfill-preview');
    fireEvent.click(screen.getByRole('button', { name: '核对完毕，进入二次确认' }));
    fireEvent.click(screen.getByRole('button', { name: '确认执行回填' }));

    expect(await screen.findByText(/confirm 摘要与本次映射不匹配/)).toBeInTheDocument();
    expect(screen.queryByTestId('backfill-preview')).not.toBeInTheDocument();
  });
});
