import { useQuery } from '@tanstack/react-query';
import { UserPlus } from 'lucide-react';
import { patientsApi } from '../../api/patients';
import { useAuth } from '../../auth/AuthContext';
import { LinkButton } from '../../components/Button';
import PatientCard from '../../components/PatientCard';
import QueryState from '../../components/QueryState';
import { EmptyState, PageHeader } from '../../components/ui';

/**
 * Sidebar landing page for a per-patient feature (medicines, wellbeing, voice...):
 * pick a patient, then continue to `/{role}/patients/:id/{path}`. `allowed(patient)`
 * filters to patients the user has permission for; the backend still enforces access.
 */
export default function PatientHub({ title, subtitle, icon, path, allowed = () => true, noneText }) {
  const { user } = useAuth();
  const role = user.account_type;
  const query = useQuery({ queryKey: ['patients'], queryFn: patientsApi.list });

  return (
    <div className="space-y-6">
      <PageHeader icon={icon} title={title} subtitle={subtitle} />
      <QueryState query={query} label="Loading patients…">
        {(patients) => {
          const list = patients.filter(allowed);
          if (!patients.length) {
            return role === 'caretaker' ? (
              <EmptyState icon={UserPlus} title="No patients yet"
                action={<LinkButton to="/caretaker/patients/new">Add patient</LinkButton>}>
                Add a patient first.
              </EmptyState>
            ) : (
              <EmptyState icon={UserPlus} title="Not linked to a family member yet">
                When a caretaker invites you to a patient’s care team, the invitation will appear on your home page.
              </EmptyState>
            );
          }
          if (!list.length) return <EmptyState icon={icon} title="Nothing to show">{noneText}</EmptyState>;
          return (
            <>
              <p className="text-lg text-slate-700">Choose a patient.</p>
              <ul className="grid gap-4 md:grid-cols-2" aria-label="Choose a patient">
                {list.map((p) => (
                  <PatientCard key={p.id} patient={p} to={`/${role}/patients/${p.id}${path ? `/${path}` : ''}`} />
                ))}
              </ul>
            </>
          );
        }}
      </QueryState>
    </div>
  );
}
