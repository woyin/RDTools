import { describe, it, expect } from 'vitest';
import { daysBetween, formatSize, formatTime, parseDate } from '../../utils/format';

describe('formatSize', () => {
  it('returns 0 B for falsy input', () => {
    expect(formatSize(0)).toBe('0 B');
    expect(formatSize(null)).toBe('0 B');
    expect(formatSize(undefined)).toBe('0 B');
  });

  it('formats bytes', () => {
    expect(formatSize(500)).toBe('500 B');
  });

  it('formats KB', () => {
    expect(formatSize(2048)).toBe('2.0 KB');
  });

  it('formats MB', () => {
    expect(formatSize(5 * 1024 * 1024)).toBe('5.0 MB');
  });

  it('formats GB', () => {
    expect(formatSize(3 * 1024 * 1024 * 1024)).toBe('3.0 GB');
  });
});

describe('formatTime', () => {
  it('returns minutes ago within the hour', () => {
    const d = new Date(Date.now() - 5 * 60000).toISOString();
    expect(formatTime(d)).toBe('5分钟前');
  });

  it('returns hours ago within the day', () => {
    const d = new Date(Date.now() - 3 * 3600000).toISOString();
    expect(formatTime(d)).toBe('3小时前');
  });

  it('returns a date for older timestamps', () => {
    const d = new Date('2020-01-01T00:00:00Z').toISOString();
    expect(formatTime(d)).toMatch(/\d{4}\/\d{1,2}\/\d{1,2}/);
  });
});

describe('daysBetween', () => {
  it('computes days between dates', () => {
    expect(daysBetween('2026-01-01', '2026-01-10')).toBe(9);
  });

  it('returns 0 for same day', () => {
    expect(daysBetween('2026-01-01', '2026-01-01')).toBe(0);
  });
});

describe('parseDate', () => {
  it('returns null for empty input', () => {
    expect(parseDate('')).toBeNull();
    expect(parseDate(null)).toBeNull();
  });

  it('parses a valid date string', () => {
    const result = parseDate('2026-01-01T00:00:00Z');
    expect(result).toBeInstanceOf(Date);
  });
});
