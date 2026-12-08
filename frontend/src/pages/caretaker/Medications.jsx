import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { medsApi } from '../../api/medications';
import { patientsApi } from '../../api/patients';
import Alert from '../../components/Alert';
import Button, { LinkButton } from '../../components/Button';
import { CalendarClock, History, Pill, ScanLine } from 'lucide-react';
import Card from '../../components/Card';
import QueryState from '../../components/QueryState';
import DoseHistory from '../../components/medications/DoseHistory';
import DoseList from '../../components/medications/DoseList';
import MedicationForm from '../../components/medications/MedicationForm';
import { MedicationItem } from '../../components/medications/MedicationList';
import ScheduleForm, { scheduleToForm } from '../../components/medications/ScheduleForm';
import { daysText, medToForm, time12 } from '../../components/medications/medFormat';

function ScheduleRow({ s, med, patient, onChanged }) {
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const canChange = med.status === 'active';

  async function save(data) {
    await medsApi.updateSchedule(patient.id, s.id, data);
    setEditing(false);
    onChanged('Schedule saved.');
  }
  async function toggle() {
    setBusy(true);
    setError('');
    try {
      await medsApi.updateSchedule(patient.id, s.id, { status: s.status === 'active' ? 'paused' : 'active' });
      onChanged(s.status === 'active' ? 'Schedule paused.' : 'Schedule resumed.');
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  if (editing) {
    return (
      <li className="rounded-xl border-2 border-brand-200 p-4">
        <ScheduleForm medication={med} timezone={patient.timezone} initial={scheduleToForm(s)}
          submitLabel="Save schedule" onSubmit={save} onCancel={() => setEditing(false)} />
      </li>
    );
  }
  return (
    <li className="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-slate-50 p-3">
      <span className="text-lg text-slate-800">
        <strong>{s.times.map(time12).join(', ')}</strong> · {daysText(s.days_of_week)}
        {s.status === 'paused' && <span className="ml-2 rounded-full bg-amber-100 px-2 py-0.5 text-sm font-semibold text-amber-900">Paused</span>}
      </span>
      {canChange && (
        <span className="flex flex-wrap gap-2">
          <Button variant="secondary" onClick={() => setEditing(true)}>Edit times</Button>
          <Button variant="ghost" onClick={toggle} loading={busy}>{s.status === 'active' ? 'Pause' : 'Resume'}</Button>
        </span>
      )}
      {error && <div className="w-full"><Alert>{error}</Alert></div>}
    </li>
  );
}

function ManagedMedication({ med, patient, onChanged }) {
  const [mode, setMode] = useState(null); // edit | schedule | discontinue
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const active = med.status === 'active';

  async function discontinue() {
    setBusy(true);
    setError('');
    try {
      await medsApi.discontinue(patient.id, med.id, reason.trim());
      setMode(null);
      onChanged(`${med.name} was discontinued. Its dose history is kept.`);
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  }

  const actions = active && !mode && (
    <>
      <Button variant="secondary" onClick={() => setMode('schedule')}>+ Add times</Button>
      <Button variant="secondary" onClick={() => setMode('edit')}>Edit</Button>
      <Button variant="ghost" onClick={() => setMode('discontinue')}>Discontinue</Button>
    </>
  );

  if (mode === 'edit') {
    return (
      <li className="rounded-2xl border-2 border-brand-200 bg-white p-5">
        <h3 className="mb-4 text-xl font-semibold">Edit {med.name}</h3>
        <MedicationForm
          initial={medToForm(med)}
          submitLabel="Save medicine"
          onCancel={() => setMode(null)}
          onSubmit={async (data) => {
            await medsApi.update(patient.id, med.id, data);
            setMode(null);
            onChanged('Medicine saved.');
          }}
        />
      </li>
    );
  }

  return (
    <MedicationItem med={med} hideSchedules actions={actions}>
      {med.schedules.length > 0 && (
        <ul className="mt-4 space-y-2" aria-label={`Schedules for ${med.name}`}>
          {med.schedules.map((s) => <ScheduleRow key={s.id} s={s} med={med} patient={patient} onChanged={onChanged} />)}
        </ul>
      )}
      {active && med.schedules.length === 0 && mode !== 'schedule' && (
        <p className="mt-3 text-base text-amber-800">No times set yet — add times so doses can be tracked.</p>
      )}
      {mode === 'schedule' && (
        <div className="mt-4 rounded-xl border-2 border-brand-200 p-4">
          <ScheduleForm
            medication={med}
            timezone={patient.timezone}
            submitLabel="Save times"
            onCancel={() => setMode(null)}
            onSubmit={async (data) => {
              await medsApi.createSchedule(patient.id, { ...data, medication_id: med.id });
              setMode(null);
              onChanged('Times added.');
            }}
          />
        </div>
      )}
      {mode === 'discontinue' && (
        <div className="mt-4 space-y-3 rounded-xl border-2 border-red-200 bg-red-50 p-4" role="group" aria-label="Discontinue medicine">
          <p className="text-lg text-slate-900">
            Stop tracking <strong>{med.name}</strong>? Future reminders stop. Past doses stay in the history. This cannot be undone.
          </p>
          <label className="block text-base font-semibold text-slate-800" htmlFor={`reason-${med.id}`}>Reason (optional)</label>
          <input id={`reason-${med.id}`} value={reason} maxLength={300} onChange={(e) => setReason(e.target.value)}
            className="block min-h-12 w-full rounded-xl border-2 border-slate-300 bg-white px-4 py-3 text-lg" />
          <Alert>{error}</Alert>
          <div className="flex flex-wrap gap-3">
            <Button onClick={discontinue} loading={busy}>Yes, discontinue</Button>
            <Button variant="secondary" onClick={() => setMode(null)} disabled={busy}>Cancel</Button>
          </div>
        </div>
      )}
    </MedicationItem>
  );
}

export default function Medications() {
  const { patientId } = useParams();
  const qc = useQueryClient();
  const [adding, setAdding] = useState(false);
  const [notice, setNotice] = useState('');
  const patientQ = useQuery({ queryKey: ['patient', patientId], queryFn: () => patientsApi.get(patientId) });
  const medsQ = useQuery({ queryKey: ['meds', patientId], queryFn: () => medsApi.list(patientId) });
  const todayQ = useQuery({ queryKey: ['doses', patientId, 'today'], queryFn: () => medsApi.doses(patientId) });

  async function refresh(message) {
    setNotice(message || '');
    await Promise.all([
      qc.invalidateQueries({ queryKey: ['meds', patientId] }),
      qc.invalidateQueries({ queryKey: ['doses', patientId] }),
      qc.invalidateQueries({ queryKey: ['alerts'] }),
    ]);
  }

  async function record(dose, type) {
    await medsApi.recordEvent(patientId, dose.id, type);
    await refresh(type === 'taken' ? 'Recorded as taken (caretaker-reported).' : `Recorded as ${type}.`);
  }

  return (
    <div className="space-y-6">
      <QueryState query={patientQ} label="Loading patient…">
        {(patient) => (
          <>
            <div className="flex flex-wrap items-end justify-between gap-4">
              <div>
                <h2 className="text-2xl font-bold text-slate-900">Medicines &amp; schedules</h2>
                <p className="mt-1 text-base text-slate-600">Times are in the patient’s time zone ({patient.timezone}).</p>
              </div>
            </div>
            {notice && <Alert kind="success">{notice}</Alert>}
            {!patient.my_access.can_manage && <Alert kind="info">You can view these medicines but not change them.</Alert>}

            <Card title="Today" icon={CalendarClock}>
              <QueryState query={todayQ} label="Loading today’s doses…">
                {(data) => (
                  <DoseList doses={data.doses} onAction={record} emptyText="No doses scheduled for today." />
                )}
              </QueryState>
              <p className="mt-3 text-sm text-slate-600">
                “Taken” records what you or the patient reported. It is not a confirmation that the medicine was swallowed.
              </p>
            </Card>

            <Card
              title="Medicines"
              icon={Pill}
              actions={patient.my_access.can_manage && !adding && (
                <span className="flex flex-wrap gap-2">
                  <Button onClick={() => { setAdding(true); setNotice(''); }}>+ Add medicine</Button>
                  <LinkButton variant="secondary" to={`/caretaker/patients/${patientId}/prescriptions`}>
                    <ScanLine className="h-5 w-5" aria-hidden="true" /> Add from prescription photo
                  </LinkButton>
                </span>
              )}
            >
              {adding && (
                <div className="mb-6 rounded-2xl border-2 border-brand-200 p-5">
                  <MedicationForm
                    submitLabel="Save medicine"
                    onCancel={() => setAdding(false)}
                    onSubmit={async (data) => {
                      await medsApi.create(patientId, data);
                      setAdding(false);
                      await refresh(`${data.name} added. Now add the times it should be taken.`);
                    }}
                  />
                </div>
              )}
              <QueryState query={medsQ} label="Loading medicines…">
                {(meds) => {
                  const active = meds.filter((m) => m.status === 'active');
                  const stopped = meds.filter((m) => m.status === 'discontinued');
                  return (
                    <div className="space-y-6">
                      {active.length ? (
                        <ul className="space-y-4" aria-label="Current medicines">
                          {active.map((m) => <ManagedMedication key={m.id} med={m} patient={patient} onChanged={refresh} />)}
                        </ul>
                      ) : (
                        <p className="text-lg text-slate-700">No current medicines.</p>
                      )}
                      {stopped.length > 0 && (
                        <section>
                          <h3 className="mb-3 text-xl font-semibold text-slate-900">Discontinued</h3>
                          <ul className="space-y-4" aria-label="Discontinued medicines">
                            {stopped.map((m) => <MedicationItem key={m.id} med={m} />)}
                          </ul>
                        </section>
                      )}
                    </div>
                  );
                }}
              </QueryState>
            </Card>

            <Card title="Recent dose history" icon={History}
              actions={<Link to={`/caretaker/patients/${patientId}/doses`} className="text-base font-semibold text-brand-700 hover:underline">Open dose history</Link>}>
              <DoseHistory patientId={patientId} />
            </Card>
          </>
        )}
      </QueryState>
    </div>
  );
}
