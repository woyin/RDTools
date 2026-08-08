import { describe, it, expect } from 'vitest';
import {
  flattenRequirements,
  getTypeGroup,
  normalizeProcess,
  normalizeRun,
} from '../../utils/normalize';

describe('getTypeGroup', () => {
  it('returns group for known type', () => {
    expect(getTypeGroup('business')).toBe('business');
    expect(getTypeGroup('solution_functional')).toBe('solution');
    expect(getTypeGroup('constraint')).toBe('constraint');
  });

  it('returns the type itself when unknown', () => {
    expect(getTypeGroup('mystery')).toBe('mystery');
  });
});

describe('flattenRequirements', () => {
  it('flattens nested requirements depth-first', () => {
    const items = [
      { id: 1, children: [{ id: 2, children: [{ id: 3 }] }, { id: 4 }] },
      { id: 5 },
    ];
    const flat = flattenRequirements(items);
    expect(flat.map((i) => i.id)).toEqual([1, 2, 3, 4, 5]);
  });

  it('handles empty input', () => {
    expect(flattenRequirements()).toEqual([]);
    expect(flattenRequirements([])).toEqual([]);
  });

  it('handles items with no children', () => {
    expect(flattenRequirements([{ id: 1 }, { id: 2 }])).toHaveLength(2);
  });
});

describe('normalizeRun', () => {
  it('defaults results to an empty array', () => {
    expect(normalizeRun({ id: 1 })).toEqual({ id: 1, results: [] });
  });

  it('preserves existing results', () => {
    expect(normalizeRun({ id: 1, results: ['a'] })).toEqual({ id: 1, results: ['a'] });
  });
});

describe('normalizeProcess', () => {
  it('sorts stages by sort_order', () => {
    const process = {
      stages: [
        { name: 'b', sort_order: 2 },
        { name: 'a', sort_order: 1 },
        { name: 'c', sort_order: 0 },
      ],
    };
    const result = normalizeProcess(process);
    expect(result.stages.map((s) => s.name)).toEqual(['c', 'a', 'b']);
  });

  it('defaults stages to an empty array', () => {
    expect(normalizeProcess({ id: 1 })).toEqual({ id: 1, stages: [] });
  });
});
