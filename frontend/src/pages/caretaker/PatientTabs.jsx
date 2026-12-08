import { useQuery } from '@tanstack/react-query';
import { History } from 'lucide-react';
import { useParams } from 'react-router-dom';
import { patientsApi } from '../../api/patients';
import Card from '../../components/Card';
import CareTeam from '../../components/CareTeam';
import QueryState from '../../components/QueryState';
import DoseHistory from '../../components/medications/DoseHistory';

/** Patient workspace › Dose history tab (caretaker or guardian with view_adherence). */
export function DoseHistoryTab() {
  const { patientId } = useParams();
  return (
    <Card title="Dose history" icon={History}
      description="What was reported for each dose. “Taken” is reported, not a verified confirmation.">
      <DoseHistory patientId={patientId} />
    </Card>
  );
}

/** Patient workspace › Care team tab (managing caretaker). */
export function CareTeamTab() {
  const { patientId } = useParams();
  const query = useQuery({ queryKey: ['patient', patientId], queryFn: () => patientsApi.get(patientId) });
  return (
    <QueryState query={query} label="Loading care team…">
      {(patient) => patient.my_access.can_manage
        ? <CareTeam patient={patient} />
        : <p className="text-lg text-slate-700">Only the managing caretaker can change the care team.</p>}
    </QueryState>
  );
}
