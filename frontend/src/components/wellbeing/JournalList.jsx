import { Play } from 'lucide-react';
import { useEffect, useState } from 'react';
import { VISIBILITY, wellbeingApi } from '../../api/wellbeing';
import Alert from '../Alert';
import Button from '../Button';

function when(iso) {
  return new Date(iso).toLocaleString(undefined, { weekday: 'long', day: 'numeric', month: 'long', hour: 'numeric', minute: '2-digit' });
}

function Listen({ pid, entry }) {
  const [url, setUrl] = useState(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  useEffect(() => () => url && URL.revokeObjectURL(url), [url]);
  async function load() {
    setError('');
    setLoading(true);
    try {
      setUrl(URL.createObjectURL(await wellbeingApi.journalAudio(pid, entry.id)));
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }
  if (url) return <audio controls autoPlay src={url} className="w-full" aria-label="Voice recording" />;
  return (
    <>
      <Button variant="secondary" onClick={load} loading={loading}>
        <Play className="h-5 w-5" aria-hidden="true" /> Listen ({Math.round(entry.audio_duration_s)} s)
      </Button>
      <Alert>{error}</Alert>
    </>
  );
}

/** Journal entries, newest first. `own`: the patient's view (edit sharing, delete). */
export default function JournalList({ pid, entries, own = false, onChanged, emptyText }) {
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState('');

  async function act(fn, id) {
    setError('');
    setBusy(id);
    try {
      await fn();
      await onChanged?.();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(null);
    }
  }

  if (!entries.length) return <p className="text-lg text-slate-600">{emptyText}</p>;
  return (
    <div className="space-y-4">
      <Alert>{error}</Alert>
      <ul className="space-y-4">
        {entries.map((e) => (
          <li key={e.id} className="space-y-3 rounded-2xl border-2 border-slate-200 p-4">
            <p className="text-base font-semibold text-slate-600">{when(e.created_at)}</p>
            {e.text ? (
              <p className="whitespace-pre-wrap text-xl leading-relaxed text-slate-900">{e.text}</p>
            ) : (
              <p className="text-lg italic text-slate-500">Voice entry</p>
            )}
            {e.transcript_source === 'browser_speech' && (
              <p className="text-sm text-slate-500">Written from speech by the browser; may contain mistakes.</p>
            )}
            {e.has_audio && <Listen pid={pid} entry={e} />}
            {own ? (
              <div className="flex flex-wrap items-center gap-3">
                <label className="text-base text-slate-700">
                  Who can read this:{' '}
                  <select
                    className="ml-1 rounded-lg border-2 border-slate-300 p-2 text-base"
                    value={e.visibility}
                    disabled={busy === e.id}
                    onChange={(ev) => act(() => wellbeingApi.updateJournal(pid, e.id, { visibility: ev.target.value }), e.id)}
                  >
                    {Object.entries(VISIBILITY).map(([v, x]) => <option key={v} value={v}>{x.label}</option>)}
                  </select>
                </label>
                <Button
                  variant="ghost"
                  disabled={busy === e.id}
                  onClick={() => window.confirm('Delete this entry for good? This cannot be undone.') &&
                    act(() => wellbeingApi.deleteJournal(pid, e.id), e.id)}
                >
                  Delete
                </Button>
              </div>
            ) : (
              <p className="text-sm text-slate-500">Shared with: {VISIBILITY[e.visibility]?.label.replace('Me', 'the patient')}</p>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
