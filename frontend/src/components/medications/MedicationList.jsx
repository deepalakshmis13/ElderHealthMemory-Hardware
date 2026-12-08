import { formatDate } from '../format';
import { ROUTES, cap, daysText, time12 } from './medFormat';

function ScheduleLine({ s }) {
  return (
    <li className="text-lg text-slate-800">
      <span className="font-semibold">{s.times.map(time12).join(', ')}</span> · {daysText(s.days_of_week)}
      {s.status === 'paused' && (
        <span className="ml-2 rounded-full bg-amber-100 px-2 py-0.5 text-sm font-semibold text-amber-900">Paused</span>
      )}
      {s.end_date && <span className="text-base text-slate-600"> · until {formatDate(s.end_date)}</span>}
    </li>
  );
}

/** One medicine. `actions` (caretaker only) is rendered under the details. */
/** `hideSchedules`: the caller renders the schedules itself (caretaker page with edit controls). */
export function MedicationItem({ med, actions, children, hideSchedules = false }) {
  const discontinued = med.status === 'discontinued';
  return (
    <li className={`rounded-2xl border-2 p-5 ${discontinued ? 'border-slate-200 bg-slate-50' : 'border-slate-200 bg-white'}`}>
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-2xl font-bold text-slate-900">
          {med.name}
          {med.strength && <span className="ml-2 text-xl font-semibold text-slate-700">{med.strength}</span>}
        </h3>
        {discontinued && (
          <span className="rounded-full bg-slate-200 px-3 py-1 text-sm font-semibold text-slate-800">Discontinued</span>
        )}
      </div>
      <p className="mt-1 text-lg text-slate-800">
        Take <strong>{med.dose_text}</strong> · {cap(med.form)} · {ROUTES[med.route] || med.route}
      </p>
      {med.instructions && <p className="mt-1 text-lg text-slate-800">“{med.instructions}”</p>}
      <p className="mt-1 text-base text-slate-600">
        From {formatDate(med.start_date)}
        {med.end_date ? ` to ${formatDate(med.end_date)}` : ' · no end date'}
      </p>
      {discontinued && (
        <p className="mt-1 text-base text-slate-600">
          Stopped {formatDate(med.discontinued_at)}
          {med.discontinued_reason && ` — ${med.discontinued_reason}`}
        </p>
      )}
      {med.notes && <p className="mt-1 text-base text-slate-600">Notes: {med.notes}</p>}
      {!discontinued && !hideSchedules && (
        med.schedules.length ? (
          <ul className="mt-3 space-y-1" aria-label={`Times for ${med.name}`}>
            {med.schedules.map((s) => <ScheduleLine key={s.id} s={s} />)}
          </ul>
        ) : (
          <p className="mt-3 text-base text-amber-800">No times set yet.</p>
        )
      )}
      {actions && <div className="mt-4 flex flex-wrap gap-3">{actions}</div>}
      {children}
    </li>
  );
}

/** Read-only list: active medicines, then (optionally) discontinued ones. */
export default function MedicationList({ meds, showDiscontinued = true, emptyText = 'No medicines have been added yet.' }) {
  const active = meds.filter((m) => m.status === 'active');
  const stopped = meds.filter((m) => m.status === 'discontinued');
  return (
    <div className="space-y-6">
      {active.length ? (
        <ul className="space-y-4" aria-label="Current medicines">
          {active.map((m) => <MedicationItem key={m.id} med={m} />)}
        </ul>
      ) : (
        <p className="text-lg text-slate-700">{emptyText}</p>
      )}
      {showDiscontinued && stopped.length > 0 && (
        <section>
          <h3 className="mb-3 text-xl font-semibold text-slate-900">Stopped medicines</h3>
          <ul className="space-y-4" aria-label="Discontinued medicines">
            {stopped.map((m) => <MedicationItem key={m.id} med={m} />)}
          </ul>
        </section>
      )}
    </div>
  );
}
