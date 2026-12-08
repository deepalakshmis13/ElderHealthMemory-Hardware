import { useState } from 'react';
import { CircleAlert, Info, TriangleAlert } from 'lucide-react';
import { Link } from 'react-router-dom';

const SEV_ICONS = { urgent: CircleAlert, warning: TriangleAlert, info: Info };
import { SEVERITY, STATUS_LABELS, alertsApi } from '../../api/alerts';
import Alert from '../Alert';
import Button from '../Button';

export function when(iso) {
  return new Date(iso).toLocaleString(undefined, { weekday: 'short', day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' });
}

/**
 * One alert with the actions the server says this user may take (`alert.actions`).
 * Resolve / dismiss ask for an optional note first.
 */
export default function AlertCard({ alert, onChanged, compact = false }) {
  const [busy, setBusy] = useState(null);
  const [closing, setClosing] = useState(null); // 'resolve' | 'dismiss'
  const [note, setNote] = useState('');
  const [error, setError] = useState('');
  const sev = SEVERITY[alert.severity] || SEVERITY.info;
  const SevIcon = SEV_ICONS[alert.severity] || Info;
  const active = alert.status === 'open' || alert.status === 'acknowledged';
  const can = (a) => alert.actions.includes(a);

  async function run(action, fn) {
    setError('');
    setBusy(action);
    try {
      await fn();
      setClosing(null);
      setNote('');
      await onChanged?.();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(null);
    }
  }

  return (
    <li
      className={`space-y-3 rounded-2xl border p-4 ${active ? sev.card : 'border-slate-200 bg-slate-50'}`}
      aria-label={`${sev.label}: ${alert.title}, ${alert.patient_name}${alert.read ? '' : ', unread'}`}
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className={`inline-flex items-center gap-1 rounded-full px-3 py-1 text-sm font-bold ${sev.badge}`}>
          <SevIcon className="h-4 w-4" aria-hidden="true" /> {sev.label}
        </span>
        <span className="rounded-full bg-white px-3 py-1 text-sm font-semibold text-slate-700 ring-1 ring-slate-300">
          {STATUS_LABELS[alert.status]}
        </span>
        {!alert.read && <span className="rounded-full bg-brand-600 px-3 py-1 text-sm font-semibold text-white">Unread</span>}
      </div>
      <div>
        <h3 className="text-xl font-semibold text-slate-900">{alert.title}: {alert.patient_name}</h3>
        <p className="mt-1 text-lg text-slate-800">{alert.message}</p>
        <p className="mt-1 text-base text-slate-600">
          <time dateTime={alert.created_at}>{when(alert.created_at)}</time>
          {alert.status === 'acknowledged' && alert.acknowledged_by_name && ` · Being handled by ${alert.acknowledged_by_name}`}
          {alert.resolved_at && ` · ${STATUS_LABELS[alert.status]} ${when(alert.resolved_at)}`}
          {alert.resolved_automatically && ' (automatically)'}
        </p>
        {alert.resolution_note && <p className="mt-1 text-base text-slate-700">Note: “{alert.resolution_note}”</p>}
      </div>

      {closing ? (
        <div className="space-y-2">
          <label className="block text-base text-slate-800">
            {closing === 'resolve' ? 'What was done? (optional)' : 'Why is it not needed? (optional)'}
            <input className="mt-1 w-full rounded-xl border-2 border-slate-300 p-2 text-lg" value={note} maxLength={500}
              onChange={(e) => setNote(e.target.value)} />
          </label>
          <div className="flex flex-wrap gap-3">
            <Button loading={busy === closing}
              onClick={() => run(closing, () => (closing === 'resolve' ? alertsApi.resolve(alert.id, note) : alertsApi.dismiss(alert.id, note)))}>
              {closing === 'resolve' ? 'Confirm resolved' : 'Confirm dismiss'}
            </Button>
            <Button variant="ghost" onClick={() => setClosing(null)}>Cancel</Button>
          </div>
        </div>
      ) : (
        (alert.actions.length > 0 || (alert.link && !compact)) && (
          <div className="flex flex-wrap gap-3">
            {alert.link && (
              <Link to={alert.link}
                className="inline-flex min-h-12 items-center rounded-xl border border-brand-200 bg-white px-5 py-3 text-lg font-semibold text-brand-700 hover:border-brand-500 hover:bg-brand-50">
                See details
              </Link>
            )}
            {can('acknowledge') && (
              <Button loading={busy === 'acknowledge'} onClick={() => run('acknowledge', () => alertsApi.acknowledge(alert.id))}>
                I’m handling it
              </Button>
            )}
            {can('resolve') && <Button variant="secondary" onClick={() => setClosing('resolve')}>Mark resolved</Button>}
            {can('dismiss') && <Button variant="ghost" onClick={() => setClosing('dismiss')}>Dismiss</Button>}
            {can('read') && (
              <Button variant="ghost" loading={busy === 'read'} onClick={() => run('read', () => alertsApi.read(alert.id))}>
                Mark as read
              </Button>
            )}
          </div>
        )
      )}
      <Alert>{error}</Alert>
    </li>
  );
}
