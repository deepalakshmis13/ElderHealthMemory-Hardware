import { apiRequest, refreshSession } from './client';

export const authApi = {
  register: (payload) => apiRequest('/auth/register', { method: 'POST', body: payload, auth: false }),
  login: (email, password) =>
    apiRequest('/auth/login', { method: 'POST', body: { email, password }, auth: false }),
  logout: () => apiRequest('/auth/logout', { method: 'POST', auth: false }),
  me: () => apiRequest('/auth/me'),
  refresh: () => refreshSession(),
};
