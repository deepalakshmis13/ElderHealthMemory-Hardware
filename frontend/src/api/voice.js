import { apiRequest } from './client';

const p = (pid) => `/patients/${encodeURIComponent(pid)}`;
const e = encodeURIComponent;

/** Phase 5: family voice reminder messages. */
export const voiceApi = {
  list: (pid) => apiRequest(`${p(pid)}/voice-recordings`),
  limits: (pid) => apiRequest(`${p(pid)}/voice-recordings/limits`),
  upload: (pid, title, blob) => {
    const form = new FormData();
    form.append('title', title);
    form.append('file', blob, 'message.wav');
    return apiRequest(`${p(pid)}/voice-recordings`, { method: 'POST', body: form });
  },
  audio: (pid, vid) => apiRequest(`${p(pid)}/voice-recordings/${e(vid)}/audio`, { responseType: 'blob' }),
  approve: (pid, vid) => apiRequest(`${p(pid)}/voice-recordings/${e(vid)}/approve`, { method: 'POST' }),
  reject: (pid, vid, reason) =>
    apiRequest(`${p(pid)}/voice-recordings/${e(vid)}/reject`, { method: 'POST', body: { reason: reason || null } }),
  remove: (pid, vid) => apiRequest(`${p(pid)}/voice-recordings/${e(vid)}`, { method: 'DELETE' }),
  setDefault: (pid, vid) => apiRequest(`${p(pid)}/voice-default`, { method: 'PUT', body: { recording_id: vid } }),
  assign: (pid, sid, vid) => apiRequest(`${p(pid)}/schedules/${e(sid)}/voice`, { method: 'PUT', body: { recording_id: vid } }),
};
