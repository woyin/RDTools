import axios from 'axios';

const api = axios.create({
  baseURL: '/api/v1',
  headers: { 'Content-Type': 'application/json' },
});

api.interceptors.request.use((config) => {
  const token = localStorage.getItem('token');
  if (token) config.headers.Authorization = `Bearer ${token}`;
  return config;
});

api.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response?.status === 401) {
      localStorage.removeItem('token');
      window.location.href = '/login';
    }
    return Promise.reject(error);
  }
);

export default api;

export const projectsApi = {
  list: () => api.get('/projects'),
  get: (id) => api.get(`/projects/${id}`),
  create: (data) => api.post('/projects', data),
  update: (id, data) => api.put(`/projects/${id}`, data),
  delete: (id) => api.delete(`/projects/${id}`),
};

export const analyticsApi = {
  overview: (projectId) => api.get(`/analytics/projects/${projectId}/overview`),
  aiInsights: (projectId) => api.post(`/analytics/projects/${projectId}/ai-insights`),
};

export const traceabilityApi = {
  requirements: (projectId) => api.get(`/traceability/projects/${projectId}/requirements`),
  aiGapAnalysis: (projectId) => api.post(`/traceability/projects/${projectId}/ai-gap-analysis`),
};

export const permissionsApi = {
  matrix: (projectId) => api.get('/permissions/matrix', { params: { project_id: projectId } }),
  upsert: (data) => api.post('/permissions', data),
  update: (id, data) => api.put(`/permissions/${id}`, data),
};

export const workflowsApi = {
  list: (params = {}) => api.get('/workflows', { params }),
  create: (data) => api.post('/workflows', data),
  createFromTemplate: (data) => api.post('/workflows/from-template', data),
  update: (id, data) => api.put(`/workflows/${id}`, data),
  delete: (id) => api.delete(`/workflows/${id}`),
};

export const automationsApi = {
  list: (projectId) => api.get('/automations', { params: { project_id: projectId } }),
  create: (data) => api.post('/automations', data),
  update: (id, data) => api.put(`/automations/${id}`, data),
  delete: (id) => api.delete(`/automations/${id}`),
  listRuns: (id) => api.get(`/automations/${id}/runs`),
  simulate: (id, data) => api.post(`/automations/${id}/simulate`, data),
};

export const notificationsApi = {
  listChannels: (projectId) => api.get('/notifications/channels', { params: { project_id: projectId } }),
  createChannel: (data) => api.post('/notifications/channels', data),
  updateChannel: (id, data) => api.put(`/notifications/channels/${id}`, data),
  list: (projectId) => api.get('/notifications', { params: { project_id: projectId } }),
  send: (data) => api.post('/notifications', data),
};

export const approvalsApi = {
  list: (params = {}) => api.get('/approvals', { params }),
  get: (id) => api.get(`/approvals/${id}`),
  create: (data) => api.post('/approvals', data),
  update: (id, data) => api.put(`/approvals/${id}`, data),
  decide: (id, data) => api.post(`/approvals/${id}/decision`, data),
  delete: (id) => api.delete(`/approvals/${id}`),
  aiReview: (id, data) => api.post(`/approvals/${id}/ai-review`, data),
};

export const requirementsApi = {
  list: (projectId, tree = false) => api.get('/requirements', { params: { project_id: projectId, tree } }),
  get: (id) => api.get(`/requirements/${id}`),
  create: (data) => api.post('/requirements', data),
  update: (id, data) => api.put(`/requirements/${id}`, data),
  delete: (id) => api.delete(`/requirements/${id}`),
  updateStatus: (id, status) => api.patch(`/requirements/${id}/status`, { status }),
  getChildren: (id) => api.get(`/requirements/${id}/children`),
};

export const processesApi = {
  list: (projectId) => api.get('/processes', { params: { project_id: projectId } }),
  get: (id) => api.get(`/processes/${id}`),
  create: (data) => api.post('/processes', data),
  createFromTemplate: (data) => api.post('/processes/from-template', data),
  update: (id, data) => api.put(`/processes/${id}`, data),
  delete: (id) => api.delete(`/processes/${id}`),
  createStage: (id, data) => api.post(`/processes/${id}/stages`, data),
  updateStage: (processId, stageId, data) => api.put(`/processes/${processId}/stages/${stageId}`, data),
  deleteStage: (processId, stageId) => api.delete(`/processes/${processId}/stages/${stageId}`),
};

