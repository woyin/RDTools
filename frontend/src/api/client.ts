import axios from 'axios';

const api = axios.create({
  baseURL: '/api/v1',
  headers: { 'Content-Type': 'application/json' },
});

// The bearer token a request was sent with, so a late 401 from a superseded
// session cannot clear or redirect a session that has since been replaced.
type TokenTaggedConfig = { __rdAuthToken?: string };

api.interceptors.request.use((config) => {
  const token = localStorage.getItem('token');
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
    (config as TokenTaggedConfig).__rdAuthToken = token;
  }
  return config;
});

api.interceptors.response.use(
  (response) => response,
  (error) => {
    // A wrong current password on the change-password form and a rejected OIDC handoff
    // code on the login page also return 401; let those screens show the error
    // instead of signing the user out (or reloading the login page).
    const failedUrl = error.config?.url;
    const isPasswordChange = failedUrl === '/auth/password';
    const isOidcHandoff = failedUrl === '/auth/oidc/handoff';
    if (error.response?.status === 401 && !isPasswordChange && !isOidcHandoff) {
      const usedToken = (error.config as TokenTaggedConfig | undefined)?.__rdAuthToken;
      const currentToken = localStorage.getItem('token');
      // P07: a 401 for a token that is no longer stored belongs to a revoked
      // or superseded session (the pre-rebind JWT racing the fresh handoff
      // session); it must not wipe the new token or navigate away.
      if (usedToken === undefined || usedToken === currentToken) {
        localStorage.removeItem('token');
        // On /login a full navigation would reload the page and drop the
        // one-time #oidc_handoff fragment; the login screen shows the result.
        // Everywhere else a genuinely expired token still exits to /login.
        if (window.location.pathname !== '/login') {
          window.location.href = '/login';
        }
      }
    }
    return Promise.reject(error);
  }
);

export default api;

type Id = string;
type Params = Record<string, unknown>;
type Data = unknown;

export const projectsApi = {
  list: () => api.get('/projects'),
  get: (id: Id) => api.get(`/projects/${id}`),
  workload: (id: Id, params: Params = {}) => api.get(`/projects/${id}/workload`, { params }),
  timeline: (id: Id) => api.get(`/projects/${id}/timeline`),
  aiSettings: (id: Id) => api.get(`/projects/${id}/ai-settings`),
  aiFeatures: (id: Id) => api.get(`/projects/${id}/ai-features`),
  updateAISettings: (id: Id, data: Data) => api.put(`/projects/${id}/ai-settings`, data),
  create: (data: Data) => api.post('/projects', data),
  // E21: read-only preview of what a project template would create (no writes).
  previewTemplate: (data: Data) => api.post('/projects/preview-template', data),
  // UX02: starter templates that can initialize a blank project in one step.
  starterTemplates: (id: Id) => api.get(`/projects/${id}/starter-templates`),
  applyStarterTemplate: (id: Id, data: Data) => api.post(`/projects/${id}/starter-templates`, data),
  update: (id: Id, data: Data) => api.put(`/projects/${id}`, data),
  delete: (id: Id) => api.delete(`/projects/${id}`),
  createMilestone: (id: Id, data: Data) => api.post(`/projects/${id}/milestones`, data),
  updateMilestone: (id: Id, milestoneId: Id, data: Data) => api.put(`/projects/${id}/milestones/${milestoneId}`, data),
  deleteMilestone: (id: Id, milestoneId: Id) => api.delete(`/projects/${id}/milestones/${milestoneId}`),
};

export const analyticsApi = {
  overview: (projectId: Id) => api.get(`/analytics/projects/${projectId}/overview`),
  aiInsights: (projectId: Id) => api.post(`/analytics/projects/${projectId}/ai-insights`),
};

export const traceabilityApi = {
  requirements: (projectId: Id) => api.get(`/traceability/projects/${projectId}/requirements`),
  // E24: four-kind bidirectional traceability graph (requirements/acceptance_criteria/changes/test_cases/defects/links).
  matrix: (projectId: Id) => api.get(`/traceability/projects/${projectId}/matrix`),
  aiGapAnalysis: (projectId: Id) => api.post(`/traceability/projects/${projectId}/ai-gap-analysis`),
};

export const valueMapApi = {
  getProjectMap: (projectId: Id, params: Params = {}) => api.get(`/value-map/projects/${projectId}`, { params }),
};

export const permissionsApi = {
  matrix: (projectId: Id) => api.get('/permissions/matrix', { params: { project_id: projectId } }),
  upsert: (data: Data) => api.post('/permissions', data),
  update: (id: Id, data: Data) => api.put(`/permissions/${id}`, data),
};

export const workflowsApi = {
  list: (params: Params = {}) => api.get('/workflows', { params }),
  listStatuses: (projectId: Id) => api.get('/workflows/statuses', { params: { project_id: projectId } }),
  createStatus: (data: Data) => api.post('/workflows/statuses', data),
  updateStatus: (id: Id, data: Data) => api.put(`/workflows/statuses/${id}`, data),
  graph: (params: Params = {}) => api.get('/workflows/graph', { params }),
  create: (data: Data) => api.post('/workflows', data),
  createFromTemplate: (data: Data) => api.post('/workflows/from-template', data),
  update: (id: Id, data: Data) => api.put(`/workflows/${id}`, data),
  delete: (id: Id) => api.delete(`/workflows/${id}`),
};

export const automationsApi = {
  list: (projectId: Id) => api.get('/automations', { params: { project_id: projectId } }),
  create: (data: Data) => api.post('/automations', data),
  update: (id: Id, data: Data) => api.put(`/automations/${id}`, data),
  delete: (id: Id) => api.delete(`/automations/${id}`),
  listRuns: (id: Id) => api.get(`/automations/${id}/runs`),
  cancelRun: (id: Id, runId: Id) => api.post(`/automations/${id}/runs/${runId}/cancel`),
  retryRun: (id: Id, runId: Id) => api.post(`/automations/${id}/runs/${runId}/retry`),
  simulate: (id: Id, data: Data) => api.post(`/automations/${id}/simulate`, data),
};

export const notificationsApi = {
  listChannels: (projectId: Id) => api.get('/notifications/channels', { params: { project_id: projectId } }),
  createChannel: (data: Data) => api.post('/notifications/channels', data),
  updateChannel: (id: Id, data: Data) => api.put(`/notifications/channels/${id}`, data),
  list: (projectId: Id) => api.get('/notifications', { params: { project_id: projectId } }),
  send: (data: Data) => api.post('/notifications', data),
  unreadCount: (projectId: Id) => api.get('/notifications/unread-count', { params: { project_id: projectId } }),
  markRead: (id: Id) => api.post(`/notifications/${id}/read`),
  markAllRead: (projectId: Id) => api.post('/notifications/read-all', null, { params: { project_id: projectId } }),
};

