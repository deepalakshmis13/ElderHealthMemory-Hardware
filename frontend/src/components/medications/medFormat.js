/** Labels, options and client-side validation for medicines and schedules.
 * The backend re-validates everything; nothing here suggests or fills in doses. */

export const FORMS = ['tablet', 'capsule', 'liquid', 'injection', 'inhaler', 'drops', 'cream', 'patch', 'powder', 'other'];
export const UNITS = ['tablet', 'capsule', 'ml', 'mg', 'mcg', 'g', 'drop', 'puff', 'unit', 'sachet', 'patch', 'application'];
export const ROUTES = {
  oral: 'By mouth (oral)',
  sublingual: 'Under the tongue',
  topical: 'On the skin (topical)',
  inhaled: 'Inhaled',
  nasal: 'In the nose',
  eye: 'In the eye',
  ear: 'In the ear',
  injection: 'Injection',
  transdermal: 'Skin patch (transdermal)',
  rectal: 'Rectal',
  other: 'Other',
};
export const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
export const DAY_NAMES = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];

export const DOSE_STATUS = {
  scheduled: { label: 'Due', cls: 'bg-slate-100 text-slate-800' },
  triggered: { label: 'Reminder shown', cls: 'bg-brand-100 text-brand-900' },
  snoozed: { label: 'Snoozed', cls: 'bg-amber-100 text-amber-900' },
  acknowledged: { label: 'Reminder seen – not confirmed taken', cls: 'bg-amber-100 text-amber-900' },
  taken: { label: 'Reported taken', cls: 'bg-green-100 text-green-900' },
  skipped: { label: 'Skipped', cls: 'bg-slate-200 text-slate-800' },
  missed: { label: 'Missed', cls: 'bg-red-100 text-red-900' },
  awaiting_device: { label: 'Unknown – device offline', cls: 'bg-amber-100 text-amber-900' },
};

export const REPORT_KIND = {
  self_reported: 'reported by the patient',
  caregiver_reported: 'reported by the caretaker',
  system: 'recorded automatically',
  device: 'from the reminder device',
};

export const cap = (s) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : s);

export function todayIso(d = new Date()) {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

export function addDays(iso, n) {
  const d = new Date(`${iso}T00:00:00`);
  d.setDate(d.getDate() + n);
  return todayIso(d);
}

/** "2026-12-07" -> "Mon 7 Dec" (calendar date, no time-zone shift). */
export function formatDay(iso) {
  return new Date(`${iso}T00:00:00`).toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short' });
}

export function daysText(days) {
  if (days.length === 7) return 'Every day';
  if (days.join() === '0,1,2,3,4') return 'Weekdays';
  if (days.join() === '5,6') return 'Weekends';
  return days.map((d) => DAYS[d]).join(', ');
}

/** "08:00" -> "8:00 AM" (display only; stored times are 24 h). */
export function time12(t) {
  const [h, m] = t.split(':').map(Number);
  const suffix = h < 12 ? 'AM' : 'PM';
  return `${h % 12 === 0 ? 12 : h % 12}:${String(m).padStart(2, '0')} ${suffix}`;
}

// ------------------------------------------------------------ medication form

export const EMPTY_MED = {
  name: '', strength: '', form: '', dose_amount: '', dose_unit: '', route: '',
  instructions: '', notes: '', start_date: '', end_date: '',
};

export function medToForm(m) {
  return {
    name: m.name, strength: m.strength || '', form: m.form, dose_amount: String(m.dose_amount),
    dose_unit: m.dose_unit, route: m.route, instructions: m.instructions || '', notes: m.notes || '',
    start_date: m.start_date, end_date: m.end_date || '',
  };
}

export function validateMedication(f) {
  const e = {};
  if (!f.name.trim()) e.name = 'Enter the medicine name as written on the prescription';
  else if (f.name.trim().length > 100) e.name = 'Use 100 characters or fewer';
  if (f.strength.trim().length > 50) e.strength = 'Use 50 characters or fewer';
  if (!f.form) e.form = 'Choose the form';
  const amount = Number(f.dose_amount);
  if (f.dose_amount === '' || Number.isNaN(amount)) e.dose_amount = 'Enter how much is taken per dose';
  else if (amount <= 0 || amount > 10000) e.dose_amount = 'Enter an amount greater than 0';
  else if (Math.round(amount * 1000) / 1000 !== amount) e.dose_amount = 'Use at most 3 decimal places';
  if (!f.dose_unit) e.dose_unit = 'Choose the unit';
  if (!f.route) e.route = 'Choose how it is taken';
  if (f.instructions.trim().length > 300) e.instructions = 'Use 300 characters or fewer';
  if (f.notes.trim().length > 1000) e.notes = 'Use 1000 characters or fewer';
  if (!f.start_date) e.start_date = 'Enter the start date';
  if (f.end_date && f.start_date && f.end_date < f.start_date) e.end_date = 'End date cannot be before the start date';
  return e;
}

export function formToMed(f) {
  const opt = (v) => v.trim() || null;
  return {
    name: f.name.trim(), strength: opt(f.strength), form: f.form, dose_amount: Number(f.dose_amount),
    dose_unit: f.dose_unit, route: f.route, instructions: opt(f.instructions), notes: opt(f.notes),
    start_date: f.start_date, end_date: f.end_date || null,
  };
}

// ------------------------------------------------------------ schedule form

const TIME_RE = /^([01]\d|2[0-3]):[0-5]\d$/;

export function validateSchedule(f) {
  const e = {};
  const times = f.times.filter((t) => t !== '');
  if (!times.length) e.times = 'Add at least one time';
  else if (times.some((t) => !TIME_RE.test(t))) e.times = 'Use a valid time, e.g. 08:00';
  else if (new Set(times).size !== times.length) e.times = 'The same time is listed twice';
  if (!f.days_of_week.length) e.days_of_week = 'Choose at least one day';
  if (!f.start_date) e.start_date = 'Enter the start date';
  if (f.end_date && f.start_date && f.end_date < f.start_date) e.end_date = 'End date cannot be before the start date';
  return e;
}
