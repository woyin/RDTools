/** D06: pending AI drafts survive reloads, deep-link reopening, and closing
 * the review dialog never decides a draft. A failed rejection keeps the
 * draft and surfaces the error. */

import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import type { AxiosResponse } from 'axios';
import TestCases from '../../pages/TestCases';
import { testCasesApi } from '../../api/client';

function response<T>(data: T): AxiosResponse<T> {
  return { data } as unknown as AxiosResponse<T>;
}

vi.mock('../../api/client', () => ({
  testCasesApi: {
    list: vi.fn().mockResolvedValue(response([])),
    listDrafts: vi.fn().mockResolvedValue(response([])),
    getDraft: vi.fn(),
    generateDraft: vi.fn(),
    updateDraft: vi.fn(),
    adoptDraft: vi.fn(),
    rejectDraft: vi.fn(),
    create: vi.fn(),
    update: vi.fn(),
    delete: vi.fn(),
    byRequirement: vi.fn(),
  },
  workItemsApi: {
    list: vi.fn().mockResolvedValue(response([])),
  },
}));

const mockedTestCases = vi.mocked(testCasesApi);

function renderPage(search = '') {
  return render(
    <MemoryRouter initialEntries={[`/test-cases${search}`]}>
      <TestCases />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.setItem('selectedProjectId', 'p-1');
  mockedTestCases.list.mockResolvedValue(response([]));
  mockedTestCases.listDrafts.mockResolvedValue(response([]));
});

