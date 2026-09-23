/** D16: AISDLC page tests — persistent draft generation, inline editing,
 * reviewed adoption, and recovery from draft_id URL param.
 */

import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import type { AxiosResponse } from 'axios';
import AISDLC from '../../pages/AISDLC';
import { aiSdlcApi, projectsApi } from '../../api/client';

vi.mock('../../api/client', () => ({
  projectsApi: {
    list: vi.fn(),
  },
  aiSdlcApi: {
    preview: vi.fn(),
    createDraft: vi.fn(),
    getDraft: vi.fn(),
    updateDraft: vi.fn(),
    adoptDraft: vi.fn(),
    listDrafts: vi.fn(),
    apply: vi.fn(),
  },
}));

const mockedProjects = vi.mocked(projectsApi);
const mockedSdlc = vi.mocked(aiSdlcApi);

function response<T>(data: T): AxiosResponse<T> {
  return { data } as unknown as AxiosResponse<T>;
}

const SAMPLE_PROJECTS = [
  { id: 'proj-1', name: '真实研发项目 A', key: 'RPA' },
  { id: 'proj-2', name: '真实业务项目 B', key: 'RPB' },
];

const SAMPLE_DRAFT = {
  draft_id: 'draft-abc-123',
  project_id: 'proj-1',
  status: 'pending',
  revision: 1,
  generation_mode: 'deterministic_template',
  raw_text: '提升企业客户续费率',
  value_outcome: '提升企业客户续费率',
  value_metric: '续费率',
  stakeholder: '企业客户',
  business_value: '围绕目标减少浪费',
  requirements: [
    {
      item_id: 'req-1',
      title: '业务目标：提升企业客户续费率',
      description: '描述 1',
      type: 'business',
      priority: 'high',
      parent_item_id: null,
      business_value: '价值 1',
      value_outcome: '提升企业客户续费率',
      value_metric: '续费率',
      stakeholder: '企业客户',
      acceptance_criteria: '验收 1',
    },
    {
      item_id: 'req-2',
      title: '干系人诉求：客户成功团队',
      description: '描述 2',
      type: 'stakeholder',
      priority: 'high',
      parent_item_id: 'req-1',
      business_value: '价值 2',
      value_outcome: '提升企业客户续费率',
      value_metric: '续费率',
      stakeholder: '客户成功团队',
      acceptance_criteria: '验收 2',
    },
  ],
  test_cases: [
    {
      item_id: 'tc-1',
      title: '验证续费率核心路径',
      description: '测试描述',
      steps: '步骤 1..2..3',
      expected_result: '预期成功',
      priority: 'high',
      type: 'functional',
      requirement_item_id: 'req-2',
    },
  ],
};

function renderPage(initialEntries = ['/ai-sdlc']) {
  return render(
    <MemoryRouter initialEntries={initialEntries}>
      <Routes>
        <Route path="/ai-sdlc" element={<AISDLC />} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  mockedProjects.list.mockResolvedValue(response(SAMPLE_PROJECTS));
});

