import { useQueryClient } from '@tanstack/react-query';
import { UserPlus } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { PageHeader } from '../../components/ui';
import { patientsApi } from '../../api/patients';
import Card from '../../components/Card';
import PatientForm from '../../components/PatientForm';

export default function NewPatient() {
  const navigate = useNavigate();
  const qc = useQueryClient();

  async function create(payload) {
    const patient = await patientsApi.create(payload);
    qc.invalidateQueries({ queryKey: ['patients'] });
    navigate(`/caretaker/patients/${patient.id}`, { replace: true });
  }

  return (
    <div className="space-y-6">
      <PageHeader icon={UserPlus} title="Add a patient" crumbs={[{ label: 'Patients', to: '/caretaker/patients' }, { label: 'Add a patient' }]} />
      <Card>
        <PatientForm submitLabel="Save patient" onSubmit={create} onCancel={() => navigate('/caretaker')} />
      </Card>
    </div>
  );
}
