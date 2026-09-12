/** A23: the repositories page never fakes success — failed creations don't
 * enter the list, failed file reads never show demo source, and empty repos
 * render as genuinely empty. */

import React from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import Repositories from '../../pages/Repositories';
import { projectsApi, reposApi } from '../../api/client';

vi.mock('../../api/client', () => ({
  reposApi: {
    list: vi.fn(),
    get: vi.fn(),
    create: vi.fn(),
    getTree: vi.fn(),
    getCommits: vi.fn(),
    getBlob: vi.fn(),
  },
  projectsApi: { list: vi.fn() },
}));

const mockedRepos = vi.mocked(reposApi);
const mockedProjects = vi.mocked(projectsApi);

function renderPage() {
  return render(
    React.createElement(MemoryRouter, null, React.createElement(Repositories)),
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  mockedProjects.list.mockResolvedValue({ data: [{ id: 1, name: '项目A', key: 'PA' }] });
  mockedRepos.list.mockResolvedValue({ data: [] });
  mockedRepos.getTree.mockResolvedValue({ data: [] });
  mockedRepos.getCommits.mockResolvedValue({ data: [] });
  mockedRepos.getBlob.mockResolvedValue({ data: { content: '' } });
  mockedRepos.create.mockResolvedValue({ data: {} });
});

describe('Repositories real operations (A23)', () => {
  it('does not add a local fake repo when creation fails', async () => {
    mockedRepos.create.mockRejectedValue(new Error('backend rejected'));
    renderPage();

    await userEvent.click(screen.getByRole('button', { name: /添加仓库/ }));
    await userEvent.type(screen.getByPlaceholderText('如: my-project'), '假仓库');
    await userEvent.type(screen.getByPlaceholderText('https://gitlab.com/group/repo'), 'https://example.com/x.git');
    await userEvent.selectOptions(screen.getByDisplayValue('请选择项目'), '1');
    await userEvent.click(screen.getByTestId('repo-create-submit'));

    expect(await screen.findByTestId('repo-create-error')).toBeInTheDocument();
    // The list stays empty — no fake local record with a Date.now() id.
    expect(screen.queryByText('假仓库')).not.toBeInTheDocument();
    // Form kept for retry.
    expect(screen.getByPlaceholderText('如: my-project')).toHaveValue('假仓库');
  });

  it('uses the backend ID for a successful creation', async () => {
    mockedRepos.create.mockResolvedValue({
      data: { id: 'backend-77', name: '真仓库', url: 'https://example.com/r.git', default_branch: 'main', description: '' },
    });
    renderPage();

    await userEvent.click(screen.getByRole('button', { name: /添加仓库/ }));
    await userEvent.type(screen.getByPlaceholderText('如: my-project'), '真仓库');
    await userEvent.type(screen.getByPlaceholderText('https://gitlab.com/group/repo'), 'https://example.com/r.git');
    await userEvent.selectOptions(screen.getByDisplayValue('请选择项目'), '1');
    await userEvent.click(screen.getByTestId('repo-create-submit'));

    await waitFor(() => expect(screen.getByText('真仓库')).toBeInTheDocument());
    expect(mockedRepos.create).toHaveBeenCalledTimes(1);
  });

  it('a failed file read shows an error instead of demo source', async () => {
    mockedRepos.list.mockResolvedValue({
      data: [{ id: 9, name: '空仓库', url: 'https://example.com/e.git', default_branch: 'main', description: '' }],
    });
    mockedRepos.getTree.mockRejectedValue(new Error('repo unreachable'));
    renderPage();

    await userEvent.click(await screen.findByText('空仓库'));
    // Explicit failure, no fabricated file tree.
    expect(await screen.findByTestId('repo-tree-error')).toBeInTheDocument();
  });

  it('an empty repo shows as empty, not with demo files', async () => {
    mockedRepos.list.mockResolvedValue({
      data: [{ id: 10, name: '真空仓库', url: 'https://example.com/e2.git', default_branch: 'main', description: '' }],
    });
    mockedRepos.getTree.mockResolvedValue({ data: [] });
    renderPage();

    await userEvent.click(await screen.findByText('真空仓库'));
    await waitFor(() => expect(mockedRepos.getTree).toHaveBeenCalled());
    // Demo tree entries must never appear.
    expect(screen.queryByText('components')).not.toBeInTheDocument();
  });
});
