import { useState } from 'react';
import Alert from '../Alert';
import Button from '../Button';
import TextField from '../TextField';
import { serverFieldErrors } from './MedicationForm';
import { DAY_NAMES, DAYS, todayIso, validateSchedule } from './medFormat';

export function scheduleToForm(s) {
  return {
    times: s.times, days_of_week: s.days_of_week, start_date: s.start_date,
    end_date: s.end_date || '', grace_minutes: String(s.grace_minutes ?? 60),
  };
}

export function emptySchedule(med) {
  const today = todayIso();
  return {
    times: ['08:00'],
    days_of_week: [0, 1, 2, 3, 4, 5, 6],
    start_date: med.start_date > today ? med.start_date : today,
    end_date: med.end_date || '',
    grace_minutes: '60',
  };
}

/** Times are wall-clock times in the patient's time zone. */
export default function ScheduleForm({ medication, timezone, initial, submitLabel, onSubmit, onCancel }) {
  const [form, setForm] = useState(initial || emptySchedule(medication));
  const [errors, setErrors] = useState({});
  const [formError, setFormError] = useState('');
  const [saving, setSaving] = useState(false);

  const set = (field, value) => {
    setForm((f) => ({ ...f, [field]: value }));
    setErrors((e) => ({ ...e, [field]: undefined }));
  };
  const setTime = (i, v) => set('times', form.times.map((t, j) => (j === i ? v : t)));
  const toggleDay = (d) =>
    set('days_of_week', form.days_of_week.includes(d)
      ? form.days_of_week.filter((x) => x !== d)
      : [...form.days_of_week, d].sort());

  async function handleSubmit(e) {
    e.preventDefault();
    setFormError('');
    const found = validateSchedule(form);
    setErrors(found);
    if (Object.keys(found).length) {
      setFormError('Please fix the highlighted fields.');
      return;
    }
    setSaving(true);
    try {
      await onSubmit({
        times: form.times.filter((t) => t !== ''),
        days_of_week: form.days_of_week,
        start_date: form.start_date,
        end_date: form.end_date || null,
        grace_minutes: Number(form.grace_minutes),
      });
    } catch (err) {
      setErrors(serverFieldErrors(err));
      setFormError(err.message || 'Could not save. Please try again.');
      setSaving(false);
    }
  }

  return (
    <form onSubmit={handleSubmit} noValidate className="space-y-5" aria-label={`Schedule for ${medication.name}`}>
      <Alert>{formError}</Alert>
      <fieldset>
        <legend className="mb-2 text-base font-semibold text-slate-800">
          Times each day <span className="font-normal text-slate-600">({timezone} time)</span>
        </legend>
        <div className="flex flex-wrap items-end gap-3">
          {form.times.map((t, i) => (
            <div key={i} className="flex items-center gap-1">
              <input
                type="time"
                aria-label={`Dose time ${i + 1}`}
                value={t}
                onChange={(e) => setTime(i, e.target.value)}
                className="min-h-12 rounded-xl border-2 border-slate-300 bg-white px-3 py-2 text-lg focus:border-brand-500 focus:outline-none focus:ring-4 focus:ring-brand-100"
              />
              {form.times.length > 1 && (
                <button
                  type="button"
                  onClick={() => set('times', form.times.filter((_, j) => j !== i))}
                  aria-label={`Remove time ${i + 1}`}
                  className="min-h-12 rounded-lg px-3 text-lg font-semibold text-red-700 hover:bg-red-50"
                >
                  ✕
                </button>
              )}
            </div>
          ))}
          {form.times.length < 12 && (
            <Button variant="secondary" onClick={() => set('times', [...form.times, ''])}>
              + Add time
            </Button>
          )}
        </div>
        {errors.times && <p className="mt-1.5 text-sm font-medium text-red-700">{errors.times}</p>}
      </fieldset>

      <fieldset>
        <legend className="mb-2 text-base font-semibold text-slate-800">Days</legend>
        <div className="flex flex-wrap gap-2">
          {DAYS.map((d, i) => {
            const on = form.days_of_week.includes(i);
            return (
              <button
                key={d}
                type="button"
                aria-pressed={on}
                aria-label={DAY_NAMES[i]}
                onClick={() => toggleDay(i)}
                className={`min-h-12 min-w-14 rounded-xl border-2 px-3 text-lg font-semibold
                  ${on ? 'border-brand-600 bg-brand-600 text-white' : 'border-slate-300 bg-white text-slate-700'}`}
              >
                {d}
              </button>
            );
          })}
        </div>
        {errors.days_of_week && <p className="mt-1.5 text-sm font-medium text-red-700">{errors.days_of_week}</p>}
      </fieldset>

      <div className="grid gap-5 sm:grid-cols-3">
        <TextField label="Start date" type="date" min={medication.start_date} value={form.start_date}
          onChange={(e) => set('start_date', e.target.value)} error={errors.start_date} />
        <TextField label="End date (optional)" type="date" min={form.start_date || undefined}
          max={medication.end_date || undefined} value={form.end_date}
          onChange={(e) => set('end_date', e.target.value)} error={errors.end_date} />
        <TextField label="Mark missed after (minutes)" type="number" min="15" max="240" value={form.grace_minutes}
          onChange={(e) => set('grace_minutes', e.target.value)} error={errors.grace_minutes}
          hint="If nothing is recorded by then, the dose shows as missed." />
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
