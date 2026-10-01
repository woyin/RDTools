import React from 'react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

const { searchApi, filtersApi, workItemsApi, teamsApi, projectsApi } = vi.hoisted(() => ({
  searchApi: {
    rqlSearch: vi.fn(),
    rqlSuggest: vi.fn(),
    rqlExport: vi.fn(),
    nlQuery: vi.fn(),
  },
  filtersApi: {
    search: vi.fn(),
    save: vi.fn(),
    list: vi.fn(),
    update: vi.fn(),
  },
  workItemsApi: {
    bulkEdit: vi.fn(),
  },
  teamsApi: {
    listMembers: vi.fn(),
  },
  projectsApi: { aiFeatures: vi.fn() },
}));

vi.mock('../../../api/client', () => ({ searchApi, filtersApi, workItemsApi, teamsApi, projectsApi }));

import ItemNavigator from '../../../features/work-item-navigator/ItemNavigator';

function result(items: Array<Record<string, unknown>>) {
  return {
    data: { rql: '', total: items.length, page: 1, page_size: 25, items },
  };
}

const row = {
  id: 'wi-1',
  key: 'POOL-1',
  title: '登录失败',
  type: 'bug',
  status: 'needs_triage',
  priority: 'high',
  story_points: 3,
  revision: 2,
  updated_at: '2026-09-29T00:00:00Z',
};

function renderNavigator() {
  return render(
    React.createElement(
      MemoryRouter,
      null,
      React.createElement(ItemNavigator, { onSelect: () => {} }),
    ),
  );
}

