import { useQueries, useQuery } from '@tanstack/react-query';
import { Activity, Bell, CalendarClock, Cpu, Plus, UserPlus, Users } from 'lucide-react';
import { alertsApi } from '../../api/alerts';
import { devicesApi } from '../../api/devices';
import { medsApi } from '../../api/medications';
import { patientsApi } from '../../api/patients';
import { useAuth } from '../../auth/AuthContext';
import { LinkButton } from '../../components/Button';
import Card from '../../components/Card';
import PatientCard from '../../components/PatientCard';
import QueryState from '../../components/QueryState';
import { EmptyState, PageHeader, StatTile } from '../../components/ui';
import AlertsPanel from '../../components/medications/AlertsPanel';
import { doseSummaryText, summarizeDoses } from '../../components/medications/doseSummary';
import { REPORT_KIND, time12 } from '../../components/medications/medFormat';

const VERB = { taken: 'reported taken', skipped: 'skipped', acknowledged: 'reminder seen', snoozed: 'snoozed', triggered: 'reminder shown' };

/** Today's dose reports across patients, newest first (real dose events only). */
function RecentActivity({ rows }) {
  const items = rows
    .flatMap(({ patient, doses }) => doses
      .filter((d) => (d.last_report && d.last_report.type !== 'missed') || d.status === 'missed')
      .map((d) => ({ patient, d, at: d.last_report?.occurred_at || null })))
    .sort((a, b) => (b.at || '').localeCompare(a.at || ''))
    .slice(0, 6);
  return (
    <Card title="Today’s activity" icon={Activity} description="Latest dose updates from your patients today.">
      {items.length ? (
        <ul className="divide-y divide-slate-100">
          {items.map(({ patient, d, at }) => (
            <li key={d.id} className="flex flex-wrap items-baseline justify-between gap-2 py-3">
              <span className="text-base text-slate-800">
                <strong className="font-semibold">{patient.preferred_name || patient.full_name}</strong> · {d.medication_name || 'Medicine'} at {time12(d.local_time)}
                {' — '}
                {d.status === 'missed' ? <span className="font-semibold text-rose-800">missed</span> : VERB[d.last_report.type] || d.last_report.type}
                {d.last_report?.report_kind && d.status !== 'missed' && (
                  <span className="text-slate-600"> ({REPORT_KIND[d.last_report.report_kind] || d.last_report.report_kind})</span>
                )}
              </span>
              {at && <time dateTime={at} className="text-sm text-slate-600">{new Date(at).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })}</time>}
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-lg text-slate-700">No dose updates yet today.</p>
      )}
    </Card>
  );
}

function Overview({ patients }) {
  const managed = patients.filter((p) => p.my_access.can_manage);
  const doseQs = useQueries({
    queries: managed.map((p) => ({
      queryKey: ['doses', p.id, 'today'], queryFn: () => medsApi.doses(p.id), refetchInterval: 60_000,
    })),
  });
  const alerts = useQuery({ queryKey: ['alerts', 'summary'], queryFn: alertsApi.summary, refetchInterval: 60_000 });
  const devices = useQuery({ queryKey: ['devices'], queryFn: devicesApi.list, refetchInterval: 60_000 });

  const loaded = managed.map((p, i) => ({ patient: p, doses: doseQs[i]?.data?.doses })).filter((r) => Array.isArray(r.doses));
  const allLoaded = loaded.length === managed.length;
  const total = summarizeDoses(loaded.flatMap((r) => r.doses));
  const byPatient = Object.fromEntries(loaded.map((r) => [r.patient.id, summarizeDoses(r.doses)]));
  const paired = Array.isArray(devices.data) ? devices.data.filter((d) => d.status === 'paired') : null;
  const online = paired?.filter((d) => d.connection === 'online').length;
  const unread = alerts.data?.unread;
  const urgent = alerts.data?.urgent_active ?? 0;

  return (
    <>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatTile icon={Users} label="Patients" value={patients.length} to="/caretaker/patients"
          hint={managed.length === patients.length ? 'You manage all of them' : `${managed.length} managed by you`} />
        <StatTile icon={CalendarClock} label="Today’s doses" to="/caretaker/medicines"
          value={managed.length && loaded.length ? `${total.taken}/${total.total}` : managed.length ? null : 0}
          hint={!managed.length ? 'No patients yet' : !loaded.length ? (doseQs.some((q) => q.isError) ? 'Could not load' : 'Loading…')
            : `${doseSummaryText(total)}${allLoaded ? '' : ' (some patients could not be loaded)'}`} />
        <StatTile icon={Bell} label="Unread alerts" value={unread ?? null} to="/caretaker/alerts"
          tone={urgent ? 'danger' : unread ? 'warn' : 'brand'}
          hint={alerts.isError ? 'Could not load' : urgent ? `${urgent} urgent` : unread === 0 ? 'All caught up' : ''} />
        <StatTile icon={Cpu} label="Reminder devices" to="/caretaker/devices" tone="accent"
          value={paired ? (paired.length ? `${online}/${paired.length}` : '0') : null}
          hint={paired ? (paired.length ? 'online now (from last report)' : 'No device paired yet') : devices.isError ? 'Could not load' : 'Loading…'} />
      </div>

      <AlertsPanel />

      <section aria-labelledby="your-patients" className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 id="your-patients" className="text-2xl font-semibold text-slate-900">Your patients</h2>
        </div>
        <ul className="grid gap-4 md:grid-cols-2" aria-label="Your patients">
          {patients.map((p) => {
            const s = byPatient[p.id];
            return (
              <PatientCard key={p.id} patient={p} to={`/caretaker/patients/${p.id}`}>
                {s && (
                  <span className={`mt-2 inline-flex rounded-lg px-2.5 py-1 text-sm font-medium ${s.missed ? 'bg-rose-50 text-rose-800' : 'bg-brand-50 text-brand-800'}`}>
                    Today: {doseSummaryText(s)}
                  </span>
                )}
              </PatientCard>
            );
          })}
        </ul>
      </section>

      {managed.length > 0 && <RecentActivity rows={loaded} />}
    </>
  );
}

export default function CaretakerDashboard() {
  const { user } = useAuth();
  const query = useQuery({ queryKey: ['patients'], queryFn: patientsApi.list });

  return (
    <div className="space-y-6">
      <PageHeader
        title={`Welcome, ${user.name.split(' ')[0]}`}
        subtitle="Here is how your patients are doing today."
        actions={<LinkButton to="/caretaker/patients/new"><Plus className="h-5 w-5" aria-hidden="true" /> Add patient</LinkButton>}
      />
      <QueryState query={query} label="Loading patients…">
        {(patients) =>
          patients.length === 0 ? (
            <>
              <AlertsPanel />
              <EmptyState icon={UserPlus} title="No patients yet">
                Add your first patient to start building their care team.
              </EmptyState>
            </>
          ) : (
            <Overview patients={patients} />
          )
        }
      </QueryState>
    </div>
  );
}
