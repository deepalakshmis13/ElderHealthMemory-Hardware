import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { Cpu } from 'lucide-react';
import { Link, useParams } from 'react-router-dom';
import { devicesApi } from '../../api/devices';
import { patientsApi } from '../../api/patients';
import Alert from '../../components/Alert';
import Button from '../../components/Button';
import Card from '../../components/Card';
import { PageHeader } from '../../components/ui';
import QueryState from '../../components/QueryState';
import TextField from '../../components/TextField';
import { SelectField } from '../../components/medications/MedicationForm';

const CONNECTION = {
  online: { label: 'Online', cls: 'bg-green-100 text-green-900' },
  offline: { label: 'Offline', cls: 'bg-red-100 text-red-900' },
  never_connected: { label: 'Not connected yet', cls: 'bg-amber-100 text-amber-900' },
  revoked: { label: 'Revoked', cls: 'bg-slate-200 text-slate-800' },
};

const SYNC = {
  up_to_date: 'Up to date',
  pending_on_device: 'Schedule change pending on device',
  events_waiting: 'Device has events still to upload',
  unknown: 'Waiting for first status report',
  revoked: '—',
};

export function timeAgo(iso, now = Date.now()) {
  if (!iso) return 'never';
  const s = Math.max(0, Math.round((now - new Date(iso).getTime()) / 1000));
  if (s < 60) return 'just now';
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return new Date(iso).toLocaleString();
}

function PairForm({ patients, onPaired }) {
  const [form, setForm] = useState({ patient: patients.length === 1 ? patients[0].id : '', code: '', label: '' });
  const [errors, setErrors] = useState({});
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  async function submit(e) {
    e.preventDefault();
    const code = form.code.replace(/\s|-/g, '');
    const found = {};
    if (!form.patient) found.patient = 'Choose the patient who will use this device';
    if (!/^\d{6}$/.test(code)) found.code = 'Enter the 6-digit code shown on the device screen';
    setErrors(found);
    setError('');
    if (Object.keys(found).length) return;
    setBusy(true);
    try {
      const device = await devicesApi.pair(form.patient, code, form.label.trim());
      setForm({ ...form, code: '', label: '' });
      onPaired(device);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} noValidate aria-label="Pair a device" className="space-y-4">
      <p className="text-lg text-slate-700">
        Switch the reminder device on. When it is not paired it shows a 6-digit code for 10 minutes.
      </p>
      <Alert>{error}</Alert>
      <div className="grid gap-4 sm:grid-cols-3">
        <SelectField label="Patient" value={form.patient} error={errors.patient}
          onChange={(e) => setForm({ ...form, patient: e.target.value })}
          options={patients.map((p) => [p.id, p.full_name])} />
        <TextField label="Pairing code" inputMode="numeric" autoComplete="one-time-code" maxLength={7}
          value={form.code} error={errors.code} onChange={(e) => setForm({ ...form, code: e.target.value })} />
        <TextField label="Name (optional)" hint="e.g. Bedroom" maxLength={50} value={form.label}
          onChange={(e) => setForm({ ...form, label: e.target.value })} />
      </div>
      <Button type="submit" loading={busy}>Pair device</Button>
    </form>
  );
}

export function DeviceRow({ device, onChanged }) {
  const [confirming, setConfirming] = useState(false);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState('');
  const [msg, setMsg] = useState(null);
  const conn = CONNECTION[device.connection] || CONNECTION.offline;
  const hb = device.last_heartbeat;
  const active = device.status === 'paired';

  async function revoke() {
    setBusy('revoke');
    try {
      await devicesApi.revoke(device.patient_id, device.id, reason.trim());
      setConfirming(false);
      onChanged(`${device.label || device.device_uid} was revoked. It can no longer connect.`);
    } catch (err) {
      setMsg({ kind: 'error', text: err.message });
    } finally {
      setBusy('');
    }
  }

  async function command(type) {
    setBusy(type);
    setMsg(null);
    try {
      await devicesApi.command(device.patient_id, device.id, type);
      setMsg({ kind: 'success', text: type === 'identify' ? 'Sent: the device will blink its light.' : 'Sent: the device will sync now.' });
    } catch (err) {
      setMsg({ kind: 'error', text: err.message });
    } finally {
      setBusy('');
    }
  }

  return (
    <li className="rounded-2xl border-2 border-slate-200 bg-white p-5" aria-label={`Device ${device.label || device.device_uid}`}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-xl font-bold text-slate-900">{device.label || 'Reminder device'}</h3>
          <p className="text-base text-slate-600">ID {device.device_uid}{device.firmware_version && ` · firmware ${device.firmware_version}`}</p>
          <p className="mt-1 text-lg text-slate-800">
            For <Link className="font-semibold text-brand-700 underline" to={`/caretaker/patients/${device.patient_id}`}>{device.patient_name}</Link>
          </p>
        </div>
        <span className={`rounded-full px-3 py-1 text-sm font-semibold ${conn.cls}`}>{conn.label}</span>
      </div>
      <dl className="mt-3 grid gap-x-6 gap-y-1 text-base text-slate-700 sm:grid-cols-2">
        <div><dt className="inline font-semibold">Last seen: </dt><dd className="inline">{timeAgo(device.last_seen_at)}</dd></div>
        <div><dt className="inline font-semibold">Sync: </dt><dd className="inline">{SYNC[device.sync_status] || device.sync_status}</dd></div>
        {hb && (
          <>
            <div><dt className="inline font-semibold">Battery: </dt><dd className="inline">{hb.battery_pct ?? '—'}%</dd></div>
            <div><dt className="inline font-semibold">Events waiting on device: </dt><dd className="inline">{hb.queue_len}</dd></div>
            {!hb.time_valid && <div className="text-red-700 sm:col-span-2">The device clock is not set.</div>}
          </>
        )}
        {device.status === 'revoked' && (
          <div className="sm:col-span-2">Revoked {timeAgo(device.revoked_at)}{device.revoke_reason && ` — ${device.revoke_reason}`}</div>
        )}
      </dl>
      {msg && <div className="mt-3"><Alert kind={msg.kind}>{msg.text}</Alert></div>}
      {active && !confirming && (
        <div className="mt-4 flex flex-wrap gap-3">
          <Button variant="secondary" onClick={() => command('sync_now')} loading={busy === 'sync_now'}>Sync now</Button>
          <Button variant="secondary" onClick={() => command('identify')} loading={busy === 'identify'}>Identify</Button>
          <Button variant="ghost" onClick={() => setConfirming(true)}>Revoke</Button>
        </div>
      )}
      {confirming && (
        <div className="mt-4 space-y-3 rounded-xl border-2 border-red-200 bg-red-50 p-4" role="group" aria-label="Revoke device">
          <p className="text-lg text-slate-900">
            Revoke this device? It stops receiving reminders and cannot connect until it is paired again. History is kept.
          </p>
          <TextField label="Reason (optional)" value={reason} maxLength={200} onChange={(e) => setReason(e.target.value)} />
          <div className="flex flex-wrap gap-3">
            <Button onClick={revoke} loading={busy === 'revoke'}>Yes, revoke</Button>
            <Button variant="secondary" onClick={() => setConfirming(false)}>Cancel</Button>
          </div>
        </div>
      )}
    </li>
  );
}

