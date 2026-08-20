import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { RiskTab } from '../../pages/Insights/tabs';
import type { RiskScanResult } from '../../pages/Insights/constants';

describe('Insights risk scan', () => {
  it('renders the worsening and monitoring values emitted by the AI risk contract', () => {
    const risks: RiskScanResult = {
      overall_risk_level: 'high',
      critical_count: 0,
      risks: [
        {
          title: 'Release readiness',
          severity: 'high',
          trend: 'worsening',
          time_sensitivity: 'monitoring',
          description: 'The release risk is increasing.',
        },
      ],
    };

    render(<RiskTab loading={false} risks={risks} onLoad={vi.fn()} disabled={false} />);

    expect(screen.getByText('恶化中')).toBeInTheDocument();
    expect(screen.getByText('持续观察')).toBeInTheDocument();
  });
});
