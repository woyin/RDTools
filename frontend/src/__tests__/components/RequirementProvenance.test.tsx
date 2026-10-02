import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import RequirementProvenance, { editedProvenance } from '../../components/RequirementProvenance';

describe('requirement source review', () => {
  it('distinguishes model references, pending assumptions and human edits', () => {
    const source = { source_facts: [{ id: 'f1', quote: '可以查看' }], criteria: [{ index: 0, fact_ids: ['f1'], certainty: 'fact' }], pending_criteria: [{ text: '仅管理员可查看', certainty: 'assumption', reason: '权限未知' }] };
    const { rerender } = render(<RequirementProvenance value={source} />);
    expect(screen.getByText(/请核对含义/)).toBeInTheDocument();
    expect(screen.getByText(/未加入标准/)).toHaveTextContent('仅管理员可查看');
    rerender(<RequirementProvenance value={editedProvenance(source)} />);
    expect(screen.getByText(/原引用不再证明当前内容/)).toBeInTheDocument();
    expect(source.criteria[0]).not.toHaveProperty('review_status');
  });
});