describe('TestCases pending draft review (D06)', () => {
  it('lists project-scoped pending drafts and reopens one for review', async () => {
    mockedTestCases.listDrafts.mockResolvedValue(
      response([
        {
          id: 'draft-1',
          test_type: 'functional',
          accepted: null,
          created_at: '2026-09-12T00:00:00Z',
          payload: { test_cases: [{ title: '登录-正常流程', item_id: 'item-1' }] },
        },
      ]),
    );
    mockedTestCases.getDraft.mockResolvedValue(response({
        id: 'draft-1',
        test_type: 'functional',
        accepted: null,
        payload: { test_cases: [{ title: '登录-正常流程', item_id: 'item-1' }] },
      }));

    renderPage();
    const banner = await screen.findByText('1 份 AI 用例草稿待处理');
    expect(banner).toBeInTheDocument();

    await userEvent.click(screen.getByTestId('pending-draft-draft-1'));
    expect(mockedTestCases.getDraft).toHaveBeenCalledWith('draft-1');
    expect(await screen.findByRole('heading', { name: 'AI生成测试用例' })).toBeInTheDocument();
  });

  it('opens a deep-linked draft via ?draft_id=', async () => {
    mockedTestCases.getDraft.mockResolvedValue(response({
        id: 'draft-9',
        test_type: 'functional',
        accepted: null,
        payload: { test_cases: [{ title: '深链接草稿', item_id: 'i-9' }] },
      }));

    renderPage('?draft_id=draft-9');
    await waitFor(() => expect(mockedTestCases.getDraft).toHaveBeenCalledWith('draft-9'));
    expect(await screen.findByRole('heading', { name: 'AI生成测试用例' })).toBeInTheDocument();
  });

  it('closing the dialog does not reject the draft', async () => {
    mockedTestCases.getDraft.mockResolvedValue(response({
        id: 'draft-2',
        test_type: 'functional',
        accepted: null,
        payload: { test_cases: [{ title: 'x', item_id: 'i-2' }] },
      }));

    renderPage('?draft_id=draft-2');
    await screen.findByText('AI生成测试用例');
    await userEvent.click(screen.getByRole('button', { name: '关闭草稿对话框' }));

    expect(mockedTestCases.rejectDraft).not.toHaveBeenCalled();
  });

  it('a failed rejection keeps the draft review open and shows the error', async () => {
    mockedTestCases.getDraft.mockResolvedValue(response({
        id: 'draft-3',
        test_type: 'functional',
        accepted: null,
        payload: { test_cases: [{ title: 'x', item_id: 'i-3' }] },
      }));
    mockedTestCases.rejectDraft.mockRejectedValue(new Error('network down'));

    renderPage('?draft_id=draft-3');
    await screen.findByText('AI生成测试用例');

    await userEvent.click(screen.getByRole('button', { name: '拒绝草稿' }));
    expect(await screen.findByText('拒绝失败，草稿仍保留在待处理列表')).toBeInTheDocument();
    // Dialog stays open — the draft was NOT consumed.
    expect(screen.getByRole('heading', { name: 'AI生成测试用例' })).toBeInTheDocument();
  });

  it('shows the committed rejection receipt and disables further decisions', async () => {
    mockedTestCases.getDraft.mockResolvedValue(response({
      id: 'draft-rejected',
      revision: 1,
      test_type: 'functional',
      accepted: null,
      payload: { test_cases: [{ title: '待拒绝用例', item_id: 'item-rejected' }] },
    }));
    mockedTestCases.rejectDraft.mockResolvedValue(response({
      id: 'draft-rejected',
      revision: 2,
      accepted: false,
      feedback: '需要补充场景',
      payload: { test_cases: [{ title: '待拒绝用例', item_id: 'item-rejected' }] },
    }));

    renderPage('?draft_id=draft-rejected');
    await screen.findByTestId('draft-review-panel');
    await userEvent.type(screen.getByRole('textbox', { name: '拒绝原因' }), '需要补充场景');
    await userEvent.click(screen.getByTestId('draft-reject'));

    expect(await screen.findByTestId('draft-decision')).toHaveTextContent('草稿已拒绝');
    expect(screen.queryByTestId('draft-adopt')).not.toBeInTheDocument();
    expect(mockedTestCases.rejectDraft).toHaveBeenCalledWith('draft-rejected', expect.objectContaining({
      feedback: '需要补充场景',
      expected_revision: 1,
    }));
  });

  it('lets reviewers edit and persist acceptance coverage before adoption', async () => {
    const payload = {
      acceptance_items: [
        { id: 'ac-1', text: '密码错误时拒绝登录' },
        { id: 'ac-2', text: '连续失败后锁定账号' },
      ],
      test_cases: [{
        item_id: 'case-1',
        title: '错误密码拒绝登录',
        covered_acceptance_item_ids: ['ac-1'],
      }],
    };
    mockedTestCases.getDraft.mockResolvedValue(response({
      id: 'draft-coverage', revision: 1, test_type: 'functional', accepted: null, payload,
    }));
    mockedTestCases.updateDraft.mockResolvedValue(response({
      id: 'draft-coverage', revision: 2, test_type: 'functional', accepted: null,
      payload: { ...payload, test_cases: [{ ...payload.test_cases[0], covered_acceptance_item_ids: ['ac-1', 'ac-2'] }] },
    }));

    renderPage('?draft_id=draft-coverage');
    expect(await screen.findByLabelText('条目 1 覆盖验收项 密码错误时拒绝登录')).toBeChecked();
    const secondCriterion = screen.getByLabelText('条目 1 覆盖验收项 连续失败后锁定账号');
    expect(secondCriterion).not.toBeChecked();
    await userEvent.click(secondCriterion);
    await userEvent.click(screen.getByTestId('draft-save'));

    await waitFor(() => expect(mockedTestCases.updateDraft).toHaveBeenCalledWith('draft-coverage', {
      expected_revision: 1,
      items: [{
        item_id: 'case-1',
        title: '错误密码拒绝登录',
        steps: null,
        expected_result: null,
        covered_acceptance_item_ids: ['ac-1', 'ac-2'],
      }],
    }));
  });

  it('does not invent pending drafts when the list request fails', async () => {
    mockedTestCases.listDrafts.mockRejectedValue(new Error('down'));
    renderPage();
    await waitFor(() =>
      expect(screen.queryByText(/份 AI 用例草稿待处理/)).not.toBeInTheDocument(),
    );
  });
});