export const approvalsApi = {
  list: (params: Params = {}) => api.get('/approvals', { params }),
  get: (id: Id) => api.get(`/approvals/${id}`),
  create: (data: Data) => api.post('/approvals', data),
  update: (id: Id, data: Data) => api.put(`/approvals/${id}`, data),
  decide: (id: Id, data: Data) => api.post(`/approvals/${id}/decision`, data),
  delete: (id: Id) => api.delete(`/approvals/${id}`),
  aiReview: (id: Id, data: Data) => api.post(`/approvals/${id}/ai-review`, data),
};


export const processesApi = {
  list: (projectId: Id) => api.get('/processes', { params: { project_id: projectId } }),
  get: (id: Id) => api.get(`/processes/${id}`),
  create: (data: Data) => api.post('/processes', data),
  createFromTemplate: (data: Data) => api.post('/processes/from-template', data),
  update: (id: Id, data: Data) => api.put(`/processes/${id}`, data),
  delete: (id: Id) => api.delete(`/processes/${id}`),
  createStage: (id: Id, data: Data) => api.post(`/processes/${id}/stages`, data),
  updateStage: (processId: Id, stageId: Id, data: Data) => api.put(`/processes/${processId}/stages/${stageId}`, data),
  deleteStage: (processId: Id, stageId: Id) => api.delete(`/processes/${processId}/stages/${stageId}`),
};

export const issuesApi = {
  list: (params: Params = {}) => api.get('/issues', { params }),
  get: (id: Id) => api.get(`/issues/${id}`),
  create: (data: Data) => api.post('/issues', data),
  update: (id: Id, data: Data) => api.put(`/issues/${id}`, data),
  updateStatus: (id: Id, status: string) => api.patch(`/issues/${id}/status`, { status }),
  delete: (id: Id) => api.delete(`/issues/${id}`),
  triage: (id: Id, data: Data) => api.post(`/issues/${id}/triage`, data),
};

export const testCasesApi = {
  list: (projectId: Id) => api.get('/test-cases', { params: { project_id: projectId } }),
  get: (id: Id) => api.get(`/test-cases/${id}`),
  create: (data: Data) => api.post('/test-cases', data),
  update: (id: Id, data: Data) => api.put(`/test-cases/${id}`, data),
  delete: (id: Id) => api.delete(`/test-cases/${id}`),
  byRequirement: (reqId: Id) => api.get(`/test-cases/by-requirement/${reqId}`),
  generateDraft: (data: Data) => api.post('/test-cases/drafts/generate', data),
  listDrafts: (params: Params = {}) => api.get('/test-cases/drafts', { params }),
  getDraft: (draftId: Id) => api.get(`/test-cases/drafts/${draftId}`),
  updateDraft: (draftId: Id, data: Data) => api.put(`/test-cases/drafts/${draftId}`, data),
  adoptDraft: (draftId: Id, data?: Data) => api.post(`/test-cases/drafts/${draftId}/adopt`, data ?? {}),
  rejectDraft: (draftId: Id, data: Data) => api.post(`/test-cases/drafts/${draftId}/reject`, data),
};

export const testRunsApi = {
  list: (params: Params = {}) => api.get('/test-runs', { params }),
  get: (id: Id) => api.get(`/test-runs/${id}`),
  create: (data: Data) => api.post('/test-runs', data),
  update: (id: Id, data: Data) => api.put(`/test-runs/${id}`, data),
  delete: (id: Id) => api.delete(`/test-runs/${id}`),
  createResult: (id: Id, data: Data) => api.post(`/test-runs/${id}/results`, data),
  updateResult: (runId: Id, resultId: Id, data: Data) => api.put(`/test-runs/${runId}/results/${resultId}`, data),
  summarize: (id: Id, data: Data) => api.post(`/test-runs/${id}/summary`, data),
  adoptSummary: (id: Id, data: Data | string) =>
    api.post(
      `/test-runs/${id}/summary/adopt`,
      typeof data === 'string' ? { summary: data } : data,
    ),
};

export const sprintsApi = {
  list: (projectId?: Id) => api.get('/sprints', { params: { project_id: projectId } }),
  get: (id: Id) => api.get(`/sprints/${id}`),
  create: (data: Data) => api.post('/sprints', data),
  update: (id: Id, data: Data) => api.put(`/sprints/${id}`, data),
  delete: (id: Id) => api.delete(`/sprints/${id}`),
  getBoard: (id: Id) => api.get(`/sprints/${id}/board`),
  // JR-U04: sprint planning lifecycle
  listItems: (id: Id) => api.get(`/sprints/${id}/items`),
  start: (id: Id) => api.post(`/sprints/${id}/start`),
  complete: (id: Id, data: Data) => api.post(`/sprints/${id}/complete`, data),
  addItem: (id: Id, data: Data) => api.post(`/sprints/${id}/items`, data),
  updateItem: (sprintId: Id, itemId: Id, data: Data) => api.put(`/sprints/${sprintId}/items/${itemId}`, data),
  removeItem: (sprintId: Id, itemId: Id) => api.delete(`/sprints/${sprintId}/items/${itemId}`),
  getScheduleSuggestion: (sprintId: Id, suggestionId: Id) =>
    api.get(`/sprints/${sprintId}/schedule-suggestions/${suggestionId}`),
  applyScheduleSuggestion: (sprintId: Id, suggestionId: Id, data: Data) =>
    api.post(`/sprints/${sprintId}/schedule-suggestions/${suggestionId}/apply`, data),
  scheduleAdoptionFeedback: (sprintId: Id, suggestionId: Id, data: Data) =>
    api.post(`/sprints/${sprintId}/schedule-suggestions/${suggestionId}/feedback`, data),
  getScheduleAdoptionFeedback: (sprintId: Id, suggestionId: Id) =>
    api.get(`/sprints/${sprintId}/schedule-suggestions/${suggestionId}/feedback`),
  listCapacities: (projectId: Id, sprintId?: Id) =>
    api.get(`/sprints/projects/${projectId}/capacities`, { params: { sprint_id: sprintId } }),
  upsertCapacity: (projectId: Id, data: Data) =>
    api.put(`/sprints/projects/${projectId}/capacities`, data),
};

export const releasesApi = {
  list: (projectId: Id) => api.get('/releases', { params: { project_id: projectId } }),
  get: (id: Id) => api.get(`/releases/${id}`),
  create: (data: Data) => api.post('/releases', data),
  update: (id: Id, data: Data) => api.put(`/releases/${id}`, data),
  delete: (id: Id) => api.delete(`/releases/${id}`),
  listItems: (id: Id) => api.get(`/releases/${id}/items`),
  createItem: (id: Id, data: Data) => api.post(`/releases/${id}/items`, data),
  updateItem: (releaseId: Id, itemId: Id, data: Data) => api.put(`/releases/${releaseId}/items/${itemId}`, data),
  deleteItem: (releaseId: Id, itemId: Id) => api.delete(`/releases/${releaseId}/items/${itemId}`),
  draftNotes: (id: Id, data: Data) => api.post(`/releases/${id}/notes/draft`, data),
};