export const issuesApi = {
  list: (params = {}) => api.get('/issues', { params }),
  get: (id) => api.get(`/issues/${id}`),
  create: (data) => api.post('/issues', data),
  update: (id, data) => api.put(`/issues/${id}`, data),
  updateStatus: (id, status) => api.patch(`/issues/${id}/status`, { status }),
  delete: (id) => api.delete(`/issues/${id}`),
  triage: (id, data) => api.post(`/issues/${id}/triage`, data),
};

export const testCasesApi = {
  list: (projectId) => api.get('/test-cases', { params: { project_id: projectId } }),
  get: (id) => api.get(`/test-cases/${id}`),
  create: (data) => api.post('/test-cases', data),
  update: (id, data) => api.put(`/test-cases/${id}`, data),
  delete: (id) => api.delete(`/test-cases/${id}`),
  byRequirement: (reqId) => api.get(`/test-cases/by-requirement/${reqId}`),
  generate: (data) => api.post('/test-cases/generate', data),
};

export const testRunsApi = {
  list: (params = {}) => api.get('/test-runs', { params }),
  get: (id) => api.get(`/test-runs/${id}`),
  create: (data) => api.post('/test-runs', data),
  update: (id, data) => api.put(`/test-runs/${id}`, data),
  delete: (id) => api.delete(`/test-runs/${id}`),
  createResult: (id, data) => api.post(`/test-runs/${id}/results`, data),
  updateResult: (runId, resultId, data) => api.put(`/test-runs/${runId}/results/${resultId}`, data),
  summarize: (id, data) => api.post(`/test-runs/${id}/summary`, data),
};

export const sprintsApi = {
  list: (projectId) => api.get('/sprints', { params: { project_id: projectId } }),
  get: (id) => api.get(`/sprints/${id}`),
  create: (data) => api.post('/sprints', data),
  update: (id, data) => api.put(`/sprints/${id}`, data),
  delete: (id) => api.delete(`/sprints/${id}`),
  getBoard: (id) => api.get(`/sprints/${id}/board`),
  addItem: (id, data) => api.post(`/sprints/${id}/items`, data),
  updateItem: (sprintId, itemId, data) => api.put(`/sprints/${sprintId}/items/${itemId}`, data),
};

export const releasesApi = {
  list: (projectId) => api.get('/releases', { params: { project_id: projectId } }),
  get: (id) => api.get(`/releases/${id}`),
  create: (data) => api.post('/releases', data),
  update: (id, data) => api.put(`/releases/${id}`, data),
  delete: (id) => api.delete(`/releases/${id}`),
  listItems: (id) => api.get(`/releases/${id}/items`),
  createItem: (id, data) => api.post(`/releases/${id}/items`, data),
  updateItem: (releaseId, itemId, data) => api.put(`/releases/${releaseId}/items/${itemId}`, data),
  deleteItem: (releaseId, itemId) => api.delete(`/releases/${releaseId}/items/${itemId}`),
  draftNotes: (id, data) => api.post(`/releases/${id}/notes/draft`, data),
};

export const aiApi = {
  clarify: (data) => api.post('/ai/clarify', data),
  split: (data) => api.post('/ai/split', data),
  brainstorm: (data) => api.post('/ai/brainstorm', data),
  generateTestCases: (data) => api.post('/ai/generate-test-cases', data),
  chat: (data) => api.post('/ai/chat', data),
};

export const authApi = {
  login: (data) => api.post('/auth/login', data),
  register: (data) => api.post('/auth/register', data),
  me: () => api.get('/auth/me'),
};

export const portfoliosApi = {
  list: () => api.get('/portfolios'),
  create: (data) => api.post('/portfolios', data),
  get: (id) => api.get(`/portfolios/${id}`),
  update: (id, data) => api.put(`/portfolios/${id}`, data),
};

