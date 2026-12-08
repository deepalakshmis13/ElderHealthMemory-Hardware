import { useQuery } from '@tanstack/react-query';
import { Plus, UserPlus, Users } from 'lucide-react';
import { patientsApi } from '../../api/patients';
import { LinkButton } from '../../components/Button';
import PatientCard from '../../components/PatientCard';
import QueryState from '../../components/QueryState';
import { EmptyState, PageHeader } from '../../components/ui';

/** Care management › Patients. */
export default function Patients() {
  const query = useQuery({ queryKey: ['patients'], queryFn: patientsApi.list });
  return (
    <div className="space-y-6">
      <PageHeader icon={Users} title="Patients" subtitle="Everyone whose care you manage or share."
        actions={<LinkButton to="/caretaker/patients/new"><Plus className="h-5 w-5" aria-hidden="true" /> Add patient</LinkButton>} />
      <QueryState query={query} label="Loading patients…">
        {(patients) => patients.length ? (
          <ul className="grid gap-4 md:grid-cols-2" aria-label="Patients">
            {patients.map((p) => <PatientCard key={p.id} patient={p} to={`/caretaker/patients/${p.id}`} />)}
          </ul>
        ) : (
          <EmptyState icon={UserPlus} title="No patients yet">Add your first patient to start building their care team.</EmptyState>
        )}
      </QueryState>
    </div>
  );
}
