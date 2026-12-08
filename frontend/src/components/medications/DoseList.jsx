import { useState } from 'react';
import Alert from '../Alert';
import Button from '../Button';
import { DOSE_STATUS, REPORT_KIND, formatDay, time12 } from './medFormat';

export function DoseStatusBadge({ status }) {
  const s = DOSE_STATUS[status] || DOSE_STATUS.scheduled;
  return <span className={`inline-block rounded-full px-3 py-1 text-sm font-semibold ${s.cls}`}>{s.label}</span>;
}

function lastReportText(r) {
  if (!r || r.type === 'missed') return null;
  const at = new Date(r.occurred_at).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' });
  const verb = { taken: 'Marked taken', skipped: 'Marked skipped', acknowledged: 'Reminder seen',
    snoozed: 'Snoozed', triggered: 'Reminder shown' }[r.type] || r.type;
  const who = r.actor_name ? ` by ${r.actor_name}` : '';
  return `${verb}${who} at ${at} (${REPORT_KIND[r.report_kind] || r.report_kind})`;
}

// Button labels. Large and plain; "taken" always means "reported taken".
const ACTION = {
  taken: { label: 'I took it', staff: 'Mark taken', variant: 'primary' },
  skipped: { label: 'Skip this dose', staff: 'Mark skipped', variant: 'secondary' },
  snoozed: { label: 'Remind me in 10 min', staff: 'Snooze', variant: 'secondary' },
  acknowledged: { label: 'I saw this reminder', staff: 'Seen', variant: 'ghost' },
};

/**
 * Doses with their status and the actions the server allows for this viewer
 * (`allowed_actions`). `selfView` uses first-person labels for the patient.
 */
export default function DoseList({ doses, onAction, selfView = false, showDate = false, emptyText = 'No doses.' }) {
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState('');

  async function act(dose, type) {
    if (type === 'skipped' && !window.confirm('Record this dose as skipped (not taken)?')) return;
    setError('');
    setBusy(`${dose.id}:${type}`);
    try {
      await onAction(dose, type);
    } catch (err) {
      setError(err.message || 'Could not save. Please try again.');
    } finally {
      setBusy(null);
    }
  }

  if (!doses.length) return <p className="text-lg text-slate-700">{emptyText}</p>;
  return (
    <div className="space-y-3">
      <Alert>{error}</Alert>
      <ul className="space-y-3" aria-label="Doses">
        {doses.map((d) => {
          const report = lastReportText(d.last_report);
          return (
            <li key={d.id} className="rounded-2xl border-2 border-slate-200 bg-white p-4" aria-label={`${d.medication_name || 'Dose'} at ${time12(d.local_time)}`}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-2xl font-bold text-slate-900">
                  {time12(d.local_time)}
                  {showDate && <span className="ml-2 text-lg font-semibold text-slate-600">{formatDay(d.local_date)}</span>}
                </p>
                <DoseStatusBadge status={d.awaiting_device ? 'awaiting_device' : d.status} />
              </div>
              {d.medication_name ? (
                <p className="mt-1 text-xl text-slate-900">
                  {d.medication_name}
                  {d.medication_strength && ` ${d.medication_strength}`} — <strong>{d.dose_text}</strong>
                </p>
              ) : (
                <p className="mt-1 text-lg text-slate-700">Scheduled medicine</p>
              )}
              {d.instructions && <p className="text-lg text-slate-700">“{d.instructions}”</p>}
              {report && <p className="mt-1 text-base text-slate-600">{report}</p>}
              {d.awaiting_device && (
                <p className="mt-1 text-base text-amber-800">
                  The reminder device has not synced since this dose was due. It will update when the device reconnects.
                </p>
              )}
              {d.status === 'acknowledged' && (
                <p className="mt-1 text-base text-amber-800">Seeing a reminder does not mean the medicine was taken.</p>
              )}
              {onAction && d.allowed_actions.length > 0 && (
                <div className="mt-3 flex flex-wrap gap-3">
                  {d.allowed_actions.map((a) => (
                    <Button
                      key={a}
                      variant={ACTION[a].variant}
                      loading={busy === `${d.id}:${a}`}
                      disabled={busy !== null}
                      onClick={() => act(d, a)}
                    >
                      {selfView ? ACTION[a].label : ACTION[a].staff}
                    </Button>
                  ))}
                </div>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