export const aiApi = {
  status: () => api.get('/ai/status'),
  chat: (data: Data) => api.post('/ai/chat', data),
  createProjectReportDraft: (data: Data) => api.post('/ai/project-reports/drafts', data),
  getReportDraftTask: (taskId: Id, projectId: Id) => api.get(`/ai/project-reports/drafts/tasks/${taskId}`, { params: { project_id: projectId } }),
  cancelReportDraftTask: (taskId: Id, projectId: Id) => api.post(`/ai/project-reports/drafts/tasks/${taskId}/cancel`, null, { params: { project_id: projectId } }),
  listProjectReportDrafts: (projectId: Id) => api.get('/ai/project-reports/drafts', { params: { project_id: projectId } }),
  updateProjectReportDraft: (draftId: Id, data: Data) => api.put(`/ai/project-reports/drafts/${draftId}`, data),
  decideProjectReportDraft: (draftId: Id, data: Data) => api.post(`/ai/project-reports/drafts/${draftId}/decision`, data),
  listProjectReports: (projectId: Id) => api.get('/ai/project-reports', { params: { project_id: projectId } }),
  assist: (data: Data) => api.post('/ai/assist', data),
  summarize: (data: Data) => api.post('/ai/summarize', data),
  // Sprint intelligence
  predictSprintCompletion: (data: Data) => api.post('/ai/sprint/predict-completion', data),
  recommendSprintItems: (data: Data) => api.post('/ai/sprint/recommend-items', data),
  sprintRetrospective: (data: Data) => api.post('/ai/sprint/ai-retrospective', data),
  velocityAnalysis: (data: Data) => api.post('/ai/sprint/velocity-analysis', data),
  burndownPrediction: (data: Data) => api.post('/ai/sprint/burndown-prediction', data),
  // Release intelligence
  releaseReadinessScore: (data: Data) => api.post('/ai/release/readiness-score', data),
  releaseBlockers: (data: Data) => api.post('/ai/release/blockers', data),
  releaseRiskAssessment: (data: Data) => api.post('/ai/release/risk-assessment', data),
  workflowBottleneck: (data: Data) => api.post('/ai/workflow/bottleneck-analysis', data),
  workflowAutomation: (data: Data) => api.post('/ai/workflow/suggest-automation', data),
  suggestSchedule: (data: Data) => api.post('/ai/suggest-schedule', data),
};

export const aiSdlcApi = {
  preview: (data: Data, params?: Params) => api.post('/ai-sdlc/preview', data, { params }),
  createDraft: (data: Data) => api.post('/ai-sdlc/drafts', data),
  getDraft: (draftId: Id) => api.get(`/ai-sdlc/drafts/${draftId}`),
  updateDraft: (draftId: Id, data: Data) => api.put(`/ai-sdlc/drafts/${draftId}`, data),
  adoptDraft: (draftId: Id, data: Data) => api.post(`/ai-sdlc/drafts/${draftId}/adopt`, data),
  listDrafts: (params?: Params) => api.get('/ai-sdlc/drafts', { params }),
  apply: (data: Data) => api.post('/ai-sdlc/apply', data),
};

export const agentApi = {
  run: (data: Data) => api.post('/ai/agents/run', data),
  list: (params: Params) => api.get('/ai/agents/runs', { params }),
  get: (id: Id) => api.get(`/ai/agents/runs/${id}`),
  cancel: (id: Id) => api.post(`/ai/agents/runs/${id}/cancel`),
  retry: (id: Id) => api.post(`/ai/agents/runs/${id}/retry`),
  replayEvents: (runId: Id, afterSeq = 0) =>
    api.get(`/events/runs/${runId}/replay`, { params: { after_seq: afterSeq } }),
};

export const metricsApi = {
  // Phase 1: Process efficiency
  cycleTime: (projectId: Id, days = 30) => api.get(`/metrics/projects/${projectId}/cycle-time`, { params: { days } }),
  leadTime: (projectId: Id, days = 30) => api.get(`/metrics/projects/${projectId}/lead-time`, { params: { days } }),
  throughput: (projectId: Id, days = 30) => api.get(`/metrics/projects/${projectId}/throughput`, { params: { days } }),
  wip: (projectId: Id) => api.get(`/metrics/projects/${projectId}/wip`),
  bottlenecks: (projectId: Id) => api.get(`/metrics/projects/${projectId}/bottlenecks`),
  // Phase 2: Business insights
  dora: (projectId: Id, days = 90) => api.get(`/metrics/projects/${projectId}/dora`, { params: { days } }),
  velocityTrend: (projectId: Id, sprints = 6) => api.get(`/metrics/projects/${projectId}/velocity-trend`, { params: { sprints } }),
  sprintVelocity: (sprintId: Id) => api.get(`/metrics/sprints/${sprintId}/velocity`),
  burndown: (sprintId: Id) => api.get(`/metrics/sprints/${sprintId}/burndown`),
  teamHealth: (teamId: Id) => api.get(`/metrics/teams/${teamId}/health`),
  qualityTrends: (projectId: Id, days = 90) => api.get(`/metrics/projects/${projectId}/quality-trends`, { params: { days } }),
  // Phase 3: AI
  anomalies: (projectId: Id, params: Params = {}) => api.get(`/metrics/projects/${projectId}/anomalies`, { params }),
  sprintPrediction: (sprintId: Id) => api.get(`/metrics/sprints/${sprintId}/prediction`),
  deliveryPrediction: (projectId: Id) => api.get(`/metrics/projects/${projectId}/delivery-prediction`),
  // Phase 4: Dashboard & alerts
  dashboard: (projectId: Id, days = 30) => api.get(`/metrics/projects/${projectId}/dashboard`, { params: { days } }),
  checkAlerts: (projectId: Id) => api.post(`/metrics/projects/${projectId}/check-alerts`),
  // Phase 4: Git and CI/CD integration
  gitMetrics: (projectId: Id, days = 30) => api.get(`/metrics/projects/${projectId}/git-metrics`, { params: { days } }),
  cicdMetrics: (projectId: Id, days = 30) => api.get(`/metrics/projects/${projectId}/cicd-metrics`, { params: { days } }),
  // M06/F05: AI-era efficiency (autonomy, first-pass, bottleneck)
  aiEfficiency: (projectId: Id, days = 90) => api.get(`/metrics/projects/${projectId}/ai-efficiency`, { params: { days } }),
};

export const eventsApi = {
  recent: (projectId: Id, limit = 50) => api.get(`/events/projects/${projectId}/recent`, { params: { limit } }),
};

