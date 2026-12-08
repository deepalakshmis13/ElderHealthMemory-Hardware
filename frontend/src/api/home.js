import { apiRequest } from './client';

/** Role-scoped home data: GET /api/{role}/home */
export const homeApi = {
  get: (role) => apiRequest(`/${role}/home`),
};
