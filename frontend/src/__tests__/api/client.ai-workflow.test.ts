import { describe, it, expect, vi, beforeEach } from 'vitest';

const { mockInstance, createMock } = vi.hoisted(() => {
  const mockInstance = {
    get: vi.fn(),
    post: vi.fn(),
    put: vi.fn(),
    patch: vi.fn(),
    delete: vi.fn(),
    interceptors: {
      request: { use: vi.fn() },
      response: { use: vi.fn() },
    },
  };
  const createMock = vi.fn(() => mockInstance);
  return { mockInstance, createMock };
});

vi.mock('axios', () => ({
  default: {
    create: createMock,
  },
}));

import { workItemsApi, sprintsApi } from '../../api/client';

describe('ai workflow client contract', () => {
  beforeEach(() => {
    mockInstance.get.mockClear();
    mockInstance.post.mockClear();
    mockInstance.delete.mockClear();
  });

  it('requests the task book as a blob with optional revision', () => {
    workItemsApi.taskBook('wi-1');
    expect(mockInstance.get).toHaveBeenCalledWith('/work-items/wi-1/task-book', {
      params: {},
      responseType: 'blob',
    });

    workItemsApi.taskBook('wi-1', { revision: 7 });
    expect(mockInstance.get).toHaveBeenLastCalledWith('/work-items/wi-1/task-book', {
      params: { revision: 7 },
      responseType: 'blob',
    });
  });

  it('posts and reads draft adoption feedback', () => {
    workItemsApi.draftAdoptionFeedback('d-1', { usefulness: 'useful', reason: null });
    expect(mockInstance.post).toHaveBeenCalledWith('/work-items/ai-drafts/d-1/adoption-feedback', {
      usefulness: 'useful',
      reason: null,
    });

    workItemsApi.getDraftAdoptionFeedback('d-1');
    expect(mockInstance.get).toHaveBeenCalledWith('/work-items/ai-drafts/d-1/adoption-feedback');
  });

  it('lists, creates and deletes acceptance evidence', () => {
    workItemsApi.acceptanceEvidence('wi-1');
    expect(mockInstance.get).toHaveBeenCalledWith('/work-items/wi-1/acceptance-evidence');

    workItemsApi.createAcceptanceEvidence('wi-1', { kind: 'commit', sha: 'abc1234', expected_revision: 3 });
    expect(mockInstance.post).toHaveBeenCalledWith('/work-items/wi-1/acceptance-evidence', {
      kind: 'commit',
      sha: 'abc1234',
      expected_revision: 3,
    });

    workItemsApi.deleteAcceptanceEvidence('wi-1', 'ev-1');
    expect(mockInstance.delete).toHaveBeenCalledWith('/work-items/wi-1/acceptance-evidence/ev-1');
  });

  it('posts and reads schedule adoption feedback', () => {
    sprintsApi.scheduleAdoptionFeedback('s-1', 'sg-1', { usefulness: 'not_useful', reason: 'too broad' });
    expect(mockInstance.post).toHaveBeenCalledWith('/sprints/s-1/schedule-suggestions/sg-1/feedback', {
      usefulness: 'not_useful',
      reason: 'too broad',
    });

    sprintsApi.getScheduleAdoptionFeedback('s-1', 'sg-1');
    expect(mockInstance.get).toHaveBeenCalledWith('/sprints/s-1/schedule-suggestions/sg-1/feedback');
  });
});
