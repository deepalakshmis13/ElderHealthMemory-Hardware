import { useMemo, useState } from 'react';
import Alert from './Alert';
import Button from './Button';
import TextField from './TextField';

const PHONE_RE = /^\+?[0-9][0-9 -]{6,19}$/;

export const EMPTY_PATIENT = {
  full_name: '',
  preferred_name: '',
  date_of_birth: '',
  phone: '',
  address: '',
  timezone: 'Asia/Kolkata',
  language: 'English',
  ec_name: '',
  ec_relationship: '',
  ec_phone: '',
};

export function patientToForm(p) {
  return {
    full_name: p.full_name || '',
    preferred_name: p.preferred_name || '',
    date_of_birth: p.date_of_birth || '',
    phone: p.phone || '',
    address: p.address || '',
    timezone: p.timezone || 'Asia/Kolkata',
    language: p.language || 'English',
    ec_name: p.emergency_contact?.name || '',
    ec_relationship: p.emergency_contact?.relationship || '',
    ec_phone: p.emergency_contact?.phone || '',
  };
}

function todayIso() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

/** Mirrors backend validation; the backend re-validates everything. */
export function validatePatient(f) {
  const e = {};
  if (!f.full_name.trim()) e.full_name = 'Enter the patient’s full name';
  else if (f.full_name.trim().length > 100) e.full_name = 'Use 100 characters or fewer';
  if (f.preferred_name.trim().length > 50) e.preferred_name = 'Use 50 characters or fewer';
  if (!f.date_of_birth) e.date_of_birth = 'Enter the date of birth';
  else if (f.date_of_birth > todayIso()) e.date_of_birth = 'Date of birth cannot be in the future';
  else if (f.date_of_birth < '1900-01-01') e.date_of_birth = 'Date of birth must be after 1900';
  if (f.phone.trim() && !PHONE_RE.test(f.phone.trim())) e.phone = 'Enter a valid phone number, e.g. +91 98400 11223';
  if (f.address.trim().length > 300) e.address = 'Use 300 characters or fewer';
  if (!f.language.trim()) e.language = 'Enter a language';
  if (!f.timezone) e.timezone = 'Choose a time zone';
  const anyContact = f.ec_name.trim() || f.ec_relationship.trim() || f.ec_phone.trim();
  if (anyContact) {
    if (!f.ec_name.trim()) e['emergency_contact.name'] = 'Enter the contact’s name';
    if (!f.ec_phone.trim()) e['emergency_contact.phone'] = 'Enter the contact’s phone number';
    else if (!PHONE_RE.test(f.ec_phone.trim())) e['emergency_contact.phone'] = 'Enter a valid phone number';
  }
  return e;
}

export function formToPayload(f) {
  const opt = (v) => v.trim() || null;
  const anyContact = f.ec_name.trim() || f.ec_relationship.trim() || f.ec_phone.trim();
  return {
    full_name: f.full_name.trim(),
    preferred_name: opt(f.preferred_name),
    date_of_birth: f.date_of_birth,
    phone: opt(f.phone),
    address: opt(f.address),
    timezone: f.timezone,
    language: f.language.trim(),
    emergency_contact: anyContact
      ? { name: f.ec_name.trim(), relationship: opt(f.ec_relationship), phone: f.ec_phone.trim() }
      : null,
  };
}

function timeZones(current) {
  let zones = [];
  try {
    zones = Intl.supportedValuesOf('timeZone');
  } catch {
    zones = ['Asia/Kolkata', 'UTC'];
  }
  return zones.includes(current) ? zones : [current, ...zones];
}

export default function PatientForm({ initial = EMPTY_PATIENT, submitLabel, onSubmit, onCancel }) {
  const [form, setForm] = useState(initial);
  const [errors, setErrors] = useState({});
  const [formError, setFormError] = useState('');
  const [saving, setSaving] = useState(false);
  const zones = useMemo(() => timeZones(initial.timezone), [initial.timezone]);

  const update = (field) => (e) => {
    setForm((f) => ({ ...f, [field]: e.target.value }));
    setErrors((errs) => ({ ...errs, [field]: undefined }));
  };

  async function handleSubmit(e) {
    e.preventDefault();
    setFormError('');
    const found = validatePatient(form);
    setErrors(found);
    if (Object.keys(found).length) {
      setFormError('Please fix the highlighted fields.');
      return;
    }
    setSaving(true);
    try {
      await onSubmit(formToPayload(form));
    } catch (err) {
      if (Array.isArray(err.details)) {
        const fieldErrors = {};
        for (const d of err.details) if (d.field) fieldErrors[d.field] = d.message;
        setErrors(fieldErrors);
      }
      setFormError(err.message || 'Could not save. Please try again.');
      setSaving(false);
    }
  }

  return (
    <form onSubmit={handleSubmit} noValidate className="space-y-6">
      <Alert>{formError}</Alert>

      <fieldset className="grid gap-5 sm:grid-cols-2">
        <legend className="mb-3 text-lg font-semibold text-slate-900">Personal details</legend>
        <TextField label="Full name" value={form.full_name} onChange={update('full_name')} error={errors.full_name} autoComplete="off" />
        <TextField
          label="Preferred name (optional)"
          value={form.preferred_name}
          onChange={update('preferred_name')}
          error={errors.preferred_name}
          hint="What they like to be called, e.g. “Radha Amma”."
        />
        <TextField
          label="Date of birth"
          type="date"
          max={todayIso()}
          min="1900-01-01"
          value={form.date_of_birth}
          onChange={update('date_of_birth')}
          error={errors.date_of_birth}
        />
        <TextField label="Preferred language" value={form.language} onChange={update('language')} error={errors.language} />
        <div>
          <label htmlFor="pf-timezone" className="mb-1.5 block text-base font-semibold text-slate-800">
            Time zone
          </label>
          <select
            id="pf-timezone"
            value={form.timezone}
            onChange={update('timezone')}
            className="block min-h-12 w-full rounded-xl border-2 border-slate-300 bg-white px-4 py-3 text-lg focus:border-brand-500 focus:outline-none focus:ring-4 focus:ring-brand-100"
          >
            {zones.map((z) => (
              <option key={z} value={z}>
                {z}
              </option>
            ))}
          </select>
          <p className="mt-1.5 text-sm text-slate-600">Reminders will follow this time zone.</p>
        </div>
      </fieldset>

      <fieldset className="grid gap-5 sm:grid-cols-2">
        <legend className="mb-3 text-lg font-semibold text-slate-900">Contact</legend>
        <TextField label="Phone (optional)" type="tel" value={form.phone} onChange={update('phone')} error={errors.phone} />
        <TextField label="Address (optional)" value={form.address} onChange={update('address')} error={errors.address} />
      </fieldset>

      <fieldset className="grid gap-5 sm:grid-cols-3">
        <legend className="mb-3 text-lg font-semibold text-slate-900">Emergency contact (optional)</legend>
        <TextField label="Contact name" value={form.ec_name} onChange={update('ec_name')} error={errors['emergency_contact.name']} />
        <TextField label="Relationship" value={form.ec_relationship} onChange={update('ec_relationship')} />
        <TextField
          label="Contact phone"
          type="tel"
          value={form.ec_phone}
          onChange={update('ec_phone')}
          error={errors['emergency_contact.phone']}
        />
      </fieldset>

      <div className="flex flex-wrap gap-3">
        <Button type="submit" loading={saving}>
          {submitLabel}
        </Button>
        {onCancel && (
          <Button variant="secondary" onClick={onCancel} disabled={saving}>
            Cancel
          </Button>
        )}
      </div>
    </form>
  );
}
