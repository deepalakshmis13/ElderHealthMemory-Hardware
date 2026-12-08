import { apiRequest } from './client';

const base = (pid) => `/patients/${encodeURIComponent(pid)}/prescriptions`;
const e = encodeURIComponent;

/** Phase 7: prescription images and OCR medicine-name suggestions (caretaker only). */
export const prescriptionsApi = {
  list: (pid) => apiRequest(base(pid)),
  get: (pid, rid) => apiRequest(`${base(pid)}/${e(rid)}`),
  upload: (pid, file) => {
    const form = new FormData();
    form.append('file', file);
    return apiRequest(base(pid), { method: 'POST', body: form });
  },
  update: (pid, rid, data) => apiRequest(`${base(pid)}/${e(rid)}`, { method: 'PATCH', body: data }),
  image: (pid, rid) => apiRequest(`${base(pid)}/${e(rid)}/image`, { responseType: 'blob' }),
  suggest: (pid, rid, box) => apiRequest(`${base(pid)}/${e(rid)}/extractions`, { method: 'POST', body: box }),
  discard: (pid, rid, eid) => apiRequest(`${base(pid)}/${e(rid)}/extractions/${e(eid)}/discard`, { method: 'POST' }),
  confirm: (pid, rid, eid, data) =>
    apiRequest(`${base(pid)}/${e(rid)}/extractions/${e(eid)}/confirm`, { method: 'POST', body: data }),
};
