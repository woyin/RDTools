import { describe, expect, it } from 'vitest';
import { toBurnupChartData, toBurndownChartData, type BurnupReport, type BurndownReport } from '../../lib/sprintReports';

describe('sprint report chart adapters', () => {
  it('joins every burndown point by date and leaves missing actual history empty', () => {
    const report: BurndownReport = {
      ideal_line: [
        { date: '2026-09-28', points: 10 },
        { date: '2026-09-29', points: 5 },
        { date: '2026-09-30', points: 0 },
      ],
      actual_line: [
        { date: '2026-09-28', points: 8, unknown_story_points_count: 1 },
        { date: '2026-09-30', points: 11, unknown_story_points_count: 1 },
      ],
      scope_change_line: [],
      history_warning: '缺少快照',
    };

    expect(toBurndownChartData(report)).toEqual([
      { date: '2026-09-28', ideal: 10, actual: 8 },
      { date: '2026-09-29', ideal: 5, actual: null },
      { date: '2026-09-30', ideal: 0, actual: 11 },
    ]);
  });

  it('joins burnup scope and completion without inventing dates', () => {
    const report: BurnupReport = {
      scope_line: [
        { date: '2026-09-28', points: 10 },
        { date: '2026-09-30', points: 13 },
      ],
      completed_line: [
        { date: '2026-09-28', points: 2 },
        { date: '2026-09-29', points: 5 },
        { date: '2026-09-30', points: 2 },
      ],
      scope_change_line: [],
      history_warning: null,
    };

    expect(toBurnupChartData(report)).toEqual([
      { date: '2026-09-28', total: 10, completed: 2 },
      { date: '2026-09-29', total: null, completed: 5 },
      { date: '2026-09-30', total: 13, completed: 2 },
    ]);
  });
});
