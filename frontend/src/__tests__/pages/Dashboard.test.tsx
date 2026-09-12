/** A22: dashboard panels report real remote state — mock fallbacks are gone
 * and one panel's failure never fakes or erases another's success. */

import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import type { AxiosResponse } from 'axios';
import Dashboard from '../../pages/Dashboard';
import { activitiesApi, projectsApi, requirementsApi } from '../../api/client';

vi.mock('../../api/client', () => ({
  projectsApi: { list: vi.fn() },
  requirementsApi: { list: vi.fn() },
  activitiesApi: { list: vi.fn() },
}));

const mockedProjects = vi.mocked(projectsApi);
const mockedRequirements = vi.mocked(requirementsApi);
const mockedActivities = vi.mocked(activitiesApi);

function response<T>(data: T): AxiosResponse<T> {
  return { data } as unknown as AxiosResponse<T>;
}

function renderPage() {
  return render(
    <MemoryRouter>
      <Dashboard />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.setItem('selectedProjectId', 'p-1');
  mockedProjects.list.mockResolvedValue(response([]));
  mockedRequirements.list.mockResolvedValue(response([]));
  mockedActivities.list.mockResolvedValue(response([]));
});

describe('Dashboard remote state honesty (A22)', () => {
  it('renders successful panels independently of failing ones', async () => {
    mockedProjects.list.mockResolvedValue(
      response([{ id: 'p1', name: '真实项目', key: 'REAL', status: '进行中' }]),
    );
    mockedRequirements.list.mockRejectedValue(new Error('requirements down'));
    mockedActivities.list.mockRejectedValue(new Error('activities down'));

    renderPage();

    // Success panel shows real data…
    expect(await screen.findByText('真实项目')).toBeInTheDocument();
    // …while failed panels show their own errors, not fake content.
    expect(await screen.findByTestId('dashboard-error-需求')).toBeInTheDocument();
    expect(await screen.findByTestId('dashboard-error-动态')).toBeInTheDocument();
    expect(screen.queryByText('用户登录功能优化')).not.toBeInTheDocument();
    expect(screen.queryByText('智能客服系统')).not.toBeInTheDocument();
  });

  it('shows empty states (not demo stats) for an empty project', async () => {
    renderPage();
    await waitFor(() => expect(screen.getAllByText(/暂无/).length).toBe(3));
    expect(screen.queryByText('智能客服系统')).not.toBeInTheDocument();
    expect(screen.queryByText('用户登录功能优化')).not.toBeInTheDocument();
  });

  it('a refresh recovers failed panels', async () => {
    mockedProjects.list.mockRejectedValueOnce(new Error('down'));
    mockedRequirements.list.mockRejectedValueOnce(new Error('down'));
    mockedActivities.list.mockRejectedValueOnce(new Error('down'));
    renderPage();
    expect(await screen.findByTestId('dashboard-error-项目')).toBeInTheDocument();

    // Everything works on retry.
    mockedProjects.list.mockResolvedValue(
      response([{ id: 'p2', name: '恢复项目', key: 'OK', status: '进行中' }]),
    );
    await userEvent.click(screen.getByTestId('dashboard-retry'));
    expect(await screen.findByText('恢复项目')).toBeInTheDocument();
    expect(screen.queryByTestId('dashboard-error-项目')).not.toBeInTheDocument();
  });
});