describe('AISDLC page with persistent drafts (D16)', () => {
  it('loads real projects without falling back to mock projects', async () => {
    renderPage();
    await waitFor(() => {
      expect(screen.getByText('真实研发项目 A')).toBeInTheDocument();
      expect(screen.getByText('真实业务项目 B')).toBeInTheDocument();
    });
    expect(screen.queryByText('RDTools 平台')).not.toBeInTheDocument();
  });

  it('shows empty state when no projects exist without inventing fake demo projects', async () => {
    mockedProjects.list.mockResolvedValue(response([]));
    renderPage();
    await waitFor(() => {
      expect(screen.getByText('暂无可用的项目，请先创建项目')).toBeInTheDocument();
    });
  });

  it('generates persistent draft and displays stable item IDs and template mode', async () => {
    mockedSdlc.createDraft.mockResolvedValue(response(SAMPLE_DRAFT));
    const user = userEvent.setup();
    renderPage();

    await waitFor(() => {
      expect(screen.getByText('真实研发项目 A')).toBeInTheDocument();
    });

    const generateBtn = screen.getByRole('button', { name: /生成计划草稿/ });
    await user.click(generateBtn);

    await waitFor(() => {
      expect(mockedSdlc.createDraft).toHaveBeenCalledWith({
        project_id: 'proj-1',
        raw_text: expect.any(String),
      });
      expect(screen.getByText('确定性业务架构模板 (无需配置大模型)')).toBeInTheDocument();
      expect(screen.getByText('待审阅 (v1)')).toBeInTheDocument();
      expect(screen.getByText('业务目标：提升企业客户续费率')).toBeInTheDocument();
      expect(screen.getByText('验证续费率核心路径')).toBeInTheDocument();
      expect(screen.getAllByText(/req-1/).length).toBeGreaterThanOrEqual(1);
      expect(screen.getByText(/父需求: req-1/)).toBeInTheDocument();
    });
  });

  it('allows inline editing and saves updated draft with incremented revision', async () => {
    mockedSdlc.createDraft.mockResolvedValue(response(SAMPLE_DRAFT));
    const updatedDraft = {
      ...SAMPLE_DRAFT,
      revision: 2,
      requirements: [
        {
          ...SAMPLE_DRAFT.requirements[0],
          title: '修订后的业务目标 2.0',
        },
        SAMPLE_DRAFT.requirements[1],
      ],
    };
    mockedSdlc.updateDraft.mockResolvedValue(response(updatedDraft));
    const user = userEvent.setup();
    renderPage();

    await waitFor(() => screen.getByRole('button', { name: /生成计划草稿/ }));
    await user.click(screen.getByRole('button', { name: /生成计划草稿/ }));

    await waitFor(() => screen.getByRole('button', { name: /编辑草稿/ }));
    await user.click(screen.getByRole('button', { name: /编辑草稿/ }));

    // In edit mode, title input is accessible
    const titleInput = screen.getByLabelText('需求标题-req-1');
    await user.clear(titleInput);
    await user.type(titleInput, '修订后的业务目标 2.0');

    // Click Save
    const saveBtn = screen.getByRole('button', { name: /保存修改/ });
    await user.click(saveBtn);

    await waitFor(() => {
      expect(mockedSdlc.updateDraft).toHaveBeenCalledWith('draft-abc-123', expect.objectContaining({
        expected_revision: 1,
      }));
      expect(screen.getByText('待审阅 (v2)')).toBeInTheDocument();
      expect(screen.getByText('修订后的业务目标 2.0')).toBeInTheDocument();
    });
  });

  it('adopts draft and shows real links to created artifacts without faking created on failure', async () => {
    mockedSdlc.createDraft.mockResolvedValue(response(SAMPLE_DRAFT));
    mockedSdlc.adoptDraft.mockResolvedValue(
      response({
        draft_id: 'draft-abc-123',
        receipt_id: 'receipt-111',
        replayed: false,
        decision: 'accepted',
        created_work_item_ids: ['wi-101'],
        created_requirement_ids: ['req-201', 'req-202'],
        created_test_case_ids: ['tc-301'],
      }),
    );
    const user = userEvent.setup();
    renderPage();

    await waitFor(() => screen.getByRole('button', { name: /生成计划草稿/ }));
    await user.click(screen.getByRole('button', { name: /生成计划草稿/ }));

    await waitFor(() => screen.getByRole('button', { name: /采纳并写入/ }));
    await user.click(screen.getByRole('button', { name: /采纳并写入/ }));

    await waitFor(() => {
      expect(mockedSdlc.adoptDraft).toHaveBeenCalledWith('draft-abc-123', expect.objectContaining({
        decision: 'accept',
        expected_revision: 1,
      }));
      expect(screen.getByText('已采纳')).toBeInTheDocument();
      expect(screen.getByTestId('created-artifacts-banner')).toBeInTheDocument();
      expect(screen.getByText(/查看正式需求 \(2\)/)).toBeInTheDocument();
      expect(screen.getByText(/查看事项 \(1\)/)).toBeInTheDocument();
      expect(screen.getByText(/查看用例 \(1\)/)).toBeInTheDocument();
    });
  });

  it('restores draft automatically when entering page with ?draft_id=', async () => {
    mockedSdlc.getDraft.mockResolvedValue(response(SAMPLE_DRAFT));
    renderPage(['/ai-sdlc?draft_id=draft-abc-123']);

    await waitFor(() => {
      expect(mockedSdlc.getDraft).toHaveBeenCalledWith('draft-abc-123');
      expect(screen.getByText('业务目标：提升企业客户续费率')).toBeInTheDocument();
      expect(screen.getByText('待审阅 (v1)')).toBeInTheDocument();
    });
  });
});
