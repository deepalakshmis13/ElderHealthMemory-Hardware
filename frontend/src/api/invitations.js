import { apiRequest } from './client';

export const invitationsApi = {
  mine: () => apiRequest('/invitations/mine'),
  // The token goes in the request body, never in a URL.
  acceptToken: (token) => apiRequest('/invitations/accept', { method: 'POST', body: { token } }),
  accept: (id) => apiRequest(`/invitations/${encodeURIComponent(id)}/accept`, { method: 'POST' }),
  decline: (id) => apiRequest(`/invitations/${encodeURIComponent(id)}/decline`, { method: 'POST' }),
};

/** Shareable link. The token is in the #fragment, which browsers never send to servers. */
export function inviteLink(token) {
  return `${window.location.origin}/invite#token=${encodeURIComponent(token)}`;
}
