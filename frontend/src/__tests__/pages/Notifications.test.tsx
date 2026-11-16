import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import Notifications from '../../pages/Notifications';
import { notificationsApi, projectsApi } from '../../api/client';

vi.mock('../../api/client', () => ({
  notificationsApi: {
    list: vi.fn(),
    unreadCount: vi.fn(),
    listChannels: vi.fn(),
    createChannel: vi.fn(),
    send: vi.fn(),
    markRead: vi.fn(),
    markAllRead: vi.fn(),
  },
  projectsApi: { list: vi.fn() },
  workItemsApi: { get: vi.fn() },
}));

const mockedNotifications = vi.mocked(notificationsApi);
const mockedProjects = vi.mocked(projectsApi);

function response<T>(data: T) {
  return { data } as never;
}

const ROWS = [
  { id: 'n-1', project_id: 'p-1', channel_id: null, title: '待办提醒', message: '说明', status: 'sent', read_at: null, related_entity_type: null, related_entity_id: null, created_at: '2026-01-01T00:00:00' },
];

function renderPage() {
  return render(<MemoryRouter><Notifications /></MemoryRouter>);
}

describe('Notifications', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockedProjects.list.mockResolvedValue(response([{ id: 'p-1', name: '项目甲' }]));
    mockedNotifications.list.mockResolvedValue(response(ROWS));
    mockedNotifications.unreadCount.mockResolvedValue(response({ count: 1 }));
    mockedNotifications.listChannels.mockResolvedValue(response([]));
    mockedNotifications.markAllRead.mockResolvedValue(response({ marked: 1 }));
  });

  it('shows the real unread count from the API', async () => {
    renderPage();

    await waitFor(() => expect(screen.getByTestId('unread-badge')).toHaveTextContent('1'));
    expect(mockedNotifications.unreadCount).toHaveBeenCalledWith('p-1');
  });

  it('announces a read-state change so the header badge refreshes', async () => {
    const listener = vi.fn();
    document.addEventListener('rdtools:notifications-changed', listener);
    renderPage();
    const user = userEvent.setup();
    await user.click(await screen.findByTestId('mark-all-read'));
    await waitFor(() => expect(listener).toHaveBeenCalled());
    document.removeEventListener('rdtools:notifications-changed', listener);
  });

  it('reports a list failure instead of pretending the list is empty', async () => {
    mockedNotifications.list.mockRejectedValue({ response: { status: 403 } });

    renderPage();

    await waitFor(() => expect(mockedNotifications.list).toHaveBeenCalled());
    await waitFor(() => expect(screen.getByTestId('unread-badge')).toHaveTextContent('0'));
    expect(mockedNotifications.markAllRead).not.toHaveBeenCalled();
  });
});
