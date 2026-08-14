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

export const valueMapApi = {
  getProjectMap: (projectId, params = {}) => api.get(`/value-map/projects/${projectId}`, { params }),
};

export const permissionsApi = {
  matrix: (projectId) => api.get('/permissions/matrix', { params: { project_id: projectId } }),
  upsert: (data) => api.post('/permissions', data),
  update: (id, data) => api.put(`/permissions/${id}`, data),
};

export const workflowsApi = {
  list: (params = {}) => api.get('/workflows', { params }),
  graph: (params = {}) => api.get('/workflows/graph', { params }),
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
  generateDraft: (data) => api.post('/test-cases/drafts/generate', data),
  listDrafts: (params = {}) => api.get('/test-cases/drafts', { params }),
  adoptDraft: (draftId) => api.post(`/test-cases/drafts/${draftId}/adopt`),
  rejectDraft: (draftId, data) => api.post(`/test-cases/drafts/${draftId}/reject`, data),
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
  adoptSummary: (id, summary) => api.post(`/test-runs/${id}/summary/adopt`, { summary }),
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
  assist: (data) => api.post('/ai/assist', data),
  summarize: (data) => api.post('/ai/summarize', data),
  // Cross-domain insight
  crossDomainInsight: (data) => api.post('/ai/insight/cross-domain', data),
  riskScan: (data) => api.post('/ai/insight/risk-scan', data),
  healthScore: (data) => api.post('/ai/insight/health-score', data),
  trendAnalysis: (data) => api.post('/ai/insight/trends', data),
  // Sprint intelligence
  predictSprintCompletion: (data) => api.post('/ai/sprint/predict-completion', data),
  recommendSprintItems: (data) => api.post('/ai/sprint/recommend-items', data),
  sprintRetrospective: (data) => api.post('/ai/sprint/ai-retrospective', data),
  velocityAnalysis: (data) => api.post('/ai/sprint/velocity-analysis', data),
  burndownPrediction: (data) => api.post('/ai/sprint/burndown-prediction', data),
  // Release intelligence
  releaseReadinessScore: (data) => api.post('/ai/release/readiness-score', data),
  releaseBlockers: (data) => api.post('/ai/release/blockers', data),
  releaseRiskAssessment: (data) => api.post('/ai/release/risk-assessment', data),
  workflowBottleneck: (data) => api.post('/ai/workflow/bottleneck-analysis', data),
  workflowAutomation: (data) => api.post('/ai/workflow/suggest-automation', data),
};


export const aiSdlcApi = {
  preview: (data) => api.post('/ai-sdlc/preview', data),
  apply: (data) => api.post('/ai-sdlc/apply', data),
};

export const agentApi = {
  run: (data) => api.post('/ai/agents/run', data),
  list: (params) => api.get('/ai/agents/runs', { params }),
  get: (id) => api.get(`/ai/agents/runs/${id}`),
};

export const metricsApi = {
  // Phase 1: Process efficiency
  cycleTime: (projectId, days = 30) => api.get(`/metrics/projects/${projectId}/cycle-time`, { params: { days } }),
  leadTime: (projectId, days = 30) => api.get(`/metrics/projects/${projectId}/lead-time`, { params: { days } }),
  throughput: (projectId, days = 30) => api.get(`/metrics/projects/${projectId}/throughput`, { params: { days } }),
  wip: (projectId) => api.get(`/metrics/projects/${projectId}/wip`),
  bottlenecks: (projectId) => api.get(`/metrics/projects/${projectId}/bottlenecks`),
  // Phase 2: Business insights
  dora: (projectId, days = 90) => api.get(`/metrics/projects/${projectId}/dora`, { params: { days } }),
  velocityTrend: (projectId, sprints = 6) => api.get(`/metrics/projects/${projectId}/velocity-trend`, { params: { sprints } }),
  sprintVelocity: (sprintId) => api.get(`/metrics/sprints/${sprintId}/velocity`),
  burndown: (sprintId) => api.get(`/metrics/sprints/${sprintId}/burndown`),
  teamHealth: (teamId) => api.get(`/metrics/teams/${teamId}/health`),
  qualityTrends: (projectId, days = 90) => api.get(`/metrics/projects/${projectId}/quality-trends`, { params: { days } }),
  // Phase 3: AI
  anomalies: (projectId) => api.get(`/metrics/projects/${projectId}/anomalies`),
  sprintPrediction: (sprintId) => api.get(`/metrics/sprints/${sprintId}/prediction`),
  deliveryPrediction: (projectId) => api.get(`/metrics/projects/${projectId}/delivery-prediction`),
  // Phase 4: Dashboard & alerts
  dashboard: (projectId, days = 30) => api.get(`/metrics/projects/${projectId}/dashboard`, { params: { days } }),
  checkAlerts: (projectId) => api.post(`/metrics/projects/${projectId}/check-alerts`),
  // Phase 4: Git and CI/CD integration
  gitMetrics: (projectId, days = 30) => api.get(`/metrics/projects/${projectId}/git-metrics`, { params: { days } }),
  cicdMetrics: (projectId, days = 30) => api.get(`/metrics/projects/${projectId}/cicd-metrics`, { params: { days } }),
};