export const authApi = {
  mfaStatus: () => api.get("/auth/mfa/status"),
  mfaSetup: () => api.post("/auth/mfa/setup"),
  mfaEnable: (data: Data) => api.post("/auth/mfa/enable", data),
  mfaDisable: (data: Data) => api.post("/auth/mfa/disable", data),
  mfaVerify: (data: Data) => api.post("/auth/mfa/verify", data),
  changePassword: (params: Params) => api.put("/auth/password", null, { params }),
  login: (data: Data) => api.post('/auth/login', data),
  register: (data: Data) => api.post('/auth/register', data),
  me: () => api.get('/auth/me'),
  // E27: OIDC login returns { auth_url }; the one-time state arrives as an HttpOnly cookie.
  oidcLogin: () => api.get('/auth/oidc/login'),
  // B2: trade the one-time browser OIDC handoff code for the same JWT session.
  oidcHandoff: (data: Data) => api.post('/auth/oidc/handoff', data),
};

// P07: two-proof OAuth identity rebind. Preview is a read-only dry run; the
// confirmation code is returned once and then carried on the OIDC callback via
// the short-lived HttpOnly cookie rdtools_oidc_rebind (same browser) or a POST
// form field rebind_code (programmatic/cross-device). No admin endpoint writes
// external_id directly.
export const oauthRebindApi = {
  preview: (data: Data) => api.post('/auth/oauth/rebind/preview', data),
  createConfirmation: (data: Data) => api.post('/auth/oauth/rebind/confirmations', data),
};

// Global-administrator user lifecycle. Response fields never include password
// material; the backend returns UserResponse only.
export const adminUsersApi = {
  list: (params: Params = {}) => api.get('/admin/users/', { params }),
  create: (data: Data) => api.post('/admin/users/', data),
  update: (id: Id, data: Data) => api.patch(`/admin/users/${id}`, data),
  resetPassword: (id: Id, data: Data) => api.post(`/admin/users/${id}/reset-password`, data),
};

export const portfoliosApi = {
  list: () => api.get('/portfolios'),
  create: (data: Data) => api.post('/portfolios', data),
  get: (id: Id) => api.get(`/portfolios/${id}`),
  update: (id: Id, data: Data) => api.put(`/portfolios/${id}`, data),
};

export const intakeDraftsApi = {
  create: (data: Data) => api.post('/work-items/intake/drafts', data),
  generateBatch: (data: Data) => api.post('/work-items/intake/drafts/batch', data),
  adoptBatch: (data: Data) => api.post('/work-items/intake/drafts/batch/adopt', data),
  list: (params: Params = {}) => api.get('/work-items/intake/drafts', { params }),
  get: (draftId: Id) => api.get(`/work-items/intake/drafts/${draftId}`),
  review: (draftId: Id, data: Data) => api.put(`/work-items/intake/drafts/${draftId}`, data),
  adopt: (draftId: Id, data?: Data) => api.post(`/work-items/intake/drafts/${draftId}/adopt`, data ?? {}),
};

export const workspaceApi = {
  summary: (params: Params = {}) => api.get('/workspace/summary', { params }),
  // UX01: three-step onboarding state plus persisted skip/reopen visibility.
  onboarding: () => api.get('/workspace/onboarding'),
  updateOnboarding: (data: Data) => api.put('/workspace/onboarding', data),
};

export const workItemsApi = {
  list: (params: Params = {}) => api.get('/work-items', { params }),
  previewIntake: (data: Data) => api.post('/work-items/intake/preview', data),
  intake: (data: Data) => api.post('/work-items/intake', data),
  create: (data: Data) => api.post('/work-items', data),
  get: (id: Id) => api.get(`/work-items/${id}`),
  ai: {
    createTriageDraft: (id: Id) => api.post(`/work-items/${id}/ai/triage-drafts`),
    reviewTriageDraft: (draftId: Id, data: Data) => api.put(`/work-items/ai-drafts/${draftId}/triage`, data),
    decideTriageDraft: (draftId: Id, data: Data) => api.post(`/work-items/ai-drafts/${draftId}/triage/decision`, data),
    createRefinementDraft: (id: Id) => api.post(`/work-items/${id}/ai/refinement-drafts`),
    reviewRefinementDraft: (draftId: Id, data: Data) => api.put(`/work-items/ai-drafts/${draftId}/refinement`, data),
    decideRefinementDraft: (draftId: Id, data: Data) => api.post(`/work-items/ai-drafts/${draftId}/refinement/decision`, data),
    createDecompositionDraft: (id: Id, data: Data) => api.post(`/work-items/${id}/ai/decomposition-drafts`, data),
    reviewDecompositionDraft: (draftId: Id, data: Data) => api.put(`/work-items/ai-drafts/${draftId}/decomposition`, data),
    reviewAcceptanceDraft: (draftId: Id, data: Data) => api.put(`/work-items/ai-drafts/${draftId}/acceptance`, data),
    decideDecompositionDraft: (draftId: Id, data: Data) => api.post(`/work-items/ai-drafts/${draftId}/decomposition/decision`, data),
  },
  taskBook: (id: Id, params: Params = {}) =>
    api.get(`/work-items/${id}/task-book`, { params, responseType: 'blob' }),
  draftAdoptionFeedback: (draftId: Id, data: Data) =>
    api.post(`/work-items/ai-drafts/${draftId}/adoption-feedback`, data),
  getDraftAdoptionFeedback: (draftId: Id) =>
    api.get(`/work-items/ai-drafts/${draftId}/adoption-feedback`),
  acceptanceEvidence: (workItemId: Id) => api.get(`/work-items/${workItemId}/acceptance-evidence`),
  createAcceptanceEvidence: (workItemId: Id, data: Data) =>
    api.post(`/work-items/${workItemId}/acceptance-evidence`, data),
  deleteAcceptanceEvidence: (workItemId: Id, evidenceId: Id) =>
    api.delete(`/work-items/${workItemId}/acceptance-evidence/${evidenceId}`),
  getByKey: (key: string) => api.get(`/work-items/by-key/${encodeURIComponent(key)}`),
  transitions: (id: Id) => api.get(`/work-items/${id}/transitions`),
  children: (id: Id) => api.get(`/work-items/${id}/children`),
  links: {
    list: (id: Id) => api.get(`/work-items/${id}/links`),
    create: (id: Id, data: Data) => api.post(`/work-items/${id}/links`, data),
    remove: (id: Id, linkId: Id) => api.delete(`/work-items/${id}/links/${linkId}`),
  },
  rank: (id: Id, data: Data) => api.post(`/work-items/${id}/rank`, data),
  board: (projectKey: string, extra?: Params) =>
    api.get('/work-items/board', { params: { project: projectKey, ...extra } }),
  update: (id: Id, data: Record<string, unknown> & { expected_revision: number | undefined }) => api.put(`/work-items/${id}`, data),
  updateStatus: (id: Id, status: string, expectedRevision: number) => api.patch(
    `/work-items/${id}/status`,
    { status, expected_revision: expectedRevision },
  ),
  bulkEdit: (data: Data) => api.post('/work-items/bulk/edit', data),
};

