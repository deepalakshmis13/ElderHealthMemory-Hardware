import { apiRequest } from './client';

const p = (id) => `/patients/${encodeURIComponent(id)}`;
const e = encodeURIComponent;

export const medsApi = {
  list: (pid, status) => apiRequest(`${p(pid)}/medications${status ? `?status=${e(status)}` : ''}`),
  create: (pid, data) => apiRequest(`${p(pid)}/medications`, { method: 'POST', body: data }),
  update: (pid, mid, data) => apiRequest(`${p(pid)}/medications/${e(mid)}`, { method: 'PATCH', body: data }),
  discontinue: (pid, mid, reason) =>
    apiRequest(`${p(pid)}/medications/${e(mid)}/discontinue`, { method: 'POST', body: { reason: reason || null } }),

  schedules: (pid) => apiRequest(`${p(pid)}/schedules`),
  createSchedule: (pid, data) => apiRequest(`${p(pid)}/schedules`, { method: 'POST', body: data }),
  updateSchedule: (pid, sid, data) => apiRequest(`${p(pid)}/schedules/${e(sid)}`, { method: 'PATCH', body: data }),

  doses: (pid, from, to) => {
    const q = new URLSearchParams();
    if (from) q.set('from', from);
    if (to) q.set('to', to);
    const qs = q.toString();
    return apiRequest(`${p(pid)}/doses${qs ? `?${qs}` : ''}`);
  },
  upcoming: (pid, limit = 10) => apiRequest(`${p(pid)}/doses/upcoming?limit=${limit}`),
  events: (pid, doseId) => apiRequest(`${p(pid)}/doses/${e(doseId)}/events`),
  recordEvent: (pid, doseId, type, note) =>
    apiRequest(`${p(pid)}/doses/${e(doseId)}/events`, { method: 'POST', body: { type, note: note || null } }),
};

// Alerts moved to ./alerts.js in Phase 6 (kept here for existing imports).
export { alertsApi } from './alerts';
