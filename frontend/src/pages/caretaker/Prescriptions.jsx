import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import { medsApi } from '../../api/medications';
import { patientsApi } from '../../api/patients';
import { prescriptionsApi } from '../../api/prescriptions';
import Alert from '../../components/Alert';
import Button from '../../components/Button';
import Card from '../../components/Card';
import QueryState from '../../components/QueryState';
import TextField from '../../components/TextField';
import ConfirmMedicine from '../../components/prescriptions/ConfirmMedicine';
import CropSelector, { CropPreview } from '../../components/prescriptions/CropSelector';

const MAX_MB = 8;
const ACCEPT = 'image/jpeg,image/png,image/webp';

function useImageUrl(pid, rid) {
  const [state, setState] = useState({ url: null, error: '' });
  useEffect(() => {
    let url = null;
    let cancelled = false;
    setState({ url: null, error: '' });
    prescriptionsApi.image(pid, rid)
      .then((blob) => {
        if (cancelled) return;
        url = URL.createObjectURL(blob);
        setState({ url, error: '' });
      })
      .catch((err) => !cancelled && setState({ url: null, error: err.message }));
    return () => {
      cancelled = true;
      if (url) URL.revokeObjectURL(url);
    };
  }, [pid, rid]);
  return state;
}

function Upload({ pid, onUploaded }) {
  const [file, setFile] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  async function submit(e) {
    e.preventDefault();
    setError('');
    if (!file) return setError('Choose a photo or scan of the prescription.');
    if (!ACCEPT.split(',').includes(file.type)) return setError('Use a JPEG, PNG or WebP image.');
    if (file.size > MAX_MB * 1024 * 1024) return setError(`The image is larger than ${MAX_MB} MB.`);
    setBusy(true);
    try {
      const rx = await prescriptionsApi.upload(pid, file);
      setFile(null);
      e.target.reset();
      onUploaded(rx);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="space-y-4" aria-label="Upload prescription">
      <label className="block text-base font-semibold text-slate-800" htmlFor="rx-file">Prescription photo or scan</label>
      <input id="rx-file" type="file" accept={ACCEPT} onChange={(e) => setFile(e.target.files?.[0] || null)}
        className="block w-full rounded-xl border-2 border-slate-300 bg-white px-4 py-3 text-lg" />
      <p className="text-sm text-slate-600">JPEG, PNG or WebP, up to {MAX_MB} MB. Stored privately; only managing caretakers can see it.</p>
      <Alert>{error}</Alert>
      <Button type="submit" loading={busy}>Upload</Button>
    </form>
  );
}

function SuggestionItem({ ex, imageUrl, timezone, pid, rid, onChanged, open, setOpen }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function discard() {
    setBusy(true);
    setError('');
    try {
      await prescriptionsApi.discard(pid, rid, ex.id);
      onChanged('Suggestion discarded.');
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  }

  return (
    <li className="space-y-3 rounded-2xl border border-slate-200 p-4">
      <div className="flex flex-wrap items-center gap-4">
        {imageUrl && <CropPreview src={imageUrl} crop={ex.crop} label="Selected part of the prescription" />}
        <div className="min-w-0 flex-1">
          <p className="text-lg">
            Suggested name: <strong className="font-mono">{ex.suggested_name || '(nothing readable)'}</strong>
          </p>
          {ex.status === 'pending' && (
            <p className={`mt-1 inline-block rounded-full px-3 py-0.5 text-sm font-semibold ${ex.low_confidence ? 'bg-red-100 text-red-900' : 'bg-amber-100 text-amber-900'}`}>
              {ex.low_confidence ? 'Low confidence – probably wrong' : 'Unverified suggestion – check every letter'}
            </p>
          )}
          {ex.status === 'confirmed' && (
            <p className="mt-1 text-base text-green-800">
              ✓ Added as <strong>{ex.confirmed_name}</strong>{ex.name_corrected ? ' (name corrected by caretaker)' : ''}
            </p>
          )}
          {ex.status === 'discarded' && <p className="mt-1 text-base text-slate-600">Discarded</p>}
        </div>
        {ex.status === 'pending' && !open && (
          <span className="flex flex-wrap gap-2">
            <Button onClick={() => setOpen(ex.id)}>Review and add medicine</Button>
            <Button variant="ghost" onClick={discard} loading={busy}>Discard</Button>
          </span>
        )}
      </div>
      <Alert>{error}</Alert>
      {open && (
        <ConfirmMedicine
          extraction={ex}
          timezone={timezone}
          onCancel={() => setOpen(null)}
          onConfirm={async (data) => {
            const res = await prescriptionsApi.confirm(pid, rid, ex.id, data);
            setOpen(null);
            onChanged(`${res.medication.name} was added to the medicines with its dose times.`);
          }}
        />
      )}
    </li>
  );
}

function PrescriptionWork({ pid, rx, timezone, onChanged }) {
  const { url, error: imgError } = useImageUrl(pid, rx.id);
  const [box, setBox] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [open, setOpen] = useState(null);
  const [count, setCount] = useState(rx.expected_medicine_count ? String(rx.expected_medicine_count) : '');
  const archived = rx.status === 'archived';

  async function read(selection) {
    setError('');
    if (!selection || selection.width < 8 || selection.height < 8) {
      return setError('Drag a box around one medicine name first.');
    }
    setBusy(true);
    try {
      const ex = await prescriptionsApi.suggest(pid, rx.id, selection);
      setBox(null);
      await onChanged('');
      setOpen(ex.id);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function saveCount() {
    setError('');
    const n = Number(count);
    if (!Number.isInteger(n) || n < 1 || n > 30) return setError('Enter the number of medicines (1–30).');
    try {
      await prescriptionsApi.update(pid, rx.id, { expected_medicine_count: n });
      await onChanged('Number of medicines saved.');
    } catch (err) {
      setError(err.message);
    }
  }

  async function setStatus(status) {
    try {
      await prescriptionsApi.update(pid, rx.id, { status });
      await onChanged(status === 'archived' ? 'Prescription archived.' : 'Prescription re-opened.');
    } catch (err) {
      setError(err.message);
    }
  }

  const done = rx.confirmed_count;
  const expected = rx.expected_medicine_count;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end gap-4">
        <TextField label="How many medicines are on this prescription?" type="number" min="1" max="30"
          value={count} onChange={(e) => setCount(e.target.value)} className="w-72" disabled={archived} />
        {!archived && <Button variant="secondary" onClick={saveCount}>Save count</Button>}
        <p className="text-lg font-semibold text-slate-800" role="status">
          {expected ? `${done} of ${expected} medicines added` : `${done} medicine${done === 1 ? '' : 's'} added`}
        </p>
      </div>
      {expected && done > expected && (
        <Alert>More medicines were added than you counted. Check the count and the medicine list.</Alert>
      )}

      {archived ? (
        <Alert kind="info">This prescription is archived. Re-open it to read more lines.</Alert>
      ) : (
        <>
          <Alert kind="info">
            Drag a box around <strong>one</strong> handwritten medicine name, then press “Read selected name”.
            The computer reads only the medicine name, and is often wrong. Dose, times and dates are never read: you type them.
          </Alert>
          {imgError && <Alert>{imgError}</Alert>}
          {url ? (
            <CropSelector src={url} naturalWidth={rx.width} naturalHeight={rx.height} box={box} onChange={setBox}
              marks={rx.extractions.filter((e) => e.status !== 'discarded')} />
          ) : !imgError && <p className="text-lg text-slate-600">Loading image…</p>}
          <Alert>{error}</Alert>
          <div className="flex flex-wrap gap-3">
            <Button onClick={() => read(box)} loading={busy} disabled={!box}>Read selected name</Button>
            <Button variant="secondary" onClick={() => read({ x: 0, y: 0, width: rx.width, height: rx.height })} disabled={busy}>
              Image shows one name only: read whole image
            </Button>
          </div>
        </>
      )}

      {rx.extractions.length > 0 && (
        <section>
          <h3 className="mb-3 text-xl font-semibold text-slate-900">Suggestions</h3>
          <ul className="space-y-3">
            {[...rx.extractions].reverse().map((ex) => (
              <SuggestionItem key={ex.id} ex={ex} imageUrl={url} timezone={timezone} pid={pid} rid={rx.id}
                onChanged={onChanged} open={open === ex.id} setOpen={setOpen} />
            ))}
          </ul>
        </section>
      )}
      <div>
        {archived
          ? <Button variant="secondary" onClick={() => setStatus('active')}>Re-open prescription</Button>
          : <Button variant="ghost" onClick={() => setStatus('archived')}>Archive prescription</Button>}
      </div>
    </div>
  );
}

export default function Prescriptions() {
  const { patientId } = useParams();
  const qc = useQueryClient();
  const [selected, setSelected] = useState(null);
  const [notice, setNotice] = useState('');
  const patientQ = useQuery({ queryKey: ['patient', patientId], queryFn: () => patientsApi.get(patientId) });
  const rxQ = useQuery({ queryKey: ['prescriptions', patientId], queryFn: () => prescriptionsApi.list(patientId) });

  async function refresh(message) {
    if (message !== undefined) setNotice(message);
    await Promise.all([
      qc.invalidateQueries({ queryKey: ['prescriptions', patientId] }),
      qc.invalidateQueries({ queryKey: ['meds', patientId] }),
    ]);
  }

  return (
    <div className="space-y-6">
      <QueryState query={patientQ} label="Loading patient…">
        {(patient) => (
          <>
            <div>
              <h2 className="text-2xl font-bold text-slate-900">Prescription scanner</h2>
              <p className="mt-1 text-lg text-slate-700">
                Upload a prescription, let the computer suggest each medicine name, then check and type the details yourself.
              </p>
            </div>
            {!patient.my_access.can_manage ? (
              <Alert kind="info">Only the managing caretaker can use prescriptions.</Alert>
            ) : (
              <>
                {notice && <Alert kind="success">{notice}</Alert>}
                <Alert kind="info">
                  Handwriting recognition is an aid, not a reader you can trust: in testing it read about 3 in 10 names
                  exactly. Nothing is saved as a medicine until you confirm every detail.
                </Alert>
                <Card title="Upload a prescription">
                  <Upload pid={patientId} onUploaded={async (rx) => { setSelected(rx.id); await refresh('Prescription uploaded. Now select a medicine name.'); }} />
                </Card>
                <QueryState query={rxQ} label="Loading prescriptions…">
                  {(list) => {
                    const current = list.find((r) => r.id === selected);
                    return (
                      <>
                        {list.length > 0 && (
                          <Card title="Uploaded prescriptions">
                            <ul className="space-y-2">
                              {list.map((r) => (
                                <li key={r.id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-slate-50 p-3">
                                  <span className="text-lg">
                                    {r.original_filename || 'Prescription'} · {new Date(r.created_at).toLocaleString()} ·{' '}
                                    {r.confirmed_count} added{r.status === 'archived' ? ' · archived' : ''}
                                  </span>
                                  <Button variant={r.id === selected ? 'primary' : 'secondary'} onClick={() => setSelected(r.id)}>
                                    {r.id === selected ? 'Opened' : 'Open'}
                                  </Button>
                                </li>
                              ))}
                            </ul>
                          </Card>
                        )}
                        {current && (
                          <Card title={current.original_filename || 'Prescription'}>
                            <PrescriptionWork pid={patientId} rx={current} timezone={patient.timezone} onChanged={refresh} />
                          </Card>
                        )}
                      </>
                    );
                  }}
                </QueryState>
              </>
            )}
          </>
        )}
      </QueryState>
    </div>
  );
}