export const insightsApi = {
  delivery: (params: Params = {}) => api.get('/insights/delivery', { params }),
};

export const commentsApi = {
  list: (entityType: string, entityId: Id) => api.get('/comments', { params: { entity_type: entityType, entity_id: entityId } }),
  create: (entityType: string, entityId: Id, data: Data) => api.post('/comments', data, { params: { entity_type: entityType, entity_id: entityId } }),
  delete: (id: Id) => api.delete(`/comments/${id}`),
};

export const activitiesApi = {
  list: (projectId: Id, limit = 20) => api.get('/activities', { params: { project_id: projectId, limit } }),
  // JR-U01: entity-scoped history for the work item detail page.
  listEntity: (projectId: Id, entityType: string, entityId: Id, limit = 50) => api.get('/activities', {
    params: { project_id: projectId, entity_type: entityType, entity_id: entityId, limit },
  }),
};

export const teamsApi = {
  list: (params: Params = {}) => api.get('/teams', { params }),
  create: (data: Data) => api.post('/teams', data),
  get: (id: Id) => api.get(`/teams/${id}`),
  update: (id: Id, data: Data) => api.put(`/teams/${id}`, data),
  listTeamMembers: (teamId: Id) => api.get(`/teams/${teamId}/members`),
  addTeamMember: (teamId: Id, data: Data) => api.post(`/teams/${teamId}/members`, data),
  updateTeamMember: (teamId: Id, userId: Id, data: Data) => api.put(`/teams/${teamId}/members/${userId}`, data),
  removeTeamMember: (teamId: Id, userId: Id) => api.delete(`/teams/${teamId}/members/${userId}`),
  listMembers: (projectId: Id) => api.get(`/teams/projects/${projectId}/members`),
  addMember: (projectId: Id, data: Data) => api.post(`/teams/projects/${projectId}/members`, data),
  updateMember: (projectId: Id, userId: Id, data: Data) => api.put(`/teams/projects/${projectId}/members/${userId}`, data),
  removeMember: (projectId: Id, userId: Id) => api.delete(`/teams/projects/${projectId}/members/${userId}`),
  listUsers: (projectId: Id) => api.get('/teams/users', { params: { project_id: projectId } }),
  // Candidate users for the "add member" picker: active users who are not
  // project members yet. Requires projects:administer on the backend.
  listCandidateUsers: (projectId: Id, params: Params = {}) => api.get('/teams/users/available', { params: { project_id: projectId, ...params } }),
};

export const reposApi = {
  list: (projectId: Id) => api.get('/repos', { params: { project_id: projectId } }),
  create: (data: Data) => api.post('/repos', data),
  get: (id: Id) => api.get(`/repos/${id}`),
  update: (id: Id, data: Data) => api.put(`/repos/${id}`, data),
  delete: (id: Id) => api.delete(`/repos/${id}`),
  getCommits: (id: Id, ref: string, path: string, limit = 20) => api.get(`/repos/${id}/commits`, { params: { ref, path, limit } }),
  getTree: (id: Id, ref: string, path: string) => api.get(`/repos/${id}/tree`, { params: { ref, path } }),
  getBlob: (id: Id, ref: string, path: string) => api.get(`/repos/${id}/blob`, { params: { ref, path } }),
};

// SP1
export const customFieldsApi = {
  list: (projectId: Id) => api.get('/custom-fields', { params: { project_id: projectId } }),
  create: (data: Data) => api.post('/custom-fields', data),
  update: (id: Id, data: Data) => api.put(`/custom-fields/${id}`, data),
  delete: (id: Id) => api.delete(`/custom-fields/${id}`),
  getValues: (workItemId: Id) => api.get(`/work-items/${workItemId}/custom-field-values`),
  setValues: (workItemId: Id, data: Data) => api.post(`/work-items/${workItemId}/custom-field-values`, data),
};

export const filtersApi = {
  search: (data: Data) => api.post('/filters/search', data),
  save: (data: Data) => api.post('/filters', data),
  list: (projectId: Id) => api.get('/filters', { params: { project_id: projectId } }),
  update: (id: Id, data: Data) => api.put(`/filters/${id}`, data),
  delete: (id: Id) => api.delete(`/filters/${id}`),
};

export const timeLogsApi = {
  create: (data: Data) => api.post('/time-logs', data),
  list: (workItemId?: Id, params: Params = {}) => api.get('/time-logs', {
    params: { ...params, ...(workItemId ? { work_item_id: workItemId } : {}) },
  }),
  update: (id: Id, data: Data) => api.put(`/time-logs/${id}`, data),
  delete: (id: Id) => api.delete(`/time-logs/${id}`),
  summary: (workItemId: Id) => api.get('/time-logs/summary', { params: { work_item_id: workItemId } }),
};

export const workItemsBulkApi = {
  bulkCreate: (data: Data) => api.post('/work-items/bulk', data),
  bulkStatus: (data: Data) => api.put('/work-items/bulk/status', data),
};

// SP3
export const sprintReportsApi = {
  burndown: (sprintId: Id) => api.get(`/sprints/${sprintId}/burndown`),
  burnup: (sprintId: Id) => api.get(`/sprints/${sprintId}/burnup`),
  velocity: (projectId: Id, limit = 10) => api.get(`/sprints/projects/${projectId}/velocity`, { params: { limit } }),
  cumulativeFlow: (sprintId: Id) => api.get(`/sprints/${sprintId}/cumulative-flow`),
};

export const managementReportsApi = {
  get: (projectId: Id, params: { date_from: string; date_to: string; as_of: string }) => api.get(`/reports/projects/${projectId}/management`, { params }),
  exportCsv: (projectId: Id, params: { date_from: string; date_to: string; as_of: string }) => api.get(`/reports/projects/${projectId}/management.csv`, {
    params,
    responseType: 'blob',
  }),
};

export const defectAnalysisApi = {
  metrics: (projectId: Id) => api.get(`/defect-analysis/projects/${projectId}/defect-metrics`),
  trend: (projectId: Id, days = 30) => api.get(`/defect-analysis/projects/${projectId}/defect-trend`, { params: { days } }),
  distribution: (projectId: Id) => api.get(`/defect-analysis/projects/${projectId}/defect-distribution`),
};

