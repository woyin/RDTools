import React from 'react';
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import '../../test/mocks/api';
import { aiApi } from '../../api/client';
import AIAssistTextarea from '../../components/AIAssistTextarea';

describe('AIAssistTextarea', () => {
  it('renders textarea and action buttons', () => {
    render(<AIAssistTextarea value="" onChange={() => {}} />);

    expect(screen.getByRole('textbox')).toBeInTheDocument();
    expect(screen.getByText('改进')).toBeInTheDocument();
    expect(screen.getByText('简化')).toBeInTheDocument();
    expect(screen.getByText('翻译英文')).toBeInTheDocument();
    expect(screen.getByText('翻译中文')).toBeInTheDocument();
    expect(screen.getByText('生成')).toBeInTheDocument();
    expect(screen.getByText('修正语法')).toBeInTheDocument();
  });

  it('disables buttons when loading', async () => {
    vi.mocked(aiApi.assist).mockImplementationOnce(() => new Promise(() => {}));

    render(<AIAssistTextarea value="test" onChange={() => {}} />);

    const button = screen.getByRole('button', { name: '改进' });
    fireEvent.click(button);

    await waitFor(() => {
      expect(button).toBeDisabled();
    });
  });

  it('calls aiApi.assist when clicking a button', async () => {
    vi.mocked(aiApi.assist).mockResolvedValueOnce({ data: { result: 'improved text' } });
    const onChange = vi.fn();

    render(<AIAssistTextarea value="test" onChange={onChange} />);

    fireEvent.click(screen.getByText('改进'));

    await waitFor(() => {
      expect(aiApi.assist).toHaveBeenCalledWith({
        text: 'test',
        action: 'improve',
        context: undefined,
      });
    });
  });
});
