import { useEffect, useRef, useState } from 'react';
import Alert from '../Alert';
import Button from '../Button';
import TextField from '../TextField';
import { encodeWav, joinChunks } from './wav';

export const MAX_SECONDS = 15;
const PROMPTS = [
  'Amma, it is time for your medicine. Take care.',
  'Appa, please take your tablets with water. We love you.',
  'Good morning! Time for your medicine. See you soon.',
];

/**
 * Record in the browser (Web Audio, no plugins), stop automatically at 15 s, preview,
 * re-record or discard. Nothing is uploaded until "Save message".
 * The recording is sent as 16-bit PCM WAV; the server converts it to 16 kHz mono.
 */
export default function VoiceRecorder({ onSave, needsApproval }) {
  const [state, setState] = useState('idle'); // idle | recording | recorded
  const [seconds, setSeconds] = useState(0);
  const [blob, setBlob] = useState(null);
  const [url, setUrl] = useState(null);
  const [title, setTitle] = useState('');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const rec = useRef(null);

  useEffect(() => () => {
    stopAll();
    if (url) URL.revokeObjectURL(url);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  function stopAll() {
    const r = rec.current;
    if (!r) return;
    clearInterval(r.timer);
    r.processor?.disconnect();
    r.source?.disconnect();
    r.stream?.getTracks().forEach((t) => t.stop());
    r.ctx?.close?.();
    rec.current = null;
  }

  function setRecording(b) {
    if (url) URL.revokeObjectURL(url);
    setBlob(b);
    setUrl(b ? URL.createObjectURL(b) : null);
  }

  async function start() {
    setError('');
    setRecording(null);
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!navigator.mediaDevices?.getUserMedia || !AudioCtx) {
      setError('This browser cannot record audio. Use Chrome, Edge or Safari, or upload a WAV file below.');
      return;
    }
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
    } catch {
      setError('Microphone access was blocked. Allow the microphone for this site and try again.');
      return;
    }
    const ctx = new AudioCtx();
    const source = ctx.createMediaStreamSource(stream);
    const processor = ctx.createScriptProcessor(4096, 1, 1);
    const chunks = [];
    processor.onaudioprocess = (e) => chunks.push(new Float32Array(e.inputBuffer.getChannelData(0)));
    source.connect(processor);
    processor.connect(ctx.destination);
    const started = Date.now();
    const timer = setInterval(() => {
      const s = (Date.now() - started) / 1000;
      setSeconds(Math.min(MAX_SECONDS, s));
      if (s >= MAX_SECONDS) stop();
    }, 200);
    rec.current = { stream, ctx, source, processor, chunks, timer, rate: ctx.sampleRate };
    setSeconds(0);
    setState('recording');
  }

  function stop() {
    const r = rec.current;
    if (!r) return;
    const samples = joinChunks(r.chunks).subarray(0, Math.round(r.rate * MAX_SECONDS));
    const rate = r.rate;
    stopAll();
    setRecording(encodeWav(samples, rate));
    setState('recorded');
  }

  function discard() {
    setRecording(null);
    setState('idle');
    setSeconds(0);
  }

  function pickFile(e) {
    const f = e.target.files?.[0];
    setError('');
    if (!f) return;
    if (!/\.wav$/i.test(f.name) && f.type !== 'audio/wav' && f.type !== 'audio/x-wav') {
      setError('Choose a .wav file, or use the recorder.');
      return;
    }
    setRecording(f);
    setState('recorded');
  }

  async function save() {
    setError('');
    if (!title.trim()) return setError('Give the message a short title, e.g. “Morning medicine”.');
    setSaving(true);
    try {
      await onSave(title.trim(), blob);
      discard();
      setTitle('');
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="space-y-4">
      <Alert kind="info">
        Speak warmly and calmly, close to the microphone, for up to {MAX_SECONDS} seconds. For example:
        <ul className="mt-2 list-disc pl-6">{PROMPTS.map((p) => <li key={p}>“{p}”</li>)}</ul>
      </Alert>
      {state === 'recording' ? (
        <div className="flex flex-wrap items-center gap-4" role="status" aria-live="polite">
          <span className="inline-flex items-center gap-2 text-xl font-semibold text-red-700">
            <span className="h-4 w-4 animate-pulse rounded-full bg-red-600" aria-hidden="true" />
            Recording… {Math.floor(seconds)} / {MAX_SECONDS} s
          </span>
          <Button onClick={stop}>Stop</Button>
        </div>
      ) : (
        <div className="flex flex-wrap items-center gap-3">
          <Button onClick={start}>{state === 'recorded' ? 'Record again' : '● Start recording'}</Button>
          <label className="text-base font-semibold text-brand-700">
            or upload a WAV file
            <input type="file" accept=".wav,audio/wav,audio/x-wav" onChange={pickFile} className="ml-2 text-base" aria-label="WAV file" />
          </label>
        </div>
      )}

      {state === 'recorded' && blob && (
        <div className="space-y-4 rounded-2xl border-2 border-brand-200 p-4">
          <p className="text-lg font-semibold text-slate-800">Listen before saving:</p>
          <audio controls src={url} className="w-full" aria-label="Preview of your recording" />
          <TextField label="Title" value={title} maxLength={80} onChange={(e) => setTitle(e.target.value)}
            hint="Shown to the caretaker, e.g. “Morning medicine – from Vijay”" />
          <div className="flex flex-wrap gap-3">
            <Button onClick={save} loading={saving}>Save message</Button>
            <Button variant="ghost" onClick={discard} disabled={saving}>Discard</Button>
          </div>
          {needsApproval && <p className="text-base text-slate-600">The caretaker listens to it and approves it before it is used.</p>}
        </div>
      )}
      <Alert>{error}</Alert>
    </div>
  );
}