export const dashboardsApi = {
  list: (projectId: Id) => api.get('/dashboards', { params: { project_id: projectId } }),
  get: (id: Id) => api.get(`/dashboards/${id}`),
  create: (data: Data) => api.post('/dashboards', data),
  update: (id: Id, data: Data) => api.put(`/dashboards/${id}`, data),
  delete: (id: Id) => api.delete(`/dashboards/${id}`),
  addWidget: (dashboardId: Id, data: Data) => api.post(`/dashboards/${dashboardId}/widgets`, data),
  listWidgets: (dashboardId: Id) => api.get(`/dashboards/${dashboardId}/widgets`),
  updateWidget: (dashboardId: Id, widgetId: Id, data: Data) => api.put(`/dashboards/${dashboardId}/widgets/${widgetId}`, data),
  deleteWidget: (dashboardId: Id, widgetId: Id) => api.delete(`/dashboards/${dashboardId}/widgets/${widgetId}`),
  getWidgetData: (dashboardId: Id, widgetId: Id) => api.get(`/dashboards/${dashboardId}/widgets/${widgetId}/data`),
};

export const reportsApi = {
  exportPdf: (data: Data) => api.post('/reports/export/pdf', data, { responseType: 'blob' }),
  exportExcel: (data: Data) => api.post('/reports/export/excel', data, { responseType: 'blob' }),
};

// SP4
export const integrationsApi = {
  list: (projectId: Id) => api.get('/integrations', { params: { project_id: projectId } }),
  create: (data: Data) => api.post('/integrations', data),
  get: (id: Id) => api.get(`/integrations/${id}`),
  update: (id: Id, data: Data) => api.put(`/integrations/${id}`, data),
  delete: (id: Id) => api.delete(`/integrations/${id}`),
  testConnection: (data: Data) => api.post('/integrations/test-connection', data),
  sync: (id: Id) => api.post(`/integrations/${id}/sync`),
  listEvents: (id: Id, limit = 50) => api.get(`/integrations/${id}/events`, { params: { limit } }),
};

export const gitIntegrationApi = {
  workItemLinks: (workItemId: Id) => api.get(`/git-integration/work-items/${workItemId}/links`),
};

export const outboundWebhooksApi = {
  list: (projectId: Id) => api.get('/outbound-webhooks', { params: { project_id: projectId } }),
  create: (data: Data) => api.post('/outbound-webhooks', data),
  update: (id: Id, data: Data) => api.put(`/outbound-webhooks/${id}`, data),
  delete: (id: Id) => api.delete(`/outbound-webhooks/${id}`),
  listLogs: (id: Id, limit = 50) => api.get(`/outbound-webhooks/${id}/logs`, { params: { limit } }),
  test: (data: Data) => api.post('/outbound-webhooks/test', data),
};

// SP5
export const attachmentsApi = {
  upload: (formData: FormData) => api.post('/attachments/upload', formData, { headers: { 'Content-Type': 'multipart/form-data' } }),
  download: (id: Id) => api.get(`/attachments/${id}/download`, { responseType: 'blob' }),
  list: (entityType: string, entityId: Id) => api.get('/attachments', { params: { entity_type: entityType, entity_id: entityId } }),
  delete: (id: Id) => api.delete(`/attachments/${id}`),
};

export const notificationPreferencesApi = {
  list: () => api.get('/notification-preferences'),
  create: (data: Data) => api.post('/notification-preferences', data),
  update: (id: Id, data: Data) => api.put(`/notification-preferences/${id}`, data),
  delete: (id: Id) => api.delete(`/notification-preferences/${id}`),
  eventTypes: () => api.get('/notification-preferences/events'),
};

export const auditLogsApi = {
  list: (params: Params) => api.get('/audit-logs/', { params }),
  get: (id: Id) => api.get(`/audit-logs/${id}`),
};

// New features: Watch/Vote
export const watchesApi = {
  listMy: (entityType: string) => api.get('/watches/my', { params: { entity_type: entityType } }),
  check: (entityType: string, entityId: Id) => api.get('/watches/check', { params: { entity_type: entityType, entity_id: entityId } }),
  count: (entityType: string, entityId: Id) => api.get('/watches/count', { params: { entity_type: entityType, entity_id: entityId } }),
  listWatchers: (entityType: string, entityId: Id) => api.get(`/watches/${entityType}/${entityId}`),
  add: (data: Data) => api.post('/watches', data),
  remove: (entityType: string, entityId: Id) => api.delete(`/watches/${entityType}/${entityId}`),
};

export const votesApi = {
  summary: (entityType: string, entityId: Id) => api.get('/votes/summary', { params: { entity_type: entityType, entity_id: entityId } }),
  listVoters: (entityType: string, entityId: Id) => api.get(`/votes/${entityType}/${entityId}`),
  add: (data: Data) => api.post('/votes', data),
  remove: (entityType: string, entityId: Id) => api.delete(`/votes/${entityType}/${entityId}`),
};

// New features: Components
export const componentsApi = {
  list: (projectId: Id) => api.get(`/components/projects/${projectId}`),
  get: (id: Id) => api.get(`/components/${id}`),
  create: (projectId: Id, data: Data) => api.post(`/components/projects/${projectId}`, data),
  update: (id: Id, data: Data) => api.put(`/components/${id}`, data),
  delete: (id: Id) => api.delete(`/components/${id}`),
  listWorkItemComponents: (workItemId: Id) => api.get(`/components/work-items/${workItemId}`),
  addWorkItemComponent: (workItemId: Id, data: Data) => api.post(`/components/work-items/${workItemId}`, data),
  removeWorkItemComponent: (workItemId: Id, componentId: Id) => api.delete(`/components/work-items/${workItemId}/${componentId}`),
};

// New features: Global Search
export const searchApi = {
  search: (params: Params) => api.get('/search', { params }),
  quick: (q: string, projectId: Id, limit = 10) =>
    api.get('/search/quick', { params: { q, project_id: projectId, limit } }),
  nlQuery: (data: Data) => api.post('/search/nl-query', data),
  suggestFilters: (data: Data) => api.post('/search/suggest-filters', data),
  explainResults: (data: Data) => api.post('/search/explain-results', data),
  // JR-U06: RQL issue navigator
  rqlSearch: (data: Data) => api.post('/search/work-items', data),
  rqlSuggest: (q: string, field?: string) =>
    api.get('/search/rql/suggest', { params: { q, ...(field ? { field } : {}) } }),
  rqlExport: (data: Data) =>
    api.post('/search/work-items/export', data, { responseType: 'blob' }),
};

// New features: Import/Export
export const importExportApi = {
  csvPreview: (file: File) => {
    const formData = new FormData();
    formData.append('file', file);
    return api.post('/import-export/csv/preview', formData, { headers: { 'Content-Type': 'multipart/form-data' } });
  },
  csvImport: (file: File, data: Data) => {
    const formData = new FormData();
    formData.append('file', file);
    formData.append('request', JSON.stringify(data));
    return api.post('/import-export/csv/import', formData, { headers: { 'Content-Type': 'multipart/form-data' } });
  },
  csvExport: (projectId: Id) => api.get('/import-export/csv/export', { params: { project_id: projectId }, responseType: 'blob' }),
  csvTemplate: (projectId: Id) => api.get('/import-export/csv/template', { params: { project_id: projectId }, responseType: 'blob' }),
};

