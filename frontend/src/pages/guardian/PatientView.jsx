import { useQuery } from '@tanstack/react-query';
import { CalendarClock, HeartPulse, History, KeyRound, Mic, Pill, UserRound } from 'lucide-react';
import { Link, useParams } from 'react-router-dom';
import { medsApi } from '../../api/medications';
import { patientsApi } from '../../api/patients';
import { LinkButton } from '../../components/Button';
import Card from '../../components/Card';
import { PERMISSION_LABELS } from '../../components/format';
import PatientProfile from '../../components/PatientProfile';
import QueryState from '../../components/QueryState';
import DoseHistory from '../../components/medications/DoseHistory';
import DoseList from '../../components/medications/DoseList';
import MedicationList from '../../components/medications/MedicationList';

function GuardianToday({ patientId }) {
  const query = useQuery({ queryKey: ['doses', patientId, 'today'], queryFn: () => medsApi.doses(patientId) });
  return (
    <Card title="Today’s doses" icon={CalendarClock}>
      <QueryState query={query} label="Loading…">
        {(data) => <DoseList doses={data.doses} emptyText="No doses scheduled for today." />}
      </QueryState>
      <p className="mt-3 text-sm text-slate-600">“Taken” is what the patient or caretaker reported, not a verified confirmation.</p>
    </Card>
  );
}

function usePatient() {
  const { patientId } = useParams();
  const query = useQuery({ queryKey: ['patient', patientId], queryFn: () => patientsApi.get(patientId) });
  return { patientId, query };
}

/** Guardian workspace › Overview. Read-only; what is shown depends on the permissions the
 * caretaker granted (the backend enforces the same rules). */
export default function GuardianPatientView() {
  const { patientId, query } = usePatient();

  return (
    <QueryState query={query} label="Loading…">
      {(patient) => {
        const perms = patient.my_access.permissions;
        const granted = Object.entries(perms).filter(([k, v]) => v && PERMISSION_LABELS[k]);
        return (
          <div className="space-y-6">
            {(perms.record_voice || perms.view_mood || perms.view_journal) && (
              <div className="grid gap-4 md:grid-cols-2">
                {perms.record_voice && (
                  <Card title="Voice reminders" icon={Mic}>
                    <p className="text-lg text-slate-700">Record a short message that plays on the reminder device at medicine time.</p>
                    <LinkButton className="mt-4" to={`/guardian/patients/${patientId}/voice`}>Record a voice message</LinkButton>
                  </Card>
                )}
                {(perms.view_mood || perms.view_journal) && (
                  <Card title="Wellbeing" icon={HeartPulse}>
                    <p className="text-lg text-slate-700">
                      {perms.view_mood ? 'Mood check-ins over the last two weeks' : 'Journal entries'}
                      {perms.view_mood && perms.view_journal ? ' and journal entries shared with you.' : '.'}
                    </p>
                    <LinkButton className="mt-4" to={`/guardian/patients/${patientId}/wellbeing`}>See wellbeing</LinkButton>
                  </Card>
                )}
              </div>
            )}
            {perms.view_adherence && <GuardianToday patientId={patientId} />}
            {(perms.view_medications || perms.view_adherence) && (
              <p className="text-lg">
                <Link to={`/guardian/patients/${patientId}/medicines`} className="font-semibold text-brand-700 hover:underline">
                  See all medicines and dose history
                </Link>
              </p>
            )}
            <Card title="Profile" icon={UserRound}>
              <PatientProfile patient={patient} />
            </Card>
            <Card title="Your access" icon={KeyRound}>
              {granted.length ? (
                <ul className="list-disc space-y-1 pl-6 text-lg text-slate-800">
                  {granted.map(([k]) => (
                    <li key={k}>{PERMISSION_LABELS[k]}</li>
                  ))}
                </ul>
              ) : (
                <p className="text-lg text-slate-700">You can view this profile.</p>
              )}
              <p className="mt-3 text-base text-slate-600">
                You can view but not change medicines or doses. The caretaker can change your access.
              </p>
            </Card>
          </div>
        );
      }}
    </QueryState>
  );
}

/** Guardian workspace › Medicines & adherence (view_medications / view_adherence). */
export function GuardianMedicines() {
  const { patientId, query } = usePatient();
  return (
    <QueryState query={query} label="Loading…">
      {(patient) => {
        const perms = patient.my_access.permissions;
        if (!perms.view_medications && !perms.view_adherence) {
          return <p className="text-lg text-slate-700">The caretaker has not shared medicines with you. They can change your access.</p>;
        }
        return (
          <div className="space-y-6">
            {perms.view_adherence && <GuardianToday patientId={patientId} />}
            {perms.view_medications && <MedicineList patientId={patientId} />}
            {perms.view_adherence && (
              <Card title="Dose history" icon={History}>
                <DoseHistory patientId={patientId} />
              </Card>
            )}
          </div>
        );
      }}
    </QueryState>
  );
}

function MedicineList({ patientId }) {
  const query = useQuery({ queryKey: ['meds', patientId], queryFn: () => medsApi.list(patientId) });
  return (
    <Card title="Medicines" icon={Pill}>
      <QueryState query={query} label="Loading medicines…">
        {(meds) => <MedicationList meds={meds} />}
      </QueryState>
    </Card>
  );
}
