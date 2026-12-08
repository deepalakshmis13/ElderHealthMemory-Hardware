import { Mic } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { VISIBILITY } from '../../api/wellbeing';
import Alert from '../Alert';
import Button from '../Button';
import { encodeWav, joinChunks } from '../voice/wav';

export const JOURNAL_MAX_SECONDS = 120;

const SPEECH_LANG = { English: 'en-IN', Tamil: 'ta-IN', Hindi: 'hi-IN', Telugu: 'te-IN', Kannada: 'kn-IN',
  Malayalam: 'ml-IN', Bengali: 'bn-IN', Marathi: 'mr-IN', Gujarati: 'gu-IN' };

export function speechRecognitionClass() {
  return typeof window !== 'undefined' ? window.SpeechRecognition || window.webkitSpeechRecognition : undefined;
}

/**
 * Write or speak a journal entry.
 * - Voice: recorded in the browser as WAV (up to 2 minutes); saved with the entry if the patient keeps it.
 * - Speech to text (optional, off by default): the browser's own speech recognition fills the text box.
 *   In Chrome/Edge this is done by the browser maker's online service, which the patient is told
 *   before turning it on. The text is always editable before saving.
 */
export default function JournalComposer({ language = 'English', onSave }) {
  const [text, setText] = useState('');
  const [visibility, setVisibility] = useState('private');
  const [state, setState] = useState('idle'); // idle | recording | recorded
  const [seconds, setSeconds] = useState(0);
  const [audio, setAudio] = useState(null);
  const [url, setUrl] = useState(null);
  const [keepAudio, setKeepAudio] = useState(true);
  const [speechOn, setSpeechOn] = useState(false);
  const [usedSpeech, setUsedSpeech] = useState(false);
  const [interim, setInterim] = useState('');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const rec = useRef(null);
  const SR = speechRecognitionClass();

  useEffect(() => () => stopAll(), []); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => url && URL.revokeObjectURL(url), [url]);

  function stopAll() {
    const r = rec.current;
    if (!r) return;
    clearInterval(r.timer);
    r.processor?.disconnect();
    r.source?.disconnect();
    r.stream?.getTracks().forEach((t) => t.stop());
    r.ctx?.close?.();
    try { r.recognition?.stop(); } catch { /* already stopped */ }
    rec.current = null;
  }

  function setRecording(b) {
    setAudio(b);
    setUrl(b ? URL.createObjectURL(b) : null);
  }

  function startSpeech() {
    if (!SR || !speechOn) return null;
    const recognition = new SR();
    recognition.lang = SPEECH_LANG[language] || 'en-IN';
    recognition.continuous = true;
    recognition.interimResults = true;
    recognition.onresult = (ev) => {
      let finalText = '';
      let pending = '';
      for (let i = ev.resultIndex; i < ev.results.length; i += 1) {
        const r = ev.results[i];
        if (r.isFinal) finalText += r[0].transcript;
        else pending += r[0].transcript;
      }
      if (finalText) {
        setText((t) => `${t}${t && !t.endsWith(' ') ? ' ' : ''}${finalText.trim()}`);
        setUsedSpeech(true);
      }
      setInterim(pending);
    };
    recognition.onerror = (ev) => {
      if (ev.error === 'not-allowed' || ev.error === 'service-not-allowed') {
        setError('Speech to text is not allowed in this browser. Your voice is still being recorded; you can type the words.');
      } else if (ev.error === 'network') {
        setError('Speech to text needs an internet connection. Your voice is still being recorded; you can type the words.');
      }
    };
    recognition.onend = () => setInterim('');
    try {
      recognition.start();
    } catch {
      return null;
    }
    return recognition;
  }

  async function start() {
    setError('');
    setRecording(null);
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!navigator.mediaDevices?.getUserMedia || !AudioCtx) {
      setError('This browser cannot record audio. You can still type your entry.');
      return;
    }
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
    } catch {
      setError('Microphone access was blocked. Allow the microphone for this site, or type your entry instead.');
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
      setSeconds(Math.min(JOURNAL_MAX_SECONDS, s));
      if (s >= JOURNAL_MAX_SECONDS) stop();
    }, 250);
    rec.current = { stream, ctx, source, processor, chunks, timer, rate: ctx.sampleRate, recognition: startSpeech() };
    setSeconds(0);
    setState('recording');
  }

  function stop() {
    const r = rec.current;
    if (!r) return;
    const samples = joinChunks(r.chunks).subarray(0, Math.round(r.rate * JOURNAL_MAX_SECONDS));
    const rate = r.rate;
    stopAll();
    setRecording(encodeWav(samples, rate));
    setState('recorded');
  }

  function removeRecording() {
    setRecording(null);
    setState('idle');
    setSeconds(0);
  }

  async function save() {
    setError('');
    const withAudio = keepAudio && audio;
    if (!text.trim() && !withAudio) {
      setError('Write a few words or record your voice before saving.');
      return;
    }
    setSaving(true);
    try {
      await onSave({
        text: text.trim(),
        visibility,
        transcriptSource: usedSpeech ? 'browser_speech' : 'typed',
        audio: withAudio ? audio : null,
      });
      setText('');
      setUsedSpeech(false);
      removeRecording();
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="space-y-5">
      <div>
        <label htmlFor="journal-text" className="block text-lg font-semibold text-slate-800">
          What would you like to write about today?
        </label>
        <p className="text-base text-slate-600">For example: something that made you smile, a memory, or how you slept.</p>
        <textarea
          id="journal-text"
          rows={5}
          maxLength={5000}
          value={text}
          onChange={(e) => setText(e.target.value)}
          className="mt-2 w-full rounded-xl border-2 border-slate-300 p-4 text-xl leading-relaxed focus:border-brand-500 focus:outline-none"
        />
        {interim && <p className="mt-1 text-lg italic text-slate-500" aria-live="polite">{interim}…</p>}
      </div>

      <div className="space-y-3 rounded-2xl bg-slate-50 p-4">
        <p className="text-lg font-semibold text-slate-800">Or speak instead</p>
        {SR ? (
          <label className="flex items-start gap-3 text-lg text-slate-800">
            <input type="checkbox" className="mt-1 h-6 w-6" checked={speechOn} disabled={state === 'recording'}
              onChange={(e) => setSpeechOn(e.target.checked)} />
            <span>
              Turn my spoken words into text
              <span className="block text-base text-slate-600">
                Your browser sends the sound to its own online speech service (Google in Chrome, Microsoft in Edge) to
                write the words. Leave this off to keep your voice private; you can type instead.
              </span>
            </span>
          </label>
        ) : (
          <p className="text-base text-slate-600">
            This browser cannot turn speech into text. Your voice can still be saved, and you can type the words.
          </p>
        )}
        {state === 'recording' ? (
          <div className="flex flex-wrap items-center gap-4" role="status" aria-live="polite">
            <span className="inline-flex items-center gap-2 text-xl font-semibold text-red-700">
              <span className="h-4 w-4 animate-pulse rounded-full bg-red-600" aria-hidden="true" />
              Listening… {Math.floor(seconds)} s (up to 2 minutes)
            </span>
            <Button onClick={stop}>Stop</Button>
          </div>
        ) : (
          <Button variant="secondary" onClick={start}>
            <Mic className="h-5 w-5" aria-hidden="true" />
            {state === 'recorded' ? 'Record again' : 'Start speaking'}
          </Button>
        )}
        {state === 'recorded' && audio && (
          <div className="space-y-3">
            <audio controls src={url} className="w-full" aria-label="Your recording" />
            <label className="flex items-center gap-3 text-lg text-slate-800">
              <input type="checkbox" className="h-6 w-6" checked={keepAudio} onChange={(e) => setKeepAudio(e.target.checked)} />
              Keep my voice recording with this entry
            </label>
            <Button variant="ghost" onClick={removeRecording}>Remove recording</Button>
          </div>
        )}
        {usedSpeech && (
          <p className="text-base text-slate-700">
            Please read the text above and correct any words the computer got wrong before saving.
          </p>
        )}
      </div>

      <fieldset>
        <legend className="text-lg font-semibold text-slate-800">Who can read this?</legend>
        <div className="mt-2 space-y-2">
          {Object.entries(VISIBILITY).map(([value, v]) => (
            <label key={value} className="flex items-start gap-3 rounded-xl border-2 border-slate-200 p-3 text-lg">
              <input type="radio" name="visibility" value={value} className="mt-1 h-6 w-6"
                checked={visibility === value} onChange={() => setVisibility(value)} />
              <span>{v.label}<span className="block text-base text-slate-600">{v.hint}</span></span>
            </label>
          ))}
        </div>
      </fieldset>

      <Alert>{error}</Alert>
      <Button onClick={save} loading={saving} disabled={state === 'recording'}>Save my entry</Button>
    </div>
  );
}
