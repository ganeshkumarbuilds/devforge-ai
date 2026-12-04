import { apiBlob, apiFetch } from './client';

export const reviewsApi = {
  list: () => apiFetch('/reviews'),
  get: (id) => apiFetch(`/reviews/${id}`),
  upload: (formData) => apiFetch('/reviews/upload', { method: 'POST', body: formData, timeout: 60000 }),
  auditProject: (projectId) => apiFetch(`/reviews/project/${projectId}`, { method: 'POST', timeout: 30000 }),
  exportPdf: (id) => apiBlob(`/reviews/${id}/export/pdf`, { timeout: 60000 }),
  remove: (id) => apiFetch(`/reviews/${id}`, { method: 'DELETE' }),
};
