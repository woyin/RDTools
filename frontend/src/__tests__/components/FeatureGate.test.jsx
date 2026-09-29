import React from 'react';
import { beforeEach, describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { FeatureGate } from '../../App';
import useFeatures from '../../hooks/useFeatures';

vi.mock('../../hooks/useFeatures', () => ({
  default: vi.fn(),
}));

describe('FeatureGate (JR-B01)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders children when the module is enabled', () => {
    vi.mocked(useFeatures).mockReturnValue({ features: { insights: true } });
    render(
      <FeatureGate module="insights">
        <div>洞察内容</div>
      </FeatureGate>,
    );
    expect(screen.getByText('洞察内容')).toBeInTheDocument();
  });

  it('renders the disabled page when the module flag is false', () => {
    vi.mocked(useFeatures).mockReturnValue({ features: { insights: false } });
    render(
      <FeatureGate module="insights">
        <div>洞察内容</div>
      </FeatureGate>,
    );
    expect(screen.getByText('模块未启用')).toBeInTheDocument();
    expect(screen.queryByText('洞察内容')).not.toBeInTheDocument();
    expect(screen.getByText(/RDTOOLS_FEATURES__/)).toBeInTheDocument();
  });

  it('renders children while features are still loading (null)', () => {
    vi.mocked(useFeatures).mockReturnValue({ features: null });
    render(
      <FeatureGate module="insights">
        <div>洞察内容</div>
      </FeatureGate>,
    );
    expect(screen.getByText('洞察内容')).toBeInTheDocument();
  });
});
