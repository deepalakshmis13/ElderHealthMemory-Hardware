import { useQueries, useQuery } from '@tanstack/react-query';
import { HeartPulse, Pill, Users } from 'lucide-react';
import { medsApi } from '../../api/medications';
import { patientsApi } from '../../api/patients';
import { MOODS, wellbeingApi } from '../../api/wellbeing';
import { useAuth } from '../../auth/AuthContext';
import InvitationsInbox from '../../components/InvitationsInbox';
import PatientCard from '../../components/PatientCard';
import QueryState from '../../components/QueryState';
import { formatDate } from '../../components/format';
import { EmptyState, PageHeader } from '../../components/ui';
import AlertsPanel from '../../components/medications/AlertsPanel';
import { doseSummaryText, summarizeDoses } from '../../components/medications/doseSummary';

/** One line per permitted update; nothing is requested the guardian is not allowed to see. */
function Updates({ patient, doses, wellbeing }) {
  const perms = patient.my_access.permissions;
  const s = doses?.data ? summarizeDoses(doses.data.doses) : null;
  const w = wellbeing?.data;
  return (
    <span className="mt-2 block space-y-1">
      {perms.view_adherence && (
        <span className="flex items-center gap-2 text-sm text-slate-700">
          <Pill className="h-4 w-4 text-brand-600" aria-hidden="true" />
          {s ? `Today: ${doseSummaryText(s)}` : doses?.isError ? 'Today’s doses could not be loaded' : 'Loading today’s doses…'}
        </span>
      )}
      {perms.view_mood && (
        <span className="flex items-center gap-2 text-sm text-slate-700">
          <HeartPulse className="h-4 w-4 text-accent-600" aria-hidden="true" />
          {w ? (w.last_checkin_date
            ? `Last mood check-in ${formatDate(w.last_checkin_date)}${w.average_7d ? ` · 7-day average: ${MOODS[Math.round(w.average_7d) - 1].label.toLowerCase()}` : ''}`
            : 'No mood check-ins yet') : wellbeing?.isError ? 'Wellbeing could not be loaded' : 'Loading wellbeing…'}
        </span>
      )}
    </span>
  );
}

function LinkedPatients({ patients }) {
  const doseQs = useQueries({
    queries: patients.map((p) => ({
      queryKey: ['doses', p.id, 'today'], queryFn: () => medsApi.doses(p.id), enabled: !!p.my_access.permissions.view_adherence,
    })),
  });
  const wellQs = useQueries({
    queries: patients.map((p) => ({
      queryKey: ['wellbeing', p.id, 'overview'], queryFn: () => wellbeingApi.overview(p.id), enabled: !!p.my_access.permissions.view_mood,
    })),
  });
  return (
    <ul className="grid gap-4 md:grid-cols-2" aria-label="Linked patients">
      {patients.map((p, i) => (
        <PatientCard key={p.id} patient={p} to={`/guardian/patients/${p.id}`}>
          <Updates patient={p} doses={doseQs[i]} wellbeing={wellQs[i]} />
        </PatientCard>
      ))}
    </ul>
  );
}

export default function GuardianDashboard() {
  const { user } = useAuth();
  const query = useQuery({ queryKey: ['patients'], queryFn: patientsApi.list });

  return (
    <div className="space-y-6">
      <PageHeader title={`Welcome, ${user.name.split(' ')[0]}`} subtitle="Updates about the family members whose care team you belong to." />
      <InvitationsInbox />
      <AlertsPanel />
      <QueryState query={query} label="Loading…">
        {(patients) =>
          patients.length === 0 ? (
            <EmptyState icon={Users} title="Not linked to a family member yet">
              When a caretaker invites you to a patient’s care team, the invitation will appear here.
            </EmptyState>
          ) : (
            <section aria-labelledby="linked-heading" className="space-y-3">
              <h2 id="linked-heading" className="text-2xl font-semibold text-slate-900">Your family</h2>
              <LinkedPatients patients={patients} />
            </section>
          )
        }
      </QueryState>
    </div>
  );
}
