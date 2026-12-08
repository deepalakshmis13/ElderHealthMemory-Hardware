import { apiRequest } from './client';

const p = (id) => `/patients/${encodeURIComponent(id)}`;

export const patientsApi = {
  list: () => apiRequest('/patients'),
  get: (id) => apiRequest(p(id)),
  create: (data) => apiRequest('/patients', { method: 'POST', body: data }),
  update: (id, data) => apiRequest(p(id), { method: 'PATCH', body: data }),

  members: (id) => apiRequest(`${p(id)}/members`),
  updateMember: (id, userId, data) =>
    apiRequest(`${p(id)}/members/${encodeURIComponent(userId)}`, { method: 'PATCH', body: data }),
  removeMember: (id, userId) =>
    apiRequest(`${p(id)}/members/${encodeURIComponent(userId)}`, { method: 'DELETE' }),

  invitations: (id) => apiRequest(`${p(id)}/invitations`),
  invite: (id, data) => apiRequest(`${p(id)}/invitations`, { method: 'POST', body: data }),
  revokeInvitation: (id, invitationId) =>
    apiRequest(`${p(id)}/invitations/${encodeURIComponent(invitationId)}/revoke`, { method: 'POST' }),
};
