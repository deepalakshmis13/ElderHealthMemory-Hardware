import { apiRequest } from './client';

const e = encodeURIComponent;

/** Phase 6: in-app alerts for caretakers and guardians. */
export const alertsApi = {
  list: (status = 'active', patientId) =>
    apiRequest(`/alerts?status=${e(status)}${patientId ? `&patient_id=${e(patientId)}` : ''}`),
  summary: () => apiRequest('/alerts/summary'),
  read: (id) => apiRequest(`/alerts/${e(id)}/read`, { method: 'POST' }),
  readAll: () => apiRequest('/alerts/read-all', { method: 'POST' }),
  acknowledge: (id) => apiRequest(`/alerts/${e(id)}/acknowledge`, { method: 'POST' }),
  resolve: (id, note) => apiRequest(`/alerts/${e(id)}/resolve`, { method: 'POST', body: { note: note || null } }),
  dismiss: (id, note) => apiRequest(`/alerts/${e(id)}/dismiss`, { method: 'POST', body: { note: note || null } }),
};

export const SEVERITY = {
  urgent: { label: 'Urgent', icon: '❗', badge: 'bg-rose-700 text-white', card: 'border-rose-400 bg-rose-50' },
  warning: { label: 'Needs attention', icon: '⚠️', badge: 'bg-amber-200 text-amber-900', card: 'border-amber-300 bg-amber-50' },
  info: { label: 'For information', icon: 'ℹ️', badge: 'bg-sky-100 text-sky-900', card: 'border-sky-200 bg-white' },
};

export const STATUS_LABELS = {
  open: 'New',
  acknowledged: 'Being handled',
  resolved: 'Resolved',
  dismissed: 'Dismissed',
};
