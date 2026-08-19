import React from 'react';
import { beforeEach, describe, it, expect, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import '../../test/mocks/api';
import { aiEnhancementApi } from '../../api/client';
import DuplicateWarning from '../../components/DuplicateWarning';

describe('DuplicateWarning', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders nothing when title is empty', () => {
    const { container } = render(<DuplicateWarning title="" />);
    expect(container.firstChild).toBeNull();
  });

  it('renders nothing when no duplicates found', async () => {
    vi.mocked(aiEnhancementApi.detectDuplicates).mockResolvedValueOnce({ data: { data: { duplicates: [] } } });

    const { container } = render(<DuplicateWarning title="test title" />);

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
});
