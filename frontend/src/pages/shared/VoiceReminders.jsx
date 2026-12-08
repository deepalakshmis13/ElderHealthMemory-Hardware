import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { Play } from 'lucide-react';
import { useParams } from 'react-router-dom';
import { medsApi } from '../../api/medications';
import { patientsApi } from '../../api/patients';
import { voiceApi } from '../../api/voice';
import Alert from '../../components/Alert';
import Button from '../../components/Button';
import Card from '../../components/Card';
import QueryState from '../../components/QueryState';
import { daysText, time12 } from '../../components/medications/medFormat';
import VoiceRecorder from '../../components/voice/VoiceRecorder';

const STATUS = {
  pending_approval: ['Waiting for approval', 'bg-amber-100 text-amber-900'],
  approved: ['Approved', 'bg-green-100 text-green-900'],
  rejected: ['Not approved', 'bg-red-100 text-red-900'],
};

function PlayButton({ pid, rec }) {
  const [url, setUrl] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  async function load() {
    setBusy(true);
    try {
      setUrl(URL.createObjectURL(await voiceApi.audio(pid, rec.id)));
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }
  if (url) return <audio controls autoPlay src={url} aria-label={`Play ${rec.title}`} />;
  return (
    <>
      <Button variant="secondary" onClick={load} loading={busy}><Play className="h-5 w-5" aria-hidden="true" /> Listen</Button>
      {error && <span className="text-red-700">{error}</span>}
    </>
  );
}

function Recording({ pid, rec, manage, onChanged }) {
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState('');
  const [label, cls] = STATUS[rec.status] || [rec.status, 'bg-slate-100'];

  async function act(name, fn, message) {
    setBusy(name);
    setError('');
    try {
      await fn();
      await onChanged(message);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy('');
    }
  }

  return (
    <li className="space-y-3 rounded-2xl border border-slate-200 p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="text-xl font-semibold text-slate-900">{rec.title}</p>
          <p className="text-base text-slate-600">
            {rec.created_by_me ? 'Recorded by you' : `Recorded by ${rec.created_by_name || rec.creator_role}`} ·{' '}
            {rec.duration_s.toFixed(1)} s
          </p>
          <p className="mt-1 flex flex-wrap gap-2 text-sm font-semibold">
            <span className={`rounded-full px-3 py-0.5 ${cls}`}>{label}</span>
            {rec.is_default && <span className="rounded-full bg-brand-100 px-3 py-0.5 text-brand-900">Default message</span>}
            {rec.status === 'approved' && (
              <span className={`rounded-full px-3 py-0.5 ${rec.on_device ? 'bg-green-100 text-green-900' : 'bg-slate-100 text-slate-700'}`}>
                {rec.on_device ? 'On the device ✓' : 'Not on the device yet'}
              </span>
            )}
          </p>
          {rec.reject_reason && <p className="mt-1 text-base text-red-800">Reason: {rec.reject_reason}</p>}
        </div>
        <div className="flex flex-wrap gap-2">
          <PlayButton pid={pid} rec={rec} />
          {manage && rec.status === 'pending_approval' && (
            <>
              <Button onClick={() => act('approve', () => voiceApi.approve(pid, rec.id), `“${rec.title}” approved.`)}
                loading={busy === 'approve'}>Approve</Button>
              <Button variant="secondary" onClick={() => setRejecting(true)}>Reject</Button>
            </>
          )}
          {manage && rec.status === 'approved' && !rec.is_default && (
            <Button variant="secondary" loading={busy === 'default'}
              onClick={() => act('default', () => voiceApi.setDefault(pid, rec.id), `“${rec.title}” is now the default message.`)}>
              Make default
            </Button>
          )}
          {(manage || rec.created_by_me) && (
            <Button variant="ghost" loading={busy === 'delete'}
              onClick={() => window.confirm(`Delete “${rec.title}”? It is removed from the device on its next sync.`) &&
                act('delete', () => voiceApi.remove(pid, rec.id), 'Message deleted.')}>
              Delete
            </Button>
          )}
        </div>
      </div>
      {rejecting && (
        <div className="space-y-3 rounded-xl bg-red-50 p-3">
          <label htmlFor={`reason-${rec.id}`} className="block text-base font-semibold">Reason (optional, shown to the guardian)</label>
          <input id={`reason-${rec.id}`} value={reason} maxLength={300} onChange={(e) => setReason(e.target.value)}
            className="block min-h-12 w-full rounded-xl border-2 border-slate-300 bg-white px-4 py-3 text-lg" />
          <div className="flex gap-2">
            <Button loading={busy === 'reject'}
              onClick={() => act('reject', () => voiceApi.reject(pid, rec.id, reason.trim()), 'Message not approved.')}>
              Confirm reject
            </Button>
            <Button variant="ghost" onClick={() => setRejecting(false)}>Cancel</Button>
          </div>
        </div>
      )}
      <Alert>{error}</Alert>
    </li>
  );
}

function Assignments({ pid, recordings, onChanged }) {
  const schedQ = useQuery({ queryKey: ['schedules', pid], queryFn: () => medsApi.schedules(pid) });
  const [error, setError] = useState('');
  const approved = recordings.filter((r) => r.status === 'approved');
  const def = approved.find((r) => r.is_default);

  async function assign(sid, value) {
    setError('');
    try {
      await voiceApi.assign(pid, sid, value || null);
      await onChanged('Reminder message saved. The device downloads it on its next sync.');
    } catch (err) {
      setError(err.message);
    }
  }

  return (
    <QueryState query={schedQ} label="Loading medicine times…">
      {(schedules) => {
        const active = schedules.filter((s) => s.status === 'active' && s.medication_status === 'active');
        if (!active.length) return <p className="text-lg text-slate-700">No active medicine times yet.</p>;
        return (
          <div className="space-y-3">
            <p className="text-base text-slate-700">
              At reminder time the device plays: the message chosen here → otherwise the default message
              {def ? ` (“${def.title}”)` : ' (none set)'} → otherwise its built-in message.
            </p>
            <ul className="space-y-2">
              {active.map((s) => (
                <li key={s.id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-slate-50 p-3">
                  <span className="text-lg"><strong>{s.medication_name}</strong> · {s.times.map(time12).join(', ')} · {daysText(s.days_of_week)}</span>
                  <select aria-label={`Message for ${s.medication_name}`} value={s.voice_recording_id || ''}
                    onChange={(e) => assign(s.id, e.target.value)}
                    className="min-h-12 rounded-xl border-2 border-slate-300 bg-white px-3 text-lg">
                    <option value="">Default message</option>
                    {approved.map((r) => <option key={r.id} value={r.id}>{r.title}</option>)}
                  </select>
                </li>
              ))}
            </ul>
            <Alert>{error}</Alert>
          </div>
        );
      }}
    </QueryState>
  );
}

/** Caretaker and guardian page: record, approve, assign family voice reminder messages. */
export default function VoiceReminders() {
  const { patientId } = useParams();
  const qc = useQueryClient();
  const [notice, setNotice] = useState('');
  const patientQ = useQuery({ queryKey: ['patient', patientId], queryFn: () => patientsApi.get(patientId) });

  return (
    <div className="space-y-6">
      <QueryState query={patientQ} label="Loading patient…">
        {(patient) => {
          const manage = patient.my_access.can_manage;
          const canRecord = manage || patient.my_access.permissions.record_voice;
          if (!canRecord) return <Alert kind="info">You do not have permission to record voice reminders for this patient.</Alert>;
          return (
            <Inner pid={patientId} patient={patient} manage={manage} notice={notice}
              onChanged={async (msg) => {
                setNotice(msg || '');
                await Promise.all([
                  qc.invalidateQueries({ queryKey: ['voice', patientId] }),
                  qc.invalidateQueries({ queryKey: ['schedules', patientId] }),
                ]);
              }} />
          );
        }}
      </QueryState>
    </div>
  );
}

function Inner({ pid, patient, manage, notice, onChanged }) {
  const listQ = useQuery({ queryKey: ['voice', pid], queryFn: () => voiceApi.list(pid) });
  const limitsQ = useQuery({ queryKey: ['voice', pid, 'limits'], queryFn: () => voiceApi.limits(pid) });
  const lim = limitsQ.data;
  return (
    <>
      <div>
        <h2 className="text-2xl font-bold text-slate-900">Family voice reminders</h2>
        <p className="mt-1 text-lg text-slate-700">A familiar voice plays on the reminder device at medicine time, even without Wi-Fi.</p>
      </div>
      {notice && <Alert kind="success">{notice}</Alert>}
      <Card title="Record a message">
        <VoiceRecorder needsApproval={!manage} onSave={async (title, blob) => {
          const r = await voiceApi.upload(pid, title, blob);
          await onChanged(r.status === 'approved' ? 'Message saved and approved.' : 'Message saved. It is waiting for the caretaker’s approval.');
        }} />
        {lim && manage && (
          <p className="mt-4 text-base text-slate-600">
            {lim.approved_count} of {lim.max_approved} approved messages used (the most the reminder device stores).
          </p>
        )}
      </Card>
      <Card title={manage ? 'Messages' : 'Your messages'}>
        <QueryState query={listQ} label="Loading messages…">
          {(recs) => recs.length ? (
            <ul className="space-y-3">
              {recs.map((r) => <Recording key={r.id} pid={pid} rec={r} manage={manage} onChanged={onChanged} />)}
            </ul>
          ) : <p className="text-lg text-slate-700">No messages yet.</p>}
        </QueryState>
      </Card>
      {manage && listQ.data && (
        <Card title="Which message plays for each medicine time">
          <Assignments pid={pid} recordings={listQ.data} onChanged={onChanged} />
        </Card>
      )}
    </>
  );
}
