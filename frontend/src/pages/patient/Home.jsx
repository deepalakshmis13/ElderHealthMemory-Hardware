import { useQuery } from '@tanstack/react-query';
import { AlarmClock, MessageCircleHeart, NotebookPen, Smile, Wind } from 'lucide-react';
import { medsApi } from '../../api/medications';
import { MOODS } from '../../api/wellbeing';
import { useAuth } from '../../auth/AuthContext';
import { LinkButton } from '../../components/Button';
import Card from '../../components/Card';
import InvitationsInbox from '../../components/InvitationsInbox';
import QueryState from '../../components/QueryState';
import { TileLink } from '../../components/ui';
import { nextPendingDose } from '../../components/medications/doseSummary';
import { formatDay, time12 } from '../../components/medications/medFormat';
import { ConnectionPending, useOwnPatient, useWellbeingToday } from './OwnPatient';
import { TodayDoses, UpcomingDoses } from './Pages';

function greeting(d = new Date()) {
  const h = d.getHours();
  return h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening';
}

/** The next reminder: the first dose still due today, otherwise the next upcoming one. */
function NextReminder({ pid }) {
  const today = useQuery({ queryKey: ['doses', pid, 'today'], queryFn: () => medsApi.doses(pid), refetchInterval: 60_000 });
  const upcoming = useQuery({ queryKey: ['doses', pid, 'upcoming'], queryFn: () => medsApi.upcoming(pid, 5) });
  const dueToday = today.data ? nextPendingDose(today.data.doses) : null;
  const later = Array.isArray(upcoming.data) ? upcoming.data.find((d) => d.local_date !== today.data?.today) : null;
  const next = dueToday || later;
  if (!today.data && !upcoming.data) return null;
  return (
    <section aria-label="Next reminder" className="rounded-2xl bg-brand-700 p-6 text-white">
      <div className="flex items-center gap-4">
        <span className="flex h-14 w-14 shrink-0 items-center justify-center rounded-2xl bg-white/15">
          <AlarmClock className="h-7 w-7" aria-hidden="true" />
        </span>
        <div>
          <p className="text-lg text-brand-100">Next reminder</p>
          {next ? (
            <p className="text-3xl font-bold">
              {time12(next.local_time)}
              {!dueToday && <span className="ml-2 text-xl font-semibold text-brand-100">{formatDay(next.local_date)}</span>}
              <span className="block text-xl font-semibold text-white">
                {next.medication_name || 'Your medicine'}{next.dose_text ? ` — ${next.dose_text}` : ''}
              </span>
            </p>
          ) : (
            <p className="text-2xl font-semibold">No more medicines scheduled.</p>
          )}
        </div>
      </div>
    </section>
  );
}

function MoodPrompt({ pid }) {
  const today = useWellbeingToday(pid);
  const mood = today.data?.mood_today?.mood;
  const m = mood ? MOODS[mood - 1] : null;
  return (
    <Card title="How are you feeling today?" icon={Smile}>
      {m ? (
        <p className="text-xl text-slate-700">
          You said you feel <strong>{m.label.toLowerCase()}</strong> today <span aria-hidden="true">{m.face}</span>. You can change it at any time.
        </p>
      ) : (
        <p className="text-xl text-slate-700">Tap below to tell us how you feel. It only takes a moment.</p>
      )}
      <LinkButton className="mt-4 min-h-14 text-xl" to="/patient/mood">{m ? 'Change my answer' : 'Check in now'}</LinkButton>
    </Card>
  );
}

export default function PatientHome() {
  const { user } = useAuth();
  const { query, own } = useOwnPatient();

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-4xl font-bold text-slate-900">Hello, {user.name.split(' ')[0]}</h1>
        <p className="mt-1 text-xl text-slate-600">
          {greeting()}. Today is {new Date().toLocaleDateString(undefined, { weekday: 'long', day: 'numeric', month: 'long' })}.
        </p>
      </div>
      <InvitationsInbox />
      <QueryState query={query} label="Loading…">
        {() => own ? (
          <>
            <NextReminder pid={own.id} />
            <TodayDoses pid={own.id} />
            <MoodPrompt pid={own.id} />
            <Card title="Family voice messages" icon={MessageCircleHeart}>
              <p className="text-xl text-slate-700">
                Voice messages from your family play on your reminder device at medicine time.
              </p>
              <LinkButton variant="secondary" className="mt-4 min-h-14 text-xl" to="/patient/voice-messages">About family messages</LinkButton>
            </Card>
            <section aria-label="Quick links" className="grid gap-4 md:grid-cols-2">
              <TileLink to="/patient/journal" icon={NotebookPen} title="My journal" text="Write or speak your thoughts" />
              <TileLink to="/patient/breathing" icon={Wind} tone="accent" title="Breathing exercise" text="A few calm, slow breaths" />
            </section>
            <UpcomingDoses pid={own.id} />
          </>
        ) : (
          <ConnectionPending />
        )}
      </QueryState>
    </div>
  );
}
