import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Bell, CalendarClock, Cpu, UserRound } from 'lucide-react';
import { useState } from 'react';
import { useParams } from 'react-router-dom';
import { alertsApi } from '../../api/alerts';
import { devicesApi } from '../../api/devices';
import { medsApi } from '../../api/medications';
import { patientsApi } from '../../api/patients';
import Alert from '../../components/Alert';
import Button from '../../components/Button';
import Card from '../../components/Card';
import PatientForm, { patientToForm } from '../../components/PatientForm';
import PatientProfile from '../../components/PatientProfile';
import QueryState from '../../components/QueryState';
import { StatTile } from '../../components/ui';
import { doseSummaryText, nextPendingDose, summarizeDoses } from '../../components/medications/doseSummary';
import { time12 } from '../../components/medications/medFormat';

/** At-a-glance figures from real API data; a tile shows "–" if its data could not be loaded. */
function Glance({ patient }) {
  const pid = patient.id;
  const manage = patient.my_access.can_manage;
  const doses = useQuery({ queryKey: ['doses', pid, 'today'], queryFn: () => medsApi.doses(pid) });
  const devices = useQuery({ queryKey: ['devices', pid], queryFn: () => devicesApi.forPatient(pid), enabled: manage });
  const alerts = useQuery({ queryKey: ['alerts', 'active', pid], queryFn: () => alertsApi.list('active', pid), enabled: manage });

  const list = doses.data?.doses;
  const s = list ? summarizeDoses(list) : null;
  const next = list ? nextPendingDose(list) : null;
  const paired = Array.isArray(devices.data) ? devices.data.filter((d) => d.status === 'paired') : null;
  const online = paired ? paired.filter((d) => d.connection === 'online').length : null;
  const active = Array.isArray(alerts.data) ? alerts.data : null;
  const base = `/caretaker/patients/${pid}`;

  return (
    <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <StatTile icon={CalendarClock} label="Today’s doses" to={`${base}/medications`}
        value={s ? `${s.taken}/${s.total}` : null} hint={s ? doseSummaryText(s) : doses.isError ? 'Could not load' : 'Loading…'} />
      <StatTile icon={CalendarClock} tone="accent" label="Next dose" to={`${base}/medications`}
        value={next ? time12(next.local_time) : s ? 'None' : null}
        hint={next ? next.medication_name : s ? 'Nothing else due today' : ''} />
      {manage && (
        <StatTile icon={Cpu} label="Reminder devices" to={`${base}/devices`}
          value={paired ? (paired.length ? `${online}/${paired.length}` : '0') : null}
          hint={paired ? (paired.length ? 'online now' : 'No device paired') : devices.isError ? 'Could not load' : 'Loading…'} />
      )}
      {manage && (
        <StatTile icon={Bell} tone={active?.some((a) => a.severity === 'urgent') ? 'danger' : active?.length ? 'warn' : 'brand'}
          label="Current alerts" to="/caretaker/alerts" value={active ? active.length : null}
          hint={active ? (active.length ? 'Open the alert centre' : 'Nothing needs attention') : alerts.isError ? 'Could not load' : 'Loading…'} />
      )}
    </div>
  );
}

/** Patient workspace: Overview tab (profile and summary). */
export default function PatientDetail() {
  const { patientId } = useParams();
  const qc = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [saved, setSaved] = useState(false);
  const query = useQuery({ queryKey: ['patient', patientId], queryFn: () => patientsApi.get(patientId) });

  async function save(payload) {
    const updated = await patientsApi.update(patientId, payload);
    qc.setQueryData(['patient', patientId], updated);
    qc.invalidateQueries({ queryKey: ['patients'] });
    setEditing(false);
    setSaved(true);
  }

  return (
    <QueryState query={query} label="Loading patient…">
      {(patient) => (
        <div className="space-y-6">
          <Glance patient={patient} />
          {saved && <Alert kind="success">Profile saved.</Alert>}
          <Card
            title="Profile"
            icon={UserRound}
            actions={
              patient.my_access.can_manage && !editing && (
                <Button variant="secondary" onClick={() => { setEditing(true); setSaved(false); }}>
                  Edit profile
                </Button>
              )
            }
          >
            {editing ? (
              <PatientForm
                initial={patientToForm(patient)}
                submitLabel="Save changes"
                onSubmit={save}
                onCancel={() => setEditing(false)}
              />
            ) : (
              <PatientProfile patient={patient} />
            )}
          </Card>
        </div>
      )}
    </QueryState>
  );
}