describe('ItemNavigator', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    filtersApi.list.mockResolvedValue({ data: [] });
    projectsApi.aiFeatures.mockResolvedValue({ data: { features: [] } });
    teamsApi.listMembers.mockResolvedValue({
      data: [{ user_id: 'user-9', username: 'alice', full_name: '张三' }],
    });
  });

  it('renders translated statuses and supports key sorting', async () => {
    searchApi.rqlSearch.mockResolvedValue(result([{ ...row, status: 'in_progress' }]));
    renderNavigator();
    await userEvent.selectOptions(screen.getByTestId('cond-field-0'), 'type');
    await userEvent.type(screen.getByTestId('cond-value-0'), 'task');
    await userEvent.click(screen.getByTestId('run-search'));
    expect(await screen.findByTestId('result-row-POOL-1')).toHaveTextContent('进行中');
    await userEvent.click(screen.getByTestId('sort-by-key'));
    await waitFor(() => expect(searchApi.rqlSearch).toHaveBeenLastCalledWith(expect.objectContaining({ rql: expect.stringContaining('ORDER BY key ASC') })));
  });

  it('JR-U06: builds RQL from basic conditions and paginates results', async () => {
    const user = userEvent.setup();
    searchApi.rqlSearch.mockResolvedValue(result([row]));

    renderNavigator();

    await user.type(screen.getByTestId('cond-value-0'), 'bug');
    await user.click(screen.getByTestId('run-search'));

    await screen.findByTestId('results-table');
    expect(searchApi.rqlSearch).toHaveBeenCalledWith(
      expect.objectContaining({ rql: "status = 'bug' ORDER BY created DESC", page: 1 }),
    );
    expect(screen.getByTestId('results-total')).toHaveTextContent('共 1 条');
    expect(screen.getByTestId('page-indicator')).toHaveTextContent('1 / 1');
  });

  it('converts natural language to server-validated project-scoped RQL', async () => {
    const user = userEvent.setup();
    localStorage.setItem('selectedProjectId', 'project-1');
    projectsApi.aiFeatures.mockResolvedValue({ data: { features: [{ id: 'search.semantic', enabled: true }] } });
    searchApi.nlQuery.mockResolvedValue({ data: { data: {
      rql: "type = 'bug' AND statusCategory = in_progress",
      explanation: '查找当前项目的进行中缺陷',
      total: 1,
      items: [row],
    } } });

    renderNavigator();
    const queryInput = await screen.findByLabelText('自然语言搜索', { selector: 'input' });
    await user.type(queryInput, '找进行中的缺陷');
    await user.click(screen.getByRole('button', { name: '转换并搜索' }));

    expect(await screen.findByTestId('results-table')).toBeInTheDocument();
    expect(searchApi.nlQuery).toHaveBeenCalledWith({ query: '找进行中的缺陷', project_id: 'project-1' });
    expect(screen.getByTestId('rql-input')).toHaveValue("type = 'bug' AND statusCategory = in_progress");
    expect(screen.getByTestId('results-total')).toHaveTextContent('共 1 条');
  });

  it('JR-U06: switching to advanced mode carries the conditions over (no loss)', async () => {
    const user = userEvent.setup();
    searchApi.rqlSearch.mockResolvedValue(result([]));

    renderNavigator();

    // status = bug AND (change operator) → build via two conditions
    await user.type(screen.getByTestId('cond-value-0'), 'bug');
    await user.click(screen.getByTestId('cond-add'));
    await user.selectOptions(screen.getByTestId('cond-field-1'), 'priority');
    await user.type(screen.getByTestId('cond-value-1'), 'high');
    await user.click(screen.getByTestId('mode-advanced'));

    const input = screen.getByTestId('rql-input');
    expect(input).toHaveValue("status = 'bug' AND priority = 'high' ORDER BY created DESC");
  });

  it('JR-U06: advanced RQL switches back to basic mode without losing common conditions', async () => {
    const user = userEvent.setup();
    searchApi.rqlSearch.mockResolvedValue(result([]));

    renderNavigator();

    await user.click(screen.getByTestId('mode-advanced'));
    await user.type(
      screen.getByTestId('rql-input'),
      "type IN ('bug', 'task') AND priority = 'high' ORDER BY priority ASC",
    );
    await user.click(screen.getByTestId('mode-basic'));

    expect(screen.getByTestId('basic-panel')).toBeInTheDocument();
    expect(screen.getByTestId('cond-field-0')).toHaveValue('type');
    expect(screen.getByTestId('cond-op-0')).toHaveValue('IN');
    expect(screen.getByTestId('cond-value-0')).toHaveValue('bug,task');
    expect(screen.getByTestId('cond-field-1')).toHaveValue('priority');
    expect(screen.getByTestId('order-field')).toHaveValue('priority');
    expect(screen.getByTestId('order-dir')).toHaveValue('ASC');
  });

  it('JR-U06: syntax errors surface the position from the backend', async () => {
    const user = userEvent.setup();
    searchApi.rqlSearch.mockRejectedValue({
      response: { data: { detail: { message: '无法识别的字符', position: 7 } } },
    });

    renderNavigator();

    await user.click(screen.getByTestId('mode-advanced'));
    await user.type(screen.getByTestId('rql-input'), "status = 'bug'; DROP");
    await user.click(screen.getByTestId('run-search-advanced'));

    expect(await screen.findByTestId('rql-error-position')).toHaveTextContent('位置 7');
  });

  it('JR-U06: saved filters apply, favorite toggles, and legacy-only filters explain themselves', async () => {
    const user = userEvent.setup();
    searchApi.rqlSearch.mockResolvedValue(result([row]));
    const good = {
      id: 'f-1', name: '进行中缺陷', owner_id: 'u1', project_id: 'p1',
      is_shared: true, favorite: false, rql: "type = 'bug' AND status = 'in_progress'",
    };
    const legacy = {
      id: 'f-2', name: '旧条件', owner_id: 'u1', project_id: 'p1',
      is_shared: false, favorite: true, rql: null,
    };
    filtersApi.list.mockResolvedValue({ data: [good, legacy] });

    renderNavigator();

    await screen.findByTestId('saved-filters');
    await user.click(screen.getByTestId('apply-filter-f-1'));

    await screen.findByTestId('results-table');
    expect(screen.getByTestId('rql-input')).toHaveValue("type = 'bug' AND status = 'in_progress'");
    expect(searchApi.rqlSearch).toHaveBeenCalledWith(
      expect.objectContaining({ rql: "type = 'bug' AND status = 'in_progress'" }),
    );

    await user.click(screen.getByTestId('apply-filter-f-2'));
    expect(await screen.findByTestId('navigator-notice')).toHaveTextContent('包含无法迁移的旧条件');

    await user.click(screen.getByTestId('favorite-filter-f-1'));
    await waitFor(() =>
      expect(filtersApi.update).toHaveBeenCalledWith('f-1', { favorite: true }),
    );
  });

  it('JR-U06: saving the current query stores RQL with the chosen visibility', async () => {
    const user = userEvent.setup();
    searchApi.rqlSearch.mockResolvedValue(result([]));
    filtersApi.save.mockResolvedValue({ data: {} });
    localStorage.setItem('selectedProjectId', 'proj-1');

    renderNavigator();

    await user.click(screen.getByTestId('mode-advanced'));
    await user.type(screen.getByTestId('rql-input'), "type = 'bug'");
    await user.click(screen.getByTestId('run-search-advanced'));
    await screen.findByTestId('results-table');

    await user.type(screen.getByTestId('save-filter-name'), '我的缺陷');
    await user.click(screen.getByTestId('save-filter-shared'));
    await user.click(screen.getByTestId('save-filter'));

    await waitFor(() =>
      expect(filtersApi.save).toHaveBeenCalledWith(
        expect.objectContaining({
          name: '我的缺陷',
          rql: "type = 'bug'",
          is_shared: true,
          project_id: 'proj-1',
        }),
      ),
    );
  });

  it('JR-U07: bulk bar applies a status + assignee edit to the selected rows', async () => {
    const user = userEvent.setup();
    searchApi.rqlSearch.mockResolvedValue(result([row, { ...row, id: 'wi-2', key: 'POOL-2' }]));
    workItemsApi.bulkEdit.mockResolvedValue({ data: [] });
    localStorage.setItem('selectedProjectId', 'proj-1');

    renderNavigator();

    await user.click(screen.getByTestId('mode-advanced'));
    await user.type(screen.getByTestId('rql-input'), "type = 'bug'");
    await user.click(screen.getByTestId('run-search-advanced'));
    await screen.findByTestId('results-table');

    await user.click(screen.getByTestId('row-select-POOL-1'));
    await user.click(screen.getByTestId('row-select-POOL-2'));
    expect(screen.getByTestId('bulk-count')).toHaveTextContent('已选 2 项');

    await user.selectOptions(screen.getByTestId('bulk-status-select'), 'in_progress');
    await user.selectOptions(screen.getByTestId('bulk-assignee-select'), 'user-9');
    await user.click(screen.getByTestId('bulk-apply'));

    await waitFor(() =>
      expect(workItemsApi.bulkEdit).toHaveBeenCalledWith({
        ids: ['wi-1', 'wi-2'],
        status: 'in_progress',
        owner_id: 'user-9',
      }),
    );
    expect(await screen.findByTestId('navigator-notice')).toHaveTextContent('已批量更新 2 个事项');
  });

  it('JR-U07: a rejected bulk edit keeps the selection and explains the first reason', async () => {
    const user = userEvent.setup();
    searchApi.rqlSearch.mockResolvedValue(result([row]));
    workItemsApi.bulkEdit.mockRejectedValue({
      response: {
        data: {
          detail: {
            errors: [{ id: 'wi-1', code: 'invalid_transition', reason: '该事项已在进行中的迭代中' }],
          },
        },
      },
    });

    renderNavigator();

    await user.click(screen.getByTestId('mode-advanced'));
    await user.type(screen.getByTestId('rql-input'), "type = 'bug'");
    await user.click(screen.getByTestId('run-search-advanced'));
    await screen.findByTestId('results-table');

    await user.click(screen.getByTestId('row-select-POOL-1'));
    await user.selectOptions(screen.getByTestId('bulk-status-select'), 'done');
    await user.click(screen.getByTestId('bulk-apply'));

    expect(
      await screen.findByTestId('navigator-notice'),
    ).toHaveTextContent('批量编辑被拒绝：该事项已在进行中的迭代中（未做任何修改）');
  });
});
