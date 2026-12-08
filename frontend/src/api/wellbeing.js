import { apiRequest } from './client';

const w = (pid) => `/patients/${encodeURIComponent(pid)}/wellbeing`;
const e = encodeURIComponent;

/** Phase 8: mood check-ins, journal, breathing, help requests, caretaker overview. */
export const wellbeingApi = {
  today: (pid) => apiRequest(`${w(pid)}/today`),
  checkIn: (pid, mood, note) => apiRequest(`${w(pid)}/moods`, { method: 'POST', body: { mood, note: note || null } }),
  moods: (pid, days = 30) => apiRequest(`${w(pid)}/moods?days=${days}`),
  journal: (pid) => apiRequest(`${w(pid)}/journal`),
  addJournal: (pid, { text, visibility, transcriptSource, audio }) => {
    const form = new FormData();
    form.append('text', text || '');
    form.append('visibility', visibility);
    form.append('transcript_source', transcriptSource);
    if (audio) form.append('file', audio, 'journal.wav');
    return apiRequest(`${w(pid)}/journal`, { method: 'POST', body: form });
  },
  updateJournal: (pid, id, body) => apiRequest(`${w(pid)}/journal/${e(id)}`, { method: 'PATCH', body }),
  deleteJournal: (pid, id) => apiRequest(`${w(pid)}/journal/${e(id)}`, { method: 'DELETE' }),
  journalAudio: (pid, id) => apiRequest(`${w(pid)}/journal/${e(id)}/audio`, { responseType: 'blob' }),
  activity: (pid, type, durationS = 0) =>
    apiRequest(`${w(pid)}/activities`, { method: 'POST', body: { type, duration_s: durationS } }),
  help: (pid, note) => apiRequest(`${w(pid)}/help`, { method: 'POST', body: { note: note || null } }),
  overview: (pid) => apiRequest(`${w(pid)}/overview`),
  review: (pid, fid, note) =>
    apiRequest(`${w(pid)}/flags/${e(fid)}/review`, { method: 'POST', body: { note: note || null } }),
};

export const MOODS = [
  { value: 1, label: 'Very low', face: '😢' },
  { value: 2, label: 'Low', face: '🙁' },
  { value: 3, label: 'Okay', face: '😐' },
  { value: 4, label: 'Good', face: '🙂' },
  { value: 5, label: 'Very good', face: '😄' },
];

export const VISIBILITY = {
  private: { label: 'Only me', hint: 'Nobody else can read it.' },
  caretaker: { label: 'Me and my caretaker', hint: 'Your caretaker can read and listen to it.' },
  care_team: { label: 'My whole care team', hint: 'Your caretaker and family members you allowed can read it.' },
};
