import { vi } from 'vitest';

export const mockApi = {
  get: vi.fn(() => Promise.resolve({ data: {} })),
  post: vi.fn(() => Promise.resolve({ data: {} })),
  put: vi.fn(() => Promise.resolve({ data: {} })),
  delete: vi.fn(() => Promise.resolve({ data: {} })),
};

vi.mock('../../api/client', () => ({
  default: mockApi,
  api: mockApi,
  aiApi: {
    status: vi.fn(() => Promise.resolve({ data: { configured: true, provider: 'openai', model: 'gpt-test', api_host: 'example.test', embedding: { available: true, mode: 'semantic', model: 'text-embedding-3-small' }, stub_responses: false } })),
    assist: vi.fn(() => Promise.resolve({ data: { result: '' } })),
    summarize: vi.fn(() => Promise.resolve({ data: { summary: 'Test summary', key_points: ['Point 1'] } })),
  },
  aiEnhancementApi: {
    detectDuplicates: vi.fn(() => Promise.resolve({ data: { data: { duplicates: [] } } })),
  },
  projectsApi: {
    aiFeatures: vi.fn(() => Promise.resolve({ data: { features: [{ id: 'duplicate.detect', enabled: true }] } })),
  },
  workItemsApi: {
    list: vi.fn(),
    links: { create: vi.fn(() => Promise.resolve({ data: {} })) },
  },
  authApi: { me: vi.fn(() => Promise.resolve({ data: { id: '1', name: 'Test', role: 'admin' } })) },
  searchApi: { search: vi.fn() },
  wikiApi: { listPages: vi.fn(), getComments: vi.fn() },
}));
