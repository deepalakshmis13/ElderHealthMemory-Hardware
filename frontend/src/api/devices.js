import { apiRequest } from './client';

// Caretaker-side device management. Device tokens, pairing secrets and Firebase
// credentials never reach the browser: the API returns status information only.
const p = (id) => `/patients/${encodeURIComponent(id)}/devices`;
const e = encodeURIComponent;

export const devicesApi = {
  list: () => apiRequest('/devices'),
  forPatient: (pid) => apiRequest(p(pid)),
  pair: (pid, pairingCode, label) =>
    apiRequest(`${p(pid)}/pair`, { method: 'POST', body: { pairing_code: pairingCode, label: label || null } }),
  revoke: (pid, did, reason) =>
    apiRequest(`${p(pid)}/${e(did)}/revoke`, { method: 'POST', body: { reason: reason || null } }),
  command: (pid, did, type) => apiRequest(`${p(pid)}/${e(did)}/commands`, { method: 'POST', body: { type } }),
};