// New features: Versions
export const versionsApi = {
  list: (projectId: Id, statusFilter?: string) => api.get(`/versions/projects/${projectId}`, { params: { status_filter: statusFilter } }),
  get: (id: Id) => api.get(`/versions/${id}`),
  create: (projectId: Id, data: Data) => api.post(`/versions/projects/${projectId}`, data),
  update: (id: Id, data: Data) => api.put(`/versions/${id}`, data),
  release: (id: Id, data: Data) => api.post(`/versions/${id}/release`, data),
  delete: (id: Id) => api.delete(`/versions/${id}`),
  listWorkItemVersions: (workItemId: Id) => api.get(`/versions/work-items/${workItemId}`),
  addWorkItemVersion: (workItemId: Id, data: Data) => api.post(`/versions/work-items/${workItemId}`, data),
  removeWorkItemVersion: (workItemId: Id, linkId: Id) => api.delete(`/versions/work-items/${workItemId}/${linkId}`),
  report: (projectId: Id) => api.get(`/versions/projects/${projectId}/report`),
};

// New features: Security Levels
export const securityLevelsApi = {
  list: (projectId: Id) => api.get(`/security-levels/projects/${projectId}`),
  create: (projectId: Id, data: Data) => api.post(`/security-levels/projects/${projectId}`, data),
  update: (id: Id, data: Data) => api.put(`/security-levels/${id}`, data),
  delete: (id: Id) => api.delete(`/security-levels/${id}`),
  getWorkItemSecurity: (workItemId: Id) => api.get(`/security-levels/work-items/${workItemId}`),
  setWorkItemSecurity: (workItemId: Id, data: Data) => api.put(`/security-levels/work-items/${workItemId}`, data),
};

// New features: Project Templates
export const projectTemplatesApi = {
  list: (activeOnly = true) => api.get('/project-templates', { params: { active_only: activeOnly } }),
  get: (id: Id) => api.get(`/project-templates/${id}`),
  create: (data: Data) => api.post('/project-templates', data),
  update: (id: Id, data: Data) => api.put(`/project-templates/${id}`, data),
  delete: (id: Id) => api.delete(`/project-templates/${id}`),
};

// New AI Enhancement APIs
export const aiEnhancementApi = {
  detectDuplicates: (data: Data) => api.post('/ai/detect-duplicates', data),
  suggestAssignment: (data: Data) => api.post('/ai/suggest-assignment', data),
};

// Phase 2 AI Enhancement APIs
export const aiPhase2Api = {
  meetingIntelligence: (data: Data) => api.post('/ai/meeting-intelligence', data),
};

// PM Assessment APIs
export const pmAssessmentApi = {
  // Templates
  listTemplates: (activeOnly = false) => api.get('/pm-assessment/templates', { params: { active_only: activeOnly } }),
  getTemplate: (id: Id) => api.get(`/pm-assessment/templates/${id}`),
  createTemplate: (data: Data) => api.post('/pm-assessment/templates', data),
  createDefaultTemplate: () => api.post('/pm-assessment/templates/default'),
  updateTemplate: (id: Id, data: Data) => api.put(`/pm-assessment/templates/${id}`, data),
  deleteTemplate: (id: Id) => api.delete(`/pm-assessment/templates/${id}`),
  // Dimensions
  addDimension: (templateId: Id, data: Data) => api.post(`/pm-assessment/templates/${templateId}/dimensions`, data),
  updateDimension: (templateId: Id, dimensionId: Id, data: Data) => api.put(`/pm-assessment/templates/${templateId}/dimensions/${dimensionId}`, data),
  deleteDimension: (templateId: Id, dimensionId: Id) => api.delete(`/pm-assessment/templates/${templateId}/dimensions/${dimensionId}`),
  // Records
  listRecords: (params: Params = {}) => api.get('/pm-assessment/records', { params }),
  getRecord: (id: Id) => api.get(`/pm-assessment/records/${id}`),
  createRecord: (data: Data) => api.post('/pm-assessment/records', data),
  updateRecord: (id: Id, data: Data) => api.put(`/pm-assessment/records/${id}`, data),
  deleteRecord: (id: Id) => api.delete(`/pm-assessment/records/${id}`),
  // Auto-scoring
  autoScore: (recordId: Id, days = 30) => api.post(`/pm-assessment/records/${recordId}/auto-score`, { days }),
  // Manual score override
  setManualScore: (recordId: Id, dimensionId: Id, data: Data) => api.put(`/pm-assessment/records/${recordId}/dimensions/${dimensionId}/manual-score`, data),
  // Ranking
  getRanking: (params: Params = {}) => api.get('/pm-assessment/ranking', { params }),
  // Dashboard
  getDashboard: (projectId?: Id) => api.get('/pm-assessment/dashboard', { params: { project_id: projectId } }),
};

// Gantt Chart APIs
export const ganttApi = {
  listTasks: (projectId: Id) => api.get(`/gantt/projects/${projectId}/tasks`),
  createTask: (data: Data) => api.post('/gantt/tasks', data),
  getTask: (id: Id) => api.get(`/gantt/tasks/${id}`),
  updateTask: (id: Id, data: Data) => api.put(`/gantt/tasks/${id}`, data),
  deleteTask: (id: Id) => api.delete(`/gantt/tasks/${id}`),
  listDependencies: (projectId: Id) => api.get(`/gantt/projects/${projectId}/dependencies`),
  createDependency: (data: Data) => api.post('/gantt/dependencies', data),
  deleteDependency: (id: Id) => api.delete(`/gantt/dependencies/${id}`),
  reorderTasks: (items: unknown[]) => api.put('/gantt/tasks/reorder', { items }),
  getTimeline: (projectId: Id) => api.get(`/gantt/projects/${projectId}/timeline`),
  getMigrationReport: (projectId: Id) => api.get(`/gantt/projects/${projectId}/migration-report`),
};

// Lean Kanban APIs
export const kanbanApi = {
  listBoards: (projectId: Id) => api.get('/kanban/boards', { params: { project_id: projectId } }),
  createBoard: (data: Data) => api.post('/kanban/boards', data),
  getBoard: (id: Id) => api.get(`/kanban/boards/${id}`),
  updateBoard: (id: Id, data: Data) => api.put(`/kanban/boards/${id}`, data),
  deleteBoard: (id: Id) => api.delete(`/kanban/boards/${id}`),
  addColumn: (boardId: Id, data: Data) => api.post(`/kanban/boards/${boardId}/columns`, data),
  updateColumn: (boardId: Id, columnId: Id, data: Data) => api.put(`/kanban/boards/${boardId}/columns/${columnId}`, data),
  deleteColumn: (boardId: Id, columnId: Id) => api.delete(`/kanban/boards/${boardId}/columns/${columnId}`),
  moveCard: (boardId: Id, data: Data) => api.post(`/kanban/boards/${boardId}/move`, data),
  getMetrics: (boardId: Id, days = 30) => api.get(`/kanban/boards/${boardId}/metrics`, { params: { days } }),
};

