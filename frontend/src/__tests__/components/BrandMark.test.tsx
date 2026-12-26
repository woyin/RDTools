import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import BrandMark from '../../components/BrandMark';

describe('BrandMark', () => {
  it('renders an accessible RDTools mark with unique gradient ids', () => {
    const { container } = render(
      <>
        <BrandMark size={40} />
        <BrandMark size={24} />
      </>,
    );
    expect(screen.getAllByRole('img', { name: 'RDTools' })).toHaveLength(2);
    const gradients = Array.from(container.querySelectorAll('linearGradient')).map((el) => el.id);
    expect(gradients.length).toBeGreaterThanOrEqual(4);
    expect(new Set(gradients).size).toBe(gradients.length);
  });

  it('can render as a decorative mark without a role', () => {
    const { container } = render(<BrandMark size={16} title="" />);
    expect(screen.queryByRole('img')).toBeNull();
    expect(container.querySelector('svg')?.getAttribute('aria-hidden')).toBe('true');
  });
});
