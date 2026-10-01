import React from 'react';
import { beforeEach, describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import '../../test/mocks/api';
import { aiApi } from '../../api/client';
import SummaryButton from '../../components/SummaryButton';

describe('SummaryButton', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('triggers aiApi.summarize on button click', async () => {
    vi.mocked(aiApi.summarize).mockResolvedValueOnce({
      data: { summary: 'Test summary', key_points: ['Point 1'] },
    });

    render(<SummaryButton text="some text to summarize" projectId="project-1" />);

    fireEvent.click(screen.getByText('摘要'));

    await waitFor(() => {
      expect(aiApi.summarize).toHaveBeenCalledWith({ text: 'some text to summarize', project_id: 'project-1', max_length: 'medium' });
    });
  });

  it('shows spinner while loading', async () => {
    vi.mocked(aiApi.summarize).mockImplementationOnce(() => new Promise(() => {}));

    render(<SummaryButton text="some text" />);

    fireEvent.click(screen.getByText('摘要'));

    await waitFor(() => {
      expect(screen.getByRole('button')).toBeDisabled();
    });
  });

  it('marks a cached item summary stale and regenerates after the source revision changes', async () => {
    vi.mocked(aiApi.summarize)
      .mockResolvedValueOnce({ data: { summary: 'Old summary', key_points: [], source_revision: 4 } })
      .mockResolvedValueOnce({ data: { summary: 'Fresh summary', key_points: [], source_revision: 5 } });
    const { rerender } = render(<SummaryButton workItemId="item-1" projectId="project-1" sourceRevision={4} />);
    fireEvent.click(screen.getByRole('button', { name: '摘要' }));
    expect(await screen.findByText('Old summary')).toBeInTheDocument();

    rerender(<SummaryButton workItemId="item-1" projectId="project-1" sourceRevision={5} />);
    const refresh = screen.getByRole('button', { name: '摘要已过期，重新生成' });
    expect(screen.getByRole('status')).toHaveTextContent('较早版本');
    fireEvent.click(refresh);
    expect(await screen.findByText('Fresh summary')).toBeInTheDocument();
    expect(aiApi.summarize).toHaveBeenCalledTimes(2);
    expect(aiApi.summarize).toHaveBeenLastCalledWith({
      work_item_id: 'item-1', project_id: 'project-1', max_length: 'medium',
    });
  });
});
