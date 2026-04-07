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

export const requirementsApi = {
  list: (projectId, tree = false) => api.get('/requirements', { params: { project_id: projectId, tree } }),
  get: (id) => api.get(`/requirements/${id}`),
  create: (data) => api.post('/requirements', data),
  update: (id, data) => api.put(`/requirements/${id}`, data),
  delete: (id) => api.delete(`/requirements/${id}`),
  updateStatus: (id, status) => api.patch(`/requirements/${id}/status`, { status }),
  getChildren: (id) => api.get(`/requirements/${id}/children`),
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
