import { apiFetch, apiBlob, apiStream } from './client';

export const projectsApi = {
  list: (params = {}) => {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== '') qs.set(k, v);
    });
    const q = qs.toString();
    return apiFetch(`/projects${q ? `?${q}` : ''}`);
  },
  stats: () => apiFetch('/projects/stats'),
  toggleFavorite: (id) => apiFetch(`/projects/${id}/favorite`, { method: 'PATCH' }),
  get: (id) => apiFetch(`/projects/${id}`),
  generate: (data) => apiFetch('/projects/generate', { method: 'POST', body: data, timeout: 20000 }),
  update: (id, data) => apiFetch(`/projects/${id}`, { method: 'PATCH', body: data }),
  remove: (id) => apiFetch(`/projects/${id}`, { method: 'DELETE' }),
  resume: (id) => apiFetch('/projects/' + id + '/resume', { method: 'POST' }),
  rebuild: (id) => apiFetch(`/projects/${id}/rebuild`, { method: 'POST' }),
  validate: (id, runtime = false) => apiFetch(`/projects/${id}/validate?runtime=${runtime}`, { method: 'POST', timeout: 600000 }),
  repair: (id, area, model) => apiFetch(`/projects/${id}/repair`, { method: 'POST', body: { area, model }, timeout: 20000 }),
  iterate: (id, data) => apiFetch(`/projects/${id}/iterate`, { method: 'POST', body: data, timeout: 20000 }),
  saveFile: (id, path, content, base) => apiFetch(`/projects/${id}/files`, { method: 'PUT', body: { path, content, base } }),
  deleteFile: (id, path) => apiFetch(`/projects/${id}/files?path=${encodeURIComponent(path)}`, { method: 'DELETE' }),
  fileAiAssist: (id, data) => apiFetch(`/projects/${id}/files/ai-assist`, { method: 'POST', body: data, timeout: 360000 }),
  saveMemory: (id, memory, previous) => apiFetch('/projects/' + id + '/memory', { method: 'PUT', body: { memory, previous } }),
  architecture: (id) => apiFetch(`/projects/${id}/architecture`),
  listRepairs: (id) => apiFetch(`/projects/${id}/repairs`),
  logs: (id, after) => apiFetch(`/projects/${id}/logs${after ? `?after=${after}` : ''}`),
  status: () => apiFetch('/projects/status'),
  downloadZip: (id) => apiBlob(`/projects/${id}/download`, { timeout: 600000 }),
  exportLogs: (id, format = 'markdown') => apiBlob(`/projects/${id}/export/logs?format=${format}`),
  exportDocs: (id, format = 'markdown') => apiBlob(`/projects/${id}/export/docs?format=${format}`),
  listVersions: (id) => apiFetch(`/projects/${id}/versions`),
  getVersion: (id, versionId) => apiFetch(`/projects/${id}/versions/${versionId}`),
  createVersion: (id, data) => apiFetch(`/projects/${id}/versions`, { method: 'POST', body: data }),
  restoreVersion: (id, versionId) => apiFetch(`/projects/${id}/versions/${versionId}/restore`, { method: 'POST' }),
  diffVersions: (id, versionId, compareId) => apiFetch(`/projects/${id}/versions/${versionId}/diff/${compareId}`),
  migration: (id, versionId) => apiFetch(`/projects/${id}/versions/${versionId}/migration`, { timeout: 360000 }),
  previewStatus: (id) => apiFetch(`/projects/${id}/preview/status`),
  previewStart: (id) => apiFetch(`/projects/${id}/preview/start`, { method: 'POST' }),
  previewStop: (id) => apiFetch(`/projects/${id}/preview/stop`, { method: 'POST' }),
  previewLogs: (id, after) => apiFetch(`/projects/${id}/preview/logs${after ? `?after=${after}` : ''}`),
  render: (id, body) => apiFetch('/projects/' + id + '/render', { method: 'POST', body, timeout: 60000 }),
  deployment: (id) => apiFetch(`/projects/${id}/deployment`),
  downloadDeployment: (id) => apiBlob(`/projects/${id}/export/deployment`),
};

let statusRequest;
let checkedAt = 0;
export const aiApi = {
  status: () => {
    if (!statusRequest || Date.now() - checkedAt >= 30000) {
      checkedAt = Date.now();
      statusRequest = apiFetch('/ai/status').catch(error => {
        statusRequest = null;
        throw error;
      });
    }
    return statusRequest;
  },
  models: () => apiFetch('/ai/models'),
  async enhancePrompt(data, signal, progress) {
    let result;
    await apiStream('/ai/enhance-prompt', {
      body: { ...data, stream: true }, signal, timeout: 360000,
      onEvent(event) {
        if (event.received != null) progress(event.received);
        if (event.done || event.error) result = event;
      },
    });
    if (!result?.blueprint) throw new Error(result?.error || 'No blueprint returned.');
    return result;
  },
};

export function downloadFile(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

export async function downloadArtifact(loader, fallbackName) {
  const { blob, filename } = await loader();
  downloadFile(blob, filename || fallbackName);
}
