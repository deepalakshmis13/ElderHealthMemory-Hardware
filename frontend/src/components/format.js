export function formatDate(value) {
  if (!value) return '';
  // Plain dates (YYYY-MM-DD) are calendar dates: don't shift them by time zone.
  const d = /^\d{4}-\d{2}-\d{2}$/.test(value) ? new Date(`${value}T00:00:00`) : new Date(value);
  return d.toLocaleDateString(undefined, { day: 'numeric', month: 'long', year: 'numeric' });
}

export const PERMISSION_LABELS = {
  view_medications: 'See medicines',
  view_adherence: 'See doses taken / missed',
  view_mood: 'See mood check-ins',
  view_journal: 'See shared journal entries',
  record_voice: 'Record voice reminders',
  receive_alerts: 'Receive alerts',
};

export const ROLE_LABELS = { caretaker: 'Caretaker', guardian: 'Guardian', self: 'Patient (own account)' };
