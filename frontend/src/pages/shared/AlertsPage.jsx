import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { alertsApi } from '../../api/alerts';
import { useAuth } from '../../auth/AuthContext';
import Alert from '../../components/Alert';
import Button from '../../components/Button';
import QueryState from '../../components/QueryState';
import { EmptyState, PageHeader } from '../../components/ui';
import { Bell, BellOff, CheckCheck } from 'lucide-react';
import AlertCard from '../../components/alerts/AlertCard';

const TABS = [
  { id: 'active', label: 'Current' },
  { id: 'closed', label: 'Resolved and dismissed' },
];

/** Caretaker and guardian alert centre. The server decides what each user sees and may do. */
export default function AlertsPage() {
  const { user } = useAuth();
  const qc = useQueryClient();
  const [tab, setTab] = useState('active');
  const [error, setError] = useState('');
  const query = useQuery({ queryKey: ['alerts', tab], queryFn: () => alertsApi.list(tab), refetchInterval: 60_000 });
  const refresh = () => qc.invalidateQueries({ queryKey: ['alerts'] });
  const unread = (query.data || []).filter((a) => !a.read).length;

  async function readAll() {
    setError('');
    try {
      await alertsApi.readAll();
      await refresh();
    } catch (e) {
      setError(e.message);
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader
        icon={Bell}
        title="Alerts"
        subtitle={user.account_type === 'caretaker'
          ? 'Everything that may need your attention, most urgent first.'
          : 'Updates the caretaker has allowed you to receive. The caretaker handles and closes alerts.'}
        actions={tab === 'active' && unread > 0 && (
          <Button variant="secondary" onClick={readAll}><CheckCheck className="h-5 w-5" aria-hidden="true" /> Mark all as read</Button>
        )}
      />
      <div role="tablist" aria-label="Which alerts" className="flex flex-wrap gap-2">
        {TABS.map((t) => (
          <button key={t.id} type="button" role="tab" aria-selected={tab === t.id} onClick={() => setTab(t.id)}
            className={`min-h-12 rounded-xl px-5 py-2 text-base font-semibold transition ${tab === t.id ? 'bg-brand-600 text-white' : 'border border-slate-200 bg-white text-slate-700 hover:border-brand-400'}`}>
            {t.label}
          </button>
        ))}
      </div>
      <Alert>{error}</Alert>
      <QueryState query={query} label="Loading alerts…">
        {(rows) => rows.length === 0 ? (
          <EmptyState icon={BellOff} title={tab === 'active' ? 'No current alerts. All is well.' : 'Nothing resolved or dismissed yet.'} />
        ) : (
          <ul className="space-y-4" aria-live="polite" aria-label={tab === 'active' ? 'Current alerts' : 'Resolved and dismissed alerts'}>
            {rows.map((a) => <AlertCard key={a.id} alert={a} onChanged={refresh} />)}
          </ul>
        )}
      </QueryState>
      <p className="text-base text-slate-600">
        Alerts appear in this app only. Nothing is sent by email, SMS or phone notification yet.
      </p>
    </div>
  );
}
