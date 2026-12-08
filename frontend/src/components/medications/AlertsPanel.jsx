import { useQuery, useQueryClient } from '@tanstack/react-query';
import { BellRing } from 'lucide-react';
import { Link } from 'react-router-dom';
import { alertsApi } from '../../api/alerts';
import { useAuth } from '../../auth/AuthContext';
import AlertCard from '../alerts/AlertCard';

/**
 * Dashboard summary of current alerts: urgent and unread ones first (at most 3),
 * with a link to the full alert centre. Renders nothing when there are no current alerts.
 */
export default function AlertsPanel() {
  const { user } = useAuth();
  const qc = useQueryClient();
  const query = useQuery({ queryKey: ['alerts', 'active'], queryFn: () => alertsApi.list('active'), refetchInterval: 60_000 });
  const rows = Array.isArray(query.data) ? query.data : [];
  if (!rows.length) return null;
  const urgent = rows.filter((a) => a.severity === 'urgent');
  const top = rows.filter((a) => a.severity === 'urgent' || !a.read).slice(0, 3);
  const refresh = () => qc.invalidateQueries({ queryKey: ['alerts'] });

  return (
    <section aria-label="Alerts"
      className={`rounded-2xl border border-l-4 bg-white p-5 ${urgent.length ? 'border-rose-200 border-l-rose-600' : 'border-amber-200 border-l-amber-500'}`}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="flex items-center gap-2 text-xl font-semibold text-slate-900">
          <BellRing className={`h-5 w-5 ${urgent.length ? 'text-rose-700' : 'text-amber-700'}`} aria-hidden="true" />
          {urgent.length ? `${urgent.length} urgent · ` : ''}Alerts ({rows.length})
        </h2>
        <Link to={`/${user.account_type}/alerts`}
          className="inline-flex min-h-12 items-center rounded-xl bg-brand-600 px-5 py-3 text-lg font-semibold text-white hover:bg-brand-700">
          Open all alerts
        </Link>
      </div>
      {top.length > 0 ? (
        <ul className="mt-3 space-y-3">
          {top.map((a) => <AlertCard key={a.id} alert={a} onChanged={refresh} compact />)}
        </ul>
      ) : (
        <p className="mt-2 text-lg text-slate-700">You have read all current alerts.</p>
      )}
    </section>
  );
}
