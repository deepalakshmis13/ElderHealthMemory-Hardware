import { useId, useState } from 'react';
import Alert from '../Alert';
import Button from '../Button';
import TextField from '../TextField';
import { EMPTY_MED, FORMS, ROUTES, UNITS, cap, formToMed, validateMedication } from './medFormat';

export function SelectField({ label, value, onChange, error, options, placeholder = 'Choose…' }) {
  const id = useId();
  return (
    <div>
      <label htmlFor={id} className="mb-1.5 block text-base font-semibold text-slate-800">
        {label}
      </label>
      <select
        id={id}
        value={value}
        onChange={onChange}
        aria-invalid={error ? 'true' : undefined}
        aria-describedby={error ? `${id}-error` : undefined}
        className={`block min-h-12 w-full rounded-xl border-2 bg-white px-4 py-3 text-lg focus:outline-none focus:ring-4
          ${error ? 'border-red-500 focus:ring-red-100' : 'border-slate-300 focus:border-brand-500 focus:ring-brand-100'}`}
      >
        <option value="">{placeholder}</option>
        {options.map(([v, l]) => (
          <option key={v} value={v}>
            {l}
          </option>
        ))}
      </select>
      {error && (
        <p id={`${id}-error`} className="mt-1.5 text-sm font-medium text-red-700">
          {error}
        </p>
      )}
    </div>
  );
}

/** Applies server field errors ("body.dose_amount" or "dose_amount") to the form. */
export function serverFieldErrors(err) {
  const out = {};
  if (Array.isArray(err?.details)) {
    for (const d of err.details) if (d.field) out[d.field.replace(/^body\./, '')] = d.message;
  }
  return out;
}

export default function MedicationForm({ initial = EMPTY_MED, submitLabel, onSubmit, onCancel }) {
  const [form, setForm] = useState(initial);
  const [errors, setErrors] = useState({});
  const [formError, setFormError] = useState('');
  const [saving, setSaving] = useState(false);

  const update = (field) => (e) => {
    setForm((f) => ({ ...f, [field]: e.target.value }));
    setErrors((errs) => ({ ...errs, [field]: undefined }));
  };

  async function handleSubmit(e) {
    e.preventDefault();
    setFormError('');
    const found = validateMedication(form);
    setErrors(found);
    if (Object.keys(found).length) {
      setFormError('Please fix the highlighted fields.');
      return;
    }
    setSaving(true);
    try {
      await onSubmit(formToMed(form));
    } catch (err) {
      setErrors(serverFieldErrors(err));
      setFormError(err.message || 'Could not save. Please try again.');
      setSaving(false);
    }
  }

  return (
    <form onSubmit={handleSubmit} noValidate className="space-y-5" aria-label="Medicine details">
      <Alert>{formError}</Alert>
      <Alert kind="info">
        Enter the details exactly as written on the prescription or label. The app does not suggest or change doses.
      </Alert>
      <div className="grid gap-5 sm:grid-cols-2">
        <TextField label="Medicine name" value={form.name} onChange={update('name')} error={errors.name} autoComplete="off" />
        <TextField
          label="Strength (optional)"
          value={form.strength}
          onChange={update('strength')}
          error={errors.strength}
          hint="As on the label, e.g. 500 mg"
        />
        <SelectField label="Form" value={form.form} onChange={update('form')} error={errors.form}
          options={FORMS.map((v) => [v, cap(v)])} />
        <SelectField label="How it is taken" value={form.route} onChange={update('route')} error={errors.route}
          options={Object.entries(ROUTES)} />
        <TextField label="Amount per dose" type="number" inputMode="decimal" min="0" step="any"
          value={form.dose_amount} onChange={update('dose_amount')} error={errors.dose_amount} />
        <SelectField label="Unit" value={form.dose_unit} onChange={update('dose_unit')} error={errors.dose_unit}
          options={UNITS.map((v) => [v, v])} />
        <TextField
          label="Dosage instructions (optional)"
          value={form.instructions}
          onChange={update('instructions')}
          error={errors.instructions}
          hint="As prescribed, e.g. “After breakfast with water”"
          className="sm:col-span-2"
        />
        <TextField label="Start date" type="date" value={form.start_date} onChange={update('start_date')} error={errors.start_date} />
        <TextField
          label="End date (optional)"
          type="date"
          min={form.start_date || undefined}
          value={form.end_date}
          onChange={update('end_date')}
          error={errors.end_date}
          hint="Leave empty if there is no end date"
        />
        <TextField label="Notes (optional)" value={form.notes} onChange={update('notes')} error={errors.notes} className="sm:col-span-2" />
      </div>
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
