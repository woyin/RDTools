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

    render(<SummaryButton text="some text to summarize" />);

    fireEvent.click(screen.getByText('摘要'));

    await waitFor(() => {
      expect(aiApi.summarize).toHaveBeenCalledWith({ text: 'some text to summarize', max_length: 'medium' });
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
});
