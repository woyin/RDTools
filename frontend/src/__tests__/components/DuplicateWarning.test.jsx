import React from 'react';
import { beforeEach, describe, it, expect, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import '../../test/mocks/api';
import { aiEnhancementApi, projectsApi, workItemsApi } from '../../api/client';
import DuplicateWarning from '../../components/DuplicateWarning';

describe('DuplicateWarning', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(projectsApi.aiFeatures).mockResolvedValue({ data: { features: [{ id: 'duplicate.detect', enabled: true }] } });
  });

  it('renders nothing when title is empty', () => {
    const { container } = render(<DuplicateWarning title="" />);
    expect(container.firstChild).toBeNull();
  });

  it('renders nothing when no duplicates found', async () => {
    vi.mocked(aiEnhancementApi.detectDuplicates).mockResolvedValueOnce({ data: { data: { duplicates: [] } } });

    const { container } = render(<DuplicateWarning title="test title" projectId="1" />);

    await waitFor(() => {
      expect(aiEnhancementApi.detectDuplicates).toHaveBeenCalled();
    });

    expect(container.firstChild).toBeNull();
  });

  it('renders warning when duplicates exist', async () => {
    vi.mocked(aiEnhancementApi.detectDuplicates).mockResolvedValueOnce({
      data: {
        data: {
          duplicates: [
            { title: 'Duplicate 1', status: 'open', url: '/items/1' },
            { title: 'Duplicate 2', status: 'closed' },
          ],
        },
      },
    });

    render(<DuplicateWarning title="test title" description="desc" projectId="1" />);

    await waitFor(() => {
      expect(screen.getByText(/检测到可能重复的/)).toBeInTheDocument();
    });

    expect(screen.getByText('Duplicate 1')).toBeInTheDocument();
    expect(screen.getByText('Duplicate 2')).toBeInTheDocument();
    expect(screen.getByText('open')).toBeInTheDocument();
  });

  it('creates a duplicate relation only after an explicit click', async () => {
    vi.mocked(aiEnhancementApi.detectDuplicates).mockResolvedValueOnce({
      data: { data: { duplicates: [{ id: 'existing-1', key: 'DEMO-1', title: 'Existing item' }] } },
    });
    const user = userEvent.setup();
    render(<DuplicateWarning title="possible duplicate" projectId="project-1" workItemId="new-1" />);

    const button = await screen.findByRole('button', { name: '关联为重复' });
    expect(workItemsApi.links.create).not.toHaveBeenCalled();
    await user.click(button);
    await waitFor(() => expect(workItemsApi.links.create).toHaveBeenCalledWith('new-1', {
      link_type: 'duplicates', target_id: 'existing-1',
    }));
    expect(await screen.findByRole('status')).toHaveTextContent('已关联重复事项 DEMO-1');
  });
});