export const eventsApi = {
  recent: (projectId, limit = 50) => api.get(`/events/projects/${projectId}/recent`, { params: { limit } }),
};

export const authApi = {
  mfaStatus: () => api.get("/auth/mfa/status"),
  mfaSetup: () => api.post("/auth/mfa/setup"),
  mfaEnable: (data) => api.post("/auth/mfa/enable", data),
  mfaDisable: (data) => api.post("/auth/mfa/disable", data),
  mfaVerify: (data) => api.post("/auth/mfa/verify", data),
  changePassword: (params) => api.put("/auth/password", null, { params }),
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
  updateStatus: (id, status, expectedRevision) => api.patch(
    `/work-items/${id}/status`,
    { status, expected_revision: expectedRevision },
  ),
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
  listUsers: (projectId) => api.get('/teams/users', { params: { project_id: projectId } }),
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

// SP1
export const customFieldsApi = {
  list: (projectId) => api.get('/custom-fields', { params: { project_id: projectId } }),
  create: (data) => api.post('/custom-fields', data),
  update: (id, data) => api.put(`/custom-fields/${id}`, data),
  delete: (id) => api.delete(`/custom-fields/${id}`),
  getValues: (workItemId) => api.get(`/work-items/${workItemId}/custom-field-values`),
  setValues: (workItemId, data) => api.post(`/work-items/${workItemId}/custom-field-values`, data),
};

export const filtersApi = {
  search: (data) => api.post('/filters/search', data),
  save: (data) => api.post('/filters', data),
  list: (projectId) => api.get('/filters', { params: { project_id: projectId } }),
  delete: (id) => api.delete(`/filters/${id}`),
};

export const timeLogsApi = {
  create: (data) => api.post('/time-logs', data),
  list: (workItemId) => api.get('/time-logs', { params: { work_item_id: workItemId } }),
  update: (id, data) => api.put(`/time-logs/${id}`, data),
  delete: (id) => api.delete(`/time-logs/${id}`),
  summary: (workItemId) => api.get('/time-logs/summary', { params: { work_item_id: workItemId } }),
};

export const workItemsBulkApi = {
  bulkCreate: (data) => api.post('/work-items/bulk', data),
  bulkStatus: (data) => api.put('/work-items/bulk/status', data),
};

// SP3
export const sprintReportsApi = {
  burndown: (sprintId) => api.get(`/sprints/${sprintId}/burndown`),
  burnup: (sprintId) => api.get(`/sprints/${sprintId}/burnup`),
  velocity: (projectId, limit = 10) => api.get(`/sprints/projects/${projectId}/velocity`, { params: { limit } }),
  cumulativeFlow: (sprintId) => api.get(`/sprints/${sprintId}/cumulative-flow`),
};

export const defectAnalysisApi = {
  metrics: (projectId) => api.get(`/defect-analysis/projects/${projectId}/defect-metrics`),
  trend: (projectId, days = 30) => api.get(`/defect-analysis/projects/${projectId}/defect-trend`, { params: { days } }),
  distribution: (projectId) => api.get(`/defect-analysis/projects/${projectId}/defect-distribution`),
};

export const dashboardsApi = {
  list: (projectId) => api.get('/dashboards', { params: { project_id: projectId } }),
  get: (id) => api.get(`/dashboards/${id}`),
  create: (data) => api.post('/dashboards', data),
  update: (id, data) => api.put(`/dashboards/${id}`, data),
  delete: (id) => api.delete(`/dashboards/${id}`),
  addWidget: (dashboardId, data) => api.post(`/dashboards/${dashboardId}/widgets`, data),
  listWidgets: (dashboardId) => api.get(`/dashboards/${dashboardId}/widgets`),
  updateWidget: (dashboardId, widgetId, data) => api.put(`/dashboards/${dashboardId}/widgets/${widgetId}`, data),
  deleteWidget: (dashboardId, widgetId) => api.delete(`/dashboards/${dashboardId}/widgets/${widgetId}`),
  getWidgetData: (dashboardId, widgetId) => api.get(`/dashboards/${dashboardId}/widgets/${widgetId}/data`),
};

export const reportsApi = {
  exportPdf: (data) => api.post('/reports/export/pdf', data, { responseType: 'blob' }),
  exportExcel: (data) => api.post('/reports/export/excel', data, { responseType: 'blob' }),
};

// SP4
export const integrationsApi = {
  list: (projectId) => api.get('/integrations', { params: { project_id: projectId } }),
  create: (data) => api.post('/integrations', data),
  get: (id) => api.get(`/integrations/${id}`),
  update: (id, data) => api.put(`/integrations/${id}`, data),
  delete: (id) => api.delete(`/integrations/${id}`),
  testConnection: (data) => api.post('/integrations/test-connection', data),
  sync: (id) => api.post(`/integrations/${id}/sync`),
  listEvents: (id, limit = 50) => api.get(`/integrations/${id}/events`, { params: { limit } }),
};

export const outboundWebhooksApi = {
  list: (projectId) => api.get('/outbound-webhooks', { params: { project_id: projectId } }),
  create: (data) => api.post('/outbound-webhooks', data),
  update: (id, data) => api.put(`/outbound-webhooks/${id}`, data),
  delete: (id) => api.delete(`/outbound-webhooks/${id}`),
  listLogs: (id, limit = 50) => api.get(`/outbound-webhooks/${id}/logs`, { params: { limit } }),
  test: (data) => api.post('/outbound-webhooks/test', data),
};

// SP5
export const attachmentsApi = {
  upload: (formData) => api.post('/attachments/upload', formData, { headers: { 'Content-Type': 'multipart/form-data' } }),
  download: (id) => api.get(`/attachments/${id}/download`, { responseType: 'blob' }),
  list: (entityType, entityId) => api.get('/attachments', { params: { entity_type: entityType, entity_id: entityId } }),
  delete: (id) => api.delete(`/attachments/${id}`),
};

export const notificationPreferencesApi = {
  list: () => api.get('/notification-preferences'),
  create: (data) => api.post('/notification-preferences', data),
  update: (id, data) => api.put(`/notification-preferences/${id}`, data),
  delete: (id) => api.delete(`/notification-preferences/${id}`),
  eventTypes: () => api.get('/notification-preferences/events'),
};

export const auditLogsApi = {
  list: (params) => api.get('/audit-logs', { params }),
  get: (id) => api.get(`/audit-logs/${id}`),
};

// New features: Watch/Vote
export const watchesApi = {
  listMy: (entityType) => api.get('/watches/my', { params: { entity_type: entityType } }),
  check: (entityType, entityId) => api.get('/watches/check', { params: { entity_type: entityType, entity_id: entityId } }),
  count: (entityType, entityId) => api.get('/watches/count', { params: { entity_type: entityType, entity_id: entityId } }),
  listWatchers: (entityType, entityId) => api.get(`/watches/${entityType}/${entityId}`),
  add: (data) => api.post('/watches', data),
  remove: (entityType, entityId) => api.delete(`/watches/${entityType}/${entityId}`),
};

export const votesApi = {
  summary: (entityType, entityId) => api.get('/votes/summary', { params: { entity_type: entityType, entity_id: entityId } }),
  listVoters: (entityType, entityId) => api.get(`/votes/${entityType}/${entityId}`),
  add: (data) => api.post('/votes', data),
  remove: (entityType, entityId) => api.delete(`/votes/${entityType}/${entityId}`),
};

// New features: Components
export const componentsApi = {
  list: (projectId) => api.get(`/components/projects/${projectId}`),
  get: (id) => api.get(`/components/${id}`),
  create: (projectId, data) => api.post(`/components/projects/${projectId}`, data),
  update: (id, data) => api.put(`/components/${id}`, data),
  delete: (id) => api.delete(`/components/${id}`),
  listWorkItemComponents: (workItemId) => api.get(`/components/work-items/${workItemId}`),
  addWorkItemComponent: (workItemId, data) => api.post(`/components/work-items/${workItemId}`, data),
  removeWorkItemComponent: (workItemId, componentId) => api.delete(`/components/work-items/${workItemId}/${componentId}`),
};

// New features: Global Search
export const searchApi = {
  search: (params) => api.get('/search', { params }),
  quick: (q, limit = 10) => api.get('/search/quick', { params: { q, limit } }),
  nlQuery: (data) => api.post('/search/nl-query', data),
  suggestFilters: (data) => api.post('/search/suggest-filters', data),
  explainResults: (data) => api.post('/search/explain-results', data),
};

// New features: Import/Export
export const importExportApi = {
  csvPreview: (file) => {
    const formData = new FormData();
    formData.append('file', file);
    return api.post('/import-export/csv/preview', formData, { headers: { 'Content-Type': 'multipart/form-data' } });
  },
  csvImport: (file, data) => {
    const formData = new FormData();
    formData.append('file', file);
    formData.append('request', JSON.stringify(data));
    return api.post('/import-export/csv/import', formData, { headers: { 'Content-Type': 'multipart/form-data' } });
  },
  csvExport: (projectId) => api.get('/import-export/csv/export', { params: { project_id: projectId }, responseType: 'blob' }),
  csvTemplate: (projectId) => api.get('/import-export/csv/template', { params: { project_id: projectId }, responseType: 'blob' }),
};

// New features: Versions
export const versionsApi = {
  list: (projectId, statusFilter) => api.get(`/versions/projects/${projectId}`, { params: { status_filter: statusFilter } }),
  get: (id) => api.get(`/versions/${id}`),
  create: (projectId, data) => api.post(`/versions/projects/${projectId}`, data),
  update: (id, data) => api.put(`/versions/${id}`, data),
  release: (id, data) => api.post(`/versions/${id}/release`, data),
  delete: (id) => api.delete(`/versions/${id}`),
  listWorkItemVersions: (workItemId) => api.get(`/versions/work-items/${workItemId}`),
  addWorkItemVersion: (workItemId, data) => api.post(`/versions/work-items/${workItemId}`, data),
  removeWorkItemVersion: (workItemId, linkId) => api.delete(`/versions/work-items/${workItemId}/${linkId}`),
  report: (projectId) => api.get(`/versions/projects/${projectId}/report`),
};

// New features: Security Levels
export const securityLevelsApi = {
  list: (projectId) => api.get(`/security-levels/projects/${projectId}`),
  create: (projectId, data) => api.post(`/security-levels/projects/${projectId}`, data),
  update: (id, data) => api.put(`/security-levels/${id}`, data),
  delete: (id) => api.delete(`/security-levels/${id}`),
  getWorkItemSecurity: (workItemId) => api.get(`/security-levels/work-items/${workItemId}`),
  setWorkItemSecurity: (workItemId, data) => api.put(`/security-levels/work-items/${workItemId}`, data),
};

// New features: Project Templates
export const projectTemplatesApi = {
  list: (activeOnly = true) => api.get('/project-templates', { params: { active_only: activeOnly } }),
  get: (id) => api.get(`/project-templates/${id}`),
  create: (data) => api.post('/project-templates', data),
  update: (id, data) => api.put(`/project-templates/${id}`, data),
  delete: (id) => api.delete(`/project-templates/${id}`),
};

// New AI Enhancement APIs
export const aiEnhancementApi = {
  detectDuplicates: (data) => api.post('/ai/detect-duplicates', data),
  assessReleaseReadiness: (data) => api.post('/ai/assess-release-readiness', data),
  suggestAssignment: (data) => api.post('/ai/suggest-assignment', data),
  analyzeTestFailure: (data) => api.post('/ai/analyze-test-failure', data),
  reviewCode: (data) => api.post('/ai/review-code', data),
};

// Phase 2 AI Enhancement APIs
export const aiPhase2Api = {
  meetingIntelligence: (data) => api.post('/ai/meeting-intelligence', data),
  planSprint: (data) => api.post('/ai/plan-sprint', data),
  suggestAutomations: (data) => api.post('/ai/suggest-automations', data),
  linkCodeToRequirements: (data) => api.post('/ai/link-code-to-requirements', data),
  semanticSearch: (data) => api.post('/ai/semantic-search', data),
};

// PM Assessment APIs
export const pmAssessmentApi = {
  // Templates
  listTemplates: (activeOnly = false) => api.get('/pm-assessment/templates', { params: { active_only: activeOnly } }),
  getTemplate: (id) => api.get(`/pm-assessment/templates/${id}`),
  createTemplate: (data) => api.post('/pm-assessment/templates', data),
  createDefaultTemplate: () => api.post('/pm-assessment/templates/default'),
  updateTemplate: (id, data) => api.put(`/pm-assessment/templates/${id}`, data),
  deleteTemplate: (id) => api.delete(`/pm-assessment/templates/${id}`),
  // Dimensions
  addDimension: (templateId, data) => api.post(`/pm-assessment/templates/${templateId}/dimensions`, data),
  updateDimension: (templateId, dimensionId, data) => api.put(`/pm-assessment/templates/${templateId}/dimensions/${dimensionId}`, data),
  deleteDimension: (templateId, dimensionId) => api.delete(`/pm-assessment/templates/${templateId}/dimensions/${dimensionId}`),
  // Records
  listRecords: (params = {}) => api.get('/pm-assessment/records', { params }),
  getRecord: (id) => api.get(`/pm-assessment/records/${id}`),
  createRecord: (data) => api.post('/pm-assessment/records', data),
  updateRecord: (id, data) => api.put(`/pm-assessment/records/${id}`, data),
  deleteRecord: (id) => api.delete(`/pm-assessment/records/${id}`),
  // Auto-scoring
  autoScore: (recordId, days = 30) => api.post(`/pm-assessment/records/${recordId}/auto-score`, { days }),
  // Manual score override
  setManualScore: (recordId, dimensionId, data) => api.put(`/pm-assessment/records/${recordId}/dimensions/${dimensionId}/manual-score`, data),
  // Ranking
  getRanking: (params = {}) => api.get('/pm-assessment/ranking', { params }),
  // Dashboard
  getDashboard: (projectId) => api.get('/pm-assessment/dashboard', { params: { project_id: projectId } }),
};

// Gantt Chart APIs
export const ganttApi = {
  listTasks: (projectId) => api.get(`/gantt/projects/${projectId}/tasks`),
  createTask: (data) => api.post('/gantt/tasks', data),
  getTask: (id) => api.get(`/gantt/tasks/${id}`),
  updateTask: (id, data) => api.put(`/gantt/tasks/${id}`, data),
  deleteTask: (id) => api.delete(`/gantt/tasks/${id}`),
  listDependencies: (projectId) => api.get(`/gantt/projects/${projectId}/dependencies`),
  createDependency: (data) => api.post('/gantt/dependencies', data),
  deleteDependency: (id) => api.delete(`/gantt/dependencies/${id}`),
  reorderTasks: (items) => api.put('/gantt/tasks/reorder', { items }),
  getTimeline: (projectId) => api.get(`/gantt/projects/${projectId}/timeline`),
};

// Lean Kanban APIs
export const kanbanApi = {
  listBoards: (projectId) => api.get('/kanban/boards', { params: { project_id: projectId } }),
  createBoard: (data) => api.post('/kanban/boards', data),
  getBoard: (id) => api.get(`/kanban/boards/${id}`),
  updateBoard: (id, data) => api.put(`/kanban/boards/${id}`, data),
  deleteBoard: (id) => api.delete(`/kanban/boards/${id}`),
  addColumn: (boardId, data) => api.post(`/kanban/boards/${boardId}/columns`, data),
  updateColumn: (boardId, columnId, data) => api.put(`/kanban/boards/${boardId}/columns/${columnId}`, data),
  deleteColumn: (boardId, columnId) => api.delete(`/kanban/boards/${boardId}/columns/${columnId}`),
  moveCard: (boardId, data) => api.post(`/kanban/boards/${boardId}/move`, data),
  getMetrics: (boardId, days = 30) => api.get(`/kanban/boards/${boardId}/metrics`, { params: { days } }),
};

// Five Whys APIs
export const fiveWhysApi = {
  listAnalyses: (projectId) => api.get(`/five-whys/projects/${projectId}/analyses`),
  createAnalysis: (data) => api.post('/five-whys/analyses', data),
  getAnalysis: (id) => api.get(`/five-whys/analyses/${id}`),
  updateAnalysis: (id, data) => api.put(`/five-whys/analyses/${id}`, data),
  deleteAnalysis: (id) => api.delete(`/five-whys/analyses/${id}`),
  addWhyStep: (analysisId, data) => api.post(`/five-whys/analyses/${analysisId}/whys`, data),
  updateWhyStep: (analysisId, stepId, data) => api.put(`/five-whys/analyses/${analysisId}/whys/${stepId}`, data),
  deleteWhyStep: (analysisId, stepId) => api.delete(`/five-whys/analyses/${analysisId}/whys/${stepId}`),
  addAction: (analysisId, data) => api.post(`/five-whys/analyses/${analysisId}/actions`, data),
  updateAction: (analysisId, actionId, data) => api.put(`/five-whys/analyses/${analysisId}/actions/${actionId}`, data),
  deleteAction: (analysisId, actionId) => api.delete(`/five-whys/analyses/${analysisId}/actions/${actionId}`),
  addParticipant: (analysisId, data) => api.post(`/five-whys/analyses/${analysisId}/participants`, data),
  removeParticipant: (analysisId, participantId) => api.delete(`/five-whys/analyses/${analysisId}/participants/${participantId}`),
  aiSuggest: (analysisId) => api.post(`/five-whys/analyses/${analysisId}/ai-suggest`),
  getProjectSummary: (projectId) => api.get(`/five-whys/projects/${projectId}/summary`),
};