function DeviceLists({ devicesQ, onChanged }) {
  return (
    <QueryState query={devicesQ} label="Loading devices…">
      {(devices) => {
        const active = devices.filter((d) => d.status === 'paired');
        const revoked = devices.filter((d) => d.status === 'revoked');
        return (
          <>
            <Card title="Paired devices">
              {active.length ? (
                <ul className="space-y-4" aria-label="Paired devices">
                  {active.map((d) => <DeviceRow key={d.id} device={d} onChanged={onChanged} />)}
                </ul>
              ) : (
                <p className="text-lg text-slate-700">No devices paired yet.</p>
              )}
            </Card>
            {revoked.length > 0 && (
              <Card title="Revoked devices">
                <ul className="space-y-4" aria-label="Revoked devices">
                  {revoked.map((d) => <DeviceRow key={d.id} device={d} onChanged={onChanged} />)}
                </ul>
              </Card>
            )}
          </>
        );
      }}
    </QueryState>
  );
}

/** Connected care › Devices: every device of every managed patient. */
export default function Devices() {
  const qc = useQueryClient();
  const [notice, setNotice] = useState('');
  const devicesQ = useQuery({ queryKey: ['devices'], queryFn: devicesApi.list, refetchInterval: 30_000 });
  const patientsQ = useQuery({ queryKey: ['patients'], queryFn: patientsApi.list });
  const managed = (patientsQ.data || []).filter((p) => p.my_access.can_manage);

  async function changed(message) {
    setNotice(message);
    await qc.invalidateQueries({ queryKey: ['devices'] });
  }

  return (
    <div className="space-y-6">
      <PageHeader icon={Cpu} title="Reminder devices"
        subtitle="Connection status comes from each device’s last report. A device is shown online only if it reported recently." />
      {notice && <Alert kind="success">{notice}</Alert>}
      <Card title="Pair a new device">
        {managed.length ? (
          <PairForm patients={managed} onPaired={(d) => changed(`Paired ${d.label || d.device_uid} with ${d.patient_name}.`)} />
        ) : (
          <p className="text-lg text-slate-700">Add a patient first, then pair their device.</p>
        )}
      </Card>
      <DeviceLists devicesQ={devicesQ} onChanged={changed} />
    </div>
  );
}

/** Patient workspace › Devices tab: this patient's devices only. */
export function PatientDevices() {
  const { patientId } = useParams();
  const qc = useQueryClient();
  const [notice, setNotice] = useState('');
  const patientQ = useQuery({ queryKey: ['patient', patientId], queryFn: () => patientsApi.get(patientId) });
  const devicesQ = useQuery({
    queryKey: ['devices', patientId], queryFn: () => devicesApi.forPatient(patientId), refetchInterval: 30_000,
  });

  async function changed(message) {
    setNotice(message);
    await qc.invalidateQueries({ queryKey: ['devices'] });
  }

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-bold text-slate-900">Reminder devices</h2>
        <p className="mt-1 text-base text-slate-600">
          All devices: <Link to="/caretaker/devices" className="font-semibold text-brand-700 hover:underline">Connected care › Devices</Link>
        </p>
      </div>
      {notice && <Alert kind="success">{notice}</Alert>}
      {patientQ.data?.my_access.can_manage && (
        <Card title="Pair a new device">
          <PairForm patients={[patientQ.data]} onPaired={(d) => changed(`Paired ${d.label || d.device_uid} with ${d.patient_name}.`)} />
        </Card>
      )}
      <DeviceLists devicesQ={devicesQ} onChanged={changed} />
    </div>
  );
}