// Five Whys APIs
export const fiveWhysApi = {
  listAnalyses: (projectId: Id) => api.get(`/five-whys/projects/${projectId}/analyses`),
  createAnalysis: (data: Data) => api.post('/five-whys/analyses', data),
  getAnalysis: (id: Id) => api.get(`/five-whys/analyses/${id}`),
  updateAnalysis: (id: Id, data: Data) => api.put(`/five-whys/analyses/${id}`, data),
  deleteAnalysis: (id: Id) => api.delete(`/five-whys/analyses/${id}`),
  addWhyStep: (analysisId: Id, data: Data) => api.post(`/five-whys/analyses/${analysisId}/whys`, data),
  updateWhyStep: (analysisId: Id, stepId: Id, data: Data) => api.put(`/five-whys/analyses/${analysisId}/whys/${stepId}`, data),
  deleteWhyStep: (analysisId: Id, stepId: Id) => api.delete(`/five-whys/analyses/${analysisId}/whys/${stepId}`),
  addAction: (analysisId: Id, data: Data) => api.post(`/five-whys/analyses/${analysisId}/actions`, data),
  updateAction: (analysisId: Id, actionId: Id, data: Data) => api.put(`/five-whys/analyses/${analysisId}/actions/${actionId}`, data),
  deleteAction: (analysisId: Id, actionId: Id) => api.delete(`/five-whys/analyses/${analysisId}/actions/${actionId}`),
  addParticipant: (analysisId: Id, data: Data) => api.post(`/five-whys/analyses/${analysisId}/participants`, data),
  removeParticipant: (analysisId: Id, participantId: Id) => api.delete(`/five-whys/analyses/${analysisId}/participants/${participantId}`),
  aiSuggest: (analysisId: Id) => api.post(`/five-whys/analyses/${analysisId}/ai-suggest`),
  getProjectSummary: (projectId: Id) => api.get(`/five-whys/projects/${projectId}/summary`),
};

// Feature switches (JR-B01): module visibility behind the default navigation.
export const featuresApi = {
  list: () => api.get('/features'),
};

// E22: enterprise process templates (system templates are read-only, 409 on write).
export const processTemplatesApi = {
  list: (params: Params = {}) => api.get('/process-templates', { params }),
  get: (id: Id) => api.get(`/process-templates/${id}`),
  create: (data: Data) => api.post('/process-templates', data),
  update: (id: Id, data: Data) => api.put(`/process-templates/${id}`, data),
  delete: (id: Id) => api.delete(`/process-templates/${id}`),
};

// E22: team norms with project scope and optimistic version check (409 on mismatch).
export const teamNormsApi = {
  get: (teamId: Id, projectId?: Id) =>
    api.get(`/teams/${teamId}/norms`, { params: projectId ? { project_id: projectId } : {} }),
  put: (teamId: Id, data: Data) => api.put(`/teams/${teamId}/norms`, data),
};

// E25: AI FinOps report, benefit rate and human effort inputs (explicit ai_finops grants).
export const aiFinopsApi = {
  report: (projectId: Id, params: Params = {}) =>
    api.get(`/enterprise/projects/${projectId}/ai-finops`, { params }),
  setRate: (projectId: Id, data: Data) =>
    api.put(`/enterprise/projects/${projectId}/ai-finops/rate`, data),
  listEffortInputs: (projectId: Id, params: Params = {}) =>
    api.get(`/projects/${projectId}/ai-effort-inputs`, { params }),
  createEffortInput: (projectId: Id, data: Data) =>
    api.post(`/projects/${projectId}/ai-effort-inputs`, data),
  updateEffortInput: (inputId: Id, data: Data) => api.put(`/ai-effort-inputs/${inputId}`, data),
  deleteEffortInput: (inputId: Id) => api.delete(`/ai-effort-inputs/${inputId}`),
};

// E27: organizations and row-level isolation switch (platform administrator only).
export const organizationsApi = {
  list: () => api.get('/enterprise/organizations'),
  create: (data: Data) => api.post('/enterprise/organizations', data),
  bindPortfolio: (orgId: Id, portfolioId: Id) =>
    api.post(`/enterprise/organizations/${orgId}/portfolios/${portfolioId}`),
  setIsolation: (orgId: Id, data: Data) =>
    api.put(`/enterprise/organizations/${orgId}/isolation`, data),
  // P06: explicit, audited ownership backfill. Dry-run unless apply=true with
  // the digest returned by the preview.
  backfill: (data: Data) => api.post('/enterprise/organizations/backfill', data),
};

// SCIM Groups explicit organization mappings (platform administrator only).
// SCIM 2.0 service-token endpoints (/scim/v2/Groups*) are called by the IdP
// directly and never through the browser client.
export const scimGroupMappingsApi = {
  list: (params: Params = {}) => api.get('/enterprise/scim/group-mappings', { params }),
  create: (data: Data) => api.post('/enterprise/scim/group-mappings', data),
  remove: (mappingId: Id) => api.delete(`/enterprise/scim/group-mappings/${mappingId}`),
};

// E28: persisted metric anomalies, acknowledge/dismiss and per-project thresholds.
export const anomaliesApi = {
  list: (projectId: Id, params: Params = {}) =>
    api.get(`/metrics/projects/${projectId}/anomalies`, { params }),
  acknowledge: (projectId: Id, anomalyId: Id) =>
    api.post(`/metrics/projects/${projectId}/anomalies/${anomalyId}/acknowledge`),
  dismiss: (projectId: Id, anomalyId: Id) =>
    api.post(`/metrics/projects/${projectId}/anomalies/${anomalyId}/dismiss`),
  getThresholds: (projectId: Id) =>
    api.get(`/metrics/projects/${projectId}/anomaly-thresholds`),
  putThresholds: (projectId: Id, data: Data) =>
    api.put(`/metrics/projects/${projectId}/anomaly-thresholds`, data),
};

// E28: agent run listing, full trace and persisted event replay (new /agent-runs surface).
export const agentRunsApi = {
  list: (params: Params = {}) => api.get('/agent-runs', { params }),
  trace: (runId: Id) => api.get(`/agent-runs/${runId}/trace`),
  events: (runId: Id, afterSeq = 0) =>
    api.get(`/agent-runs/${runId}/events`, { params: { after_seq: afterSeq } }),
};

// E28: administrator system health snapshot (components, queue, scheduler, recent failures).
export const systemHealthApi = {
  get: () => api.get('/admin/system-health'),
};

// E23/E24: published coding evidence for a work item (PR back-links, PR metrics, CI checks).
export const codingEvidenceApi = {
  get: (workItemId: Id) => api.get(`/ai-governance/work-items/${workItemId}/coding-evidence`),
};