export const workItemsApi = {
  list: (params = {}) => api.get('/work-items', { params }),
  previewIntake: (data) => api.post('/work-items/intake/preview', data),
  intake: (data) => api.post('/work-items/intake', data),
  create: (data) => api.post('/work-items', data),
  get: (id) => api.get(`/work-items/${id}`),
  update: (id, data) => api.put(`/work-items/${id}`, data),
  updateStatus: (id, status) => api.patch(`/work-items/${id}/status`, { status }),
};

export const insightsApi = {
  delivery: (params = {}) => api.get('/insights/delivery', { params }),
};

export const wikiApi = {
  listSpaces: (projectId) => api.get('/wiki/spaces', { params: { project_id: projectId } }),
  createSpace: (data) => api.post('/wiki/spaces', data),
  getSpace: (id) => api.get(`/wiki/spaces/${id}`),
  updateSpace: (id, data) => api.put(`/wiki/spaces/${id}`, data),
  deleteSpace: (id) => api.delete(`/wiki/spaces/${id}`),
  listPages: (spaceId) => api.get('/wiki/pages', { params: { space_id: spaceId } }),
  getPageTree: (spaceId) => api.get('/wiki/pages/tree', { params: { space_id: spaceId } }),
  createPage: (data) => api.post('/wiki/pages', data),
  getPage: (id) => api.get(`/wiki/pages/${id}`),
  updatePage: (id, data) => api.put(`/wiki/pages/${id}`, data),
  deletePage: (id) => api.delete(`/wiki/pages/${id}`),
  getVersions: (pageId) => api.get(`/wiki/pages/${pageId}/versions`),
  getVersion: (pageId, versionId) => api.get(`/wiki/pages/${pageId}/versions/${versionId}`),
  getComments: (pageId) => api.get(`/wiki/pages/${pageId}/comments`),
  addComment: (pageId, data) => api.post(`/wiki/pages/${pageId}/comments`, data),
  deleteComment: (commentId) => api.delete(`/wiki/comments/${commentId}`),
  search: (q, projectId) => api.get('/wiki/search', { params: { q, project_id: projectId } }),
};

export const commentsApi = {
  list: (entityType, entityId) => api.get('/comments', { params: { entity_type: entityType, entity_id: entityId } }),
  create: (entityType, entityId, data) => api.post('/comments', data, { params: { entity_type: entityType, entity_id: entityId } }),
  delete: (id) => api.delete(`/comments/${id}`),
};

export const activitiesApi = {
  list: (projectId, limit = 20) => api.get('/activities', { params: { project_id: projectId, limit } }),
};

export const teamsApi = {
  list: (params = {}) => api.get('/teams', { params }),
  create: (data) => api.post('/teams', data),
  get: (id) => api.get(`/teams/${id}`),
  update: (id, data) => api.put(`/teams/${id}`, data),
  listTeamMembers: (teamId) => api.get(`/teams/${teamId}/members`),
  addTeamMember: (teamId, data) => api.post(`/teams/${teamId}/members`, data),
  updateTeamMember: (teamId, userId, data) => api.put(`/teams/${teamId}/members/${userId}`, data),
  removeTeamMember: (teamId, userId) => api.delete(`/teams/${teamId}/members/${userId}`),
  listMembers: (projectId) => api.get(`/teams/projects/${projectId}/members`),
  addMember: (projectId, data) => api.post(`/teams/projects/${projectId}/members`, data),
  updateMember: (projectId, userId, data) => api.put(`/teams/projects/${projectId}/members/${userId}`, data),
  removeMember: (projectId, userId) => api.delete(`/teams/projects/${projectId}/members/${userId}`),
  listUsers: () => api.get('/teams/users'),
};

export const reposApi = {
  list: (projectId) => api.get('/repos', { params: { project_id: projectId } }),
  create: (data) => api.post('/repos', data),
  get: (id) => api.get(`/repos/${id}`),
  update: (id, data) => api.put(`/repos/${id}`, data),
  delete: (id) => api.delete(`/repos/${id}`),
  getCommits: (id, ref, path, limit = 20) => api.get(`/repos/${id}/commits`, { params: { ref, path, limit } }),
  getTree: (id, ref, path) => api.get(`/repos/${id}/tree`, { params: { ref, path } }),
  getBlob: (id, ref, path) => api.get(`/repos/${id}/blob`, { params: { ref, path } }),
};
