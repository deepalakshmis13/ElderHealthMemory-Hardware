import { useState } from 'react';
import Alert from '../Alert';
import Button from '../Button';
import TextField from '../TextField';
import MedicationForm from '../medications/MedicationForm';
import ScheduleForm from '../medications/ScheduleForm';
import { EMPTY_MED, ROUTES, daysText, time12 } from '../medications/medFormat';

export const CHECKS = [
  ['name', 'Medicine name matches the prescription'],
  ['strength', 'Strength matches (or none is written)'],
  ['form', 'Form and how it is taken are correct'],
  ['dose', 'Amount per dose and unit are correct'],
  ['frequency', 'Times per day and days of the week are correct'],
  ['instructions', 'Dosage instructions are correct (or none are written)'],
  ['dates', 'Start and end dates are correct'],
  ['total_doses', 'Number of doses is correct (or not written)'],
];

/**
 * Three steps, all typed by the caretaker: medicine details (the existing MedicationForm),
 * dose times (the existing ScheduleForm), then a checklist. Nothing is saved until the
 * caretaker ticks every item and presses "Confirm and save".
 */
export default function ConfirmMedicine({ extraction, timezone, onConfirm, onCancel }) {
  const usable = !extraction.low_confidence && extraction.suggested_name;
  const [step, setStep] = useState('medicine');
  const [med, setMed] = useState(null);
  const [sched, setSched] = useState(null);
  const [nameSeed, setNameSeed] = useState(usable ? extraction.suggested_name : '');
  const [totalDoses, setTotalDoses] = useState('');
  const [checks, setChecks] = useState({});
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);

  const allChecked = CHECKS.every(([k]) => checks[k]);
  const totalInvalid = totalDoses !== '' && !(Number.isInteger(Number(totalDoses)) && Number(totalDoses) >= 1);

  async function save() {
    setError('');
    if (!allChecked) return setError('Tick every item to confirm you checked it against the prescription.');
    if (totalInvalid) return setError('Number of doses must be a whole number, or leave it empty.');
    setSaving(true);
    try {
      await onConfirm({
        medication: med,
        schedule: sched,
        total_doses: totalDoses === '' ? null : Number(totalDoses),
        confirmations: Object.fromEntries(CHECKS.map(([k]) => [k, true])),
      });
    } catch (err) {
      setError(err.message || 'Could not save. Please try again.');
      setSaving(false);
    }
  }

  return (
    <div className="space-y-5 rounded-2xl border-2 border-brand-200 bg-white p-5" aria-label="Review and add medicine" role="group">
      <ol className="flex flex-wrap gap-2 text-base font-semibold" aria-label="Steps">
        {[['medicine', '1. Medicine details'], ['times', '2. Dose times'], ['check', '3. Check and confirm']].map(([k, l]) => (
          <li key={k} className={`rounded-full px-3 py-1 ${step === k ? 'bg-brand-600 text-white' : 'bg-slate-100 text-slate-700'}`}
            aria-current={step === k ? 'step' : undefined}>{l}</li>
        ))}
      </ol>

      {step === 'medicine' && (
        <>
          <Alert kind="info">
            Computer suggestion for the name: <strong>“{extraction.suggested_name || 'nothing readable'}”</strong>.{' '}
            {usable
              ? 'It is filled in below. Check every letter against the prescription and correct it if needed.'
              : 'The computer was not sure, so the name is left empty. Type it from the prescription.'}{' '}
            Everything else must be typed from the prescription. The app never fills in doses.
          </Alert>
          {!usable && extraction.suggested_name && !nameSeed && (
            <Button variant="secondary" onClick={() => setNameSeed(extraction.suggested_name)}>
              Use the uncertain suggestion as a starting point
            </Button>
          )}
          <MedicationForm
            key={nameSeed}
            initial={med || { ...EMPTY_MED, name: nameSeed }}
            submitLabel="Next: dose times"
            onCancel={onCancel}
            onSubmit={async (data) => {
              setMed(data);
              setStep('times');
            }}
          />
        </>
      )}

      {step === 'times' && med && (
        <>
          <p className="text-lg text-slate-800">How often is <strong>{med.name}</strong> taken, as written on the prescription?</p>
          <ScheduleForm
            medication={med}
            timezone={timezone}
            initial={sched ? { ...sched, end_date: sched.end_date || '', grace_minutes: String(sched.grace_minutes) } : undefined}
            submitLabel="Next: check and confirm"
            onCancel={() => setStep('medicine')}
            onSubmit={async (data) => {
              setSched(data);
              setStep('check');
            }}
          />
        </>
      )}

      {step === 'check' && med && sched && (
        <div className="space-y-5">
          <dl className="grid gap-x-6 gap-y-2 text-lg sm:grid-cols-[auto_1fr]">
            <dt className="font-semibold text-slate-700">Medicine</dt>
            <dd>{med.name}{med.strength ? ` ${med.strength}` : ''}</dd>
            <dt className="font-semibold text-slate-700">Form / route</dt>
            <dd>{med.form} · {ROUTES[med.route]}</dd>
            <dt className="font-semibold text-slate-700">Each dose</dt>
            <dd>{med.dose_amount} {med.dose_unit}</dd>
            <dt className="font-semibold text-slate-700">Times</dt>
            <dd>{sched.times.map(time12).join(', ')} · {daysText(sched.days_of_week)} ({sched.times.length} per day)</dd>
            <dt className="font-semibold text-slate-700">Instructions</dt>
            <dd>{med.instructions || 'None written'}</dd>
            <dt className="font-semibold text-slate-700">Dates</dt>
            <dd>From {sched.start_date}{sched.end_date ? ` to ${sched.end_date}` : ', no end date'}</dd>
          </dl>
          <TextField
            label="Number of doses on the prescription (optional)"
            type="number"
            min="1"
            inputMode="numeric"
            value={totalDoses}
            onChange={(e) => setTotalDoses(e.target.value)}
            error={totalInvalid ? 'Use a whole number, or leave empty' : undefined}
            hint="Only if the prescription states it, e.g. “10 tablets”. Leave empty otherwise."
          />
          <fieldset className="space-y-2">
            <legend className="mb-2 text-lg font-semibold text-slate-900">I checked each item against the prescription:</legend>
            {CHECKS.map(([k, label]) => (
              <label key={k} className="flex min-h-12 items-center gap-3 rounded-xl bg-slate-50 px-3 text-lg">
                <input type="checkbox" className="h-6 w-6" checked={!!checks[k]}
                  onChange={(e) => setChecks((c) => ({ ...c, [k]: e.target.checked }))} />
                {label}
              </label>
            ))}
          </fieldset>
          <Alert>{error}</Alert>
          <div className="flex flex-wrap gap-3">
            <Button onClick={save} loading={saving} disabled={!allChecked}>Confirm and save medicine</Button>
            <Button variant="secondary" onClick={() => setStep('times')} disabled={saving}>Back</Button>
            <Button variant="ghost" onClick={onCancel} disabled={saving}>Cancel</Button>
          </div>
        </div>
      )}
    </div>
  );
}
