import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { HeartPulse, Volume2 } from 'lucide-react';
import { MOODS, wellbeingApi } from '../../api/wellbeing';
import Alert from '../../components/Alert';
import Button from '../../components/Button';
import Card from '../../components/Card';
import QueryState from '../../components/QueryState';
import { PageHeader } from '../../components/ui';
import { OwnPatient } from './OwnPatient';
import BreathingExercise from '../../components/wellbeing/BreathingExercise';
import JournalComposer from '../../components/wellbeing/JournalComposer';
import JournalList from '../../components/wellbeing/JournalList';

export function MoodCheckIn({ pid, today, onDone }) {
  const [note, setNote] = useState('');
  const [result, setResult] = useState(null);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(null);

  async function choose(mood) {
    setError('');
    setSaving(mood);
    try {
      setResult(await wellbeingApi.checkIn(pid, mood, note.trim()));
      setNote('');
      await onDone();
    } catch (e) {
      setError(e.message);
    } finally {
      setSaving(null);
    }
  }

  const current = result?.checkin.mood ?? today.mood_today?.mood;
  return (
    <div className="space-y-4">
      <p className="text-xl text-slate-800">
        {current ? 'You can change your answer at any time today.' : 'Tap the face that matches how you feel.'}
      </p>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-5" role="group" aria-label="How are you feeling today?">
        {MOODS.map((m) => (
          <button
            key={m.value}
            type="button"
            onClick={() => choose(m.value)}
            disabled={saving !== null}
            aria-pressed={current === m.value}
            className={`flex min-h-24 flex-col items-center justify-center gap-1 rounded-2xl border-2 p-3 text-lg font-semibold
              focus-visible:outline focus-visible:outline-2 focus-visible:outline-brand-600
              ${current === m.value ? 'border-brand-600 bg-brand-50 text-brand-900' : 'border-slate-200 bg-white text-slate-800 hover:border-brand-400'}`}
          >
            <span className="text-4xl" aria-hidden="true">{m.face}</span>
            {m.label}
          </button>
        ))}
      </div>
      <label className="block text-lg text-slate-800">
        Anything you would like to add? (optional, only you and your caretaker can see it)
        <input
          className="mt-2 w-full rounded-xl border-2 border-slate-300 p-3 text-xl focus:border-brand-500 focus:outline-none"
          value={note}
          maxLength={500}
          onChange={(e) => setNote(e.target.value)}
        />
      </label>
      {result && <Alert kind="success">{result.reply}</Alert>}
      <Alert>{error}</Alert>
    </div>
  );
}

export function TalkToSomeone({ pid, contacts }) {
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState('');
  const [sent, setSent] = useState(null);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);

  async function send() {
    setError('');
    setSaving(true);
    try {
      setSent(await wellbeingApi.help(pid, note.trim()));
    } catch (e) {
      setError(e.message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="space-y-4">
      {sent ? (
        <Alert kind="success">{sent.message}</Alert>
      ) : open ? (
        <div className="space-y-3">
          <label className="block text-lg text-slate-800">
            Would you like to say anything? (optional)
            <input className="mt-2 w-full rounded-xl border-2 border-slate-300 p-3 text-xl" value={note} maxLength={300}
              onChange={(e) => setNote(e.target.value)} />
          </label>
          <div className="flex flex-wrap gap-3">
            <Button onClick={send} loading={saving}>Tell my caretaker</Button>
            <Button variant="ghost" onClick={() => setOpen(false)}>Cancel</Button>
          </div>
        </div>
      ) : (
        <Button onClick={() => setOpen(true)}>I need to talk to someone</Button>
      )}
      <Alert>{error}</Alert>
      <div>
        <p className="text-lg font-semibold text-slate-800">If you need someone right now:</p>
        <ul className="mt-2 space-y-2">
          {contacts.map((c) => (
            <li key={c.number} className="text-lg text-slate-800">
              <a href={`tel:${c.number}`} className="font-bold text-brand-700 underline">{c.number}</a>: {c.name}
              <span className="block text-base text-slate-600">{c.note}</span>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

export function KindMessage({ pid, message }) {
  const [read, setRead] = useState(false);
  const canSpeak = typeof window !== 'undefined' && 'speechSynthesis' in window;
  function readAloud() {
    const u = new window.SpeechSynthesisUtterance(message);
    u.rate = 0.85;
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(u);
    if (!read) {
      setRead(true);
      wellbeingApi.activity(pid, 'message').catch(() => {});
    }
  }
  return (
    <div className="space-y-3">
      <p className="text-2xl leading-relaxed text-slate-900">“{message}”</p>
      {canSpeak && <Button variant="secondary" onClick={readAloud}><Volume2 className="h-5 w-5" aria-hidden="true" /> Read it to me</Button>}
    </div>
  );
}

export function WellbeingContent({ patient }) {
  const qc = useQueryClient();
  const pid = patient.id;
  const today = useQuery({ queryKey: ['wellbeing', pid, 'today'], queryFn: () => wellbeingApi.today(pid) });
  const journal = useQuery({ queryKey: ['wellbeing', pid, 'journal'], queryFn: () => wellbeingApi.journal(pid) });
  const [saved, setSaved] = useState('');
  const refresh = () => qc.invalidateQueries({ queryKey: ['wellbeing', pid] });

  return (
    <QueryState query={today}>
      {(t) => (
        <>
          <Card title="A kind word for today">
            <KindMessage pid={pid} message={t.message} />
          </Card>
          <Card title="How are you feeling today?">
            <MoodCheckIn pid={pid} today={t} onDone={refresh} />
          </Card>
          <Card title="My journal">
            {saved && <div className="mb-4"><Alert kind="success">{saved}</Alert></div>}
            <JournalComposer
              language={patient.language}
              onSave={async (entry) => {
                await wellbeingApi.addJournal(pid, entry);
                setSaved('Saved. Thank you for sharing your thoughts.');
                await refresh();
              }}
            />
          </Card>
          <Card title="My past entries">
            <QueryState query={journal}>
              {(entries) => (
                <JournalList pid={pid} entries={entries} own onChanged={refresh}
                  emptyText="Your entries will appear here." />
              )}
            </QueryState>
          </Card>
          <Card title="Breathe slowly">
            <BreathingExercise exercises={t.breathing}
              onComplete={(s) => wellbeingApi.activity(pid, 'breathing', s).catch(() => {})} />
          </Card>
          <Card title="Talk to someone">
            <TalkToSomeone pid={pid} contacts={t.help_contacts} />
          </Card>
          <p className="text-base text-slate-600">{t.disclaimer}</p>
        </>
      )}
    </QueryState>
  );
}

/** /patient/wellbeing: everything on one page (kept for existing links; the sidebar opens each part separately). */
export default function PatientWellbeing() {
  return (
    <div className="space-y-6">
      <PageHeader large icon={HeartPulse} title="My wellbeing" crumbs={[{ label: 'Home', to: '/patient' }, { label: 'My wellbeing' }]} />
      <OwnPatient>{(own) => <WellbeingContent patient={own} />}</OwnPatient>
    </div>
  );
}
