import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  CalendarClock, HeartHandshake, History, MessageCircleHeart, NotebookPen, Phone, Pill, Smile, Sun, UserRound, Wind,
} from 'lucide-react';
import { useState } from 'react';
import { medsApi } from '../../api/medications';
import { wellbeingApi } from '../../api/wellbeing';
import Alert from '../../components/Alert';
import Card from '../../components/Card';
import PatientProfile from '../../components/PatientProfile';
import QueryState from '../../components/QueryState';
import { PageHeader } from '../../components/ui';
import DoseHistory from '../../components/medications/DoseHistory';
import DoseList from '../../components/medications/DoseList';
import MedicationList from '../../components/medications/MedicationList';
import BreathingExercise from '../../components/wellbeing/BreathingExercise';
import JournalComposer from '../../components/wellbeing/JournalComposer';
import JournalList from '../../components/wellbeing/JournalList';
import AccountPage from '../shared/AccountPage';
import { OwnPatient, useOwnPatient, useWellbeingToday } from './OwnPatient';
import { KindMessage, MoodCheckIn, TalkToSomeone } from './Wellbeing';

const HOME = { label: 'Home', to: '/patient' };

function SeniorPage({ title, icon, subtitle, children }) {
  return (
    <div className="space-y-6">
      <PageHeader large icon={icon} title={title} subtitle={subtitle} crumbs={[HOME, { label: title }]} />
      <OwnPatient>{children}</OwnPatient>
    </div>
  );
}

const DONE_MESSAGES = {
  taken: 'Thank you. Recorded as taken.',
  skipped: 'Recorded as skipped. Your caretaker can see this.',
  snoozed: 'OK. We will remind you again in 10 minutes.',
  acknowledged: 'Noted that you saw the reminder. Please tap “I took it” after you take the medicine.',
};

/** Today's doses with the patient's own large buttons (I took it / skip / remind me). */
export function TodayDoses({ pid, title = 'Today’s medicines' }) {
  const qc = useQueryClient();
  const [done, setDone] = useState('');
  const today = useQuery({ queryKey: ['doses', pid, 'today'], queryFn: () => medsApi.doses(pid), refetchInterval: 60_000 });

  async function record(dose, type) {
    await medsApi.recordEvent(pid, dose.id, type);
    setDone(DONE_MESSAGES[type]);
    await qc.invalidateQueries({ queryKey: ['doses', pid] });
  }

  return (
    <Card title={title} icon={CalendarClock}>
      {done && <div className="mb-4"><Alert kind="success">{done}</Alert></div>}
      <QueryState query={today} label="Loading…">
        {(data) => <DoseList doses={data.doses} onAction={record} selfView emptyText="No medicines scheduled for today." />}
      </QueryState>
    </Card>
  );
}

export function UpcomingDoses({ pid }) {
  const today = useQuery({ queryKey: ['doses', pid, 'today'], queryFn: () => medsApi.doses(pid), refetchInterval: 60_000 });
  const upcoming = useQuery({ queryKey: ['doses', pid, 'upcoming'], queryFn: () => medsApi.upcoming(pid, 5) });
  return (
    <Card title="Coming up next" icon={CalendarClock}>
      <QueryState query={upcoming} label="Loading…">
        {(doses) => (
          <DoseList doses={doses.filter((d) => d.local_date !== today.data?.today)} showDate
            emptyText="Nothing scheduled for tomorrow yet." />
        )}
      </QueryState>
    </Card>
  );
}

export function PatientMedicines() {
  return (
    <SeniorPage title="My Medicines" icon={Pill} subtitle="The medicines your caretaker has set up for you.">
      {(own) => <MedicinesCard pid={own.id} />}
    </SeniorPage>
  );
}

function MedicinesCard({ pid }) {
  const meds = useQuery({ queryKey: ['meds', pid, 'active'], queryFn: () => medsApi.list(pid, 'active') });
  return (
    <Card title="My medicines" icon={Pill}>
      <QueryState query={meds} label="Loading…">
        {(list) => <MedicationList meds={list} showDiscontinued={false} />}
      </QueryState>
      <p className="mt-4 text-lg text-slate-600">To change a medicine or its times, please ask your caretaker.</p>
    </Card>
  );
}

export function PatientSchedule() {
  return (
    <SeniorPage title="Today’s Schedule" icon={CalendarClock} subtitle="Tap a button after each medicine.">
      {(own) => (
        <>
          <TodayDoses pid={own.id} />
          <UpcomingDoses pid={own.id} />
        </>
      )}
    </SeniorPage>
  );
}

export function PatientHistory() {
  return (
    <SeniorPage title="Dose History" icon={History} subtitle="What was recorded for your medicines.">
      {(own) => (
        <Card title="My doses" icon={History}>
          <DoseHistory patientId={own.id} />
        </Card>
      )}
    </SeniorPage>
  );
}

function WithToday({ pid, children }) {
  const today = useWellbeingToday(pid);
  return <QueryState query={today}>{(t) => children(t)}</QueryState>;
}

export function MoodPage() {
  const qc = useQueryClient();
  return (
    <SeniorPage title="Mood Check-in" icon={Smile}>
      {(own) => (
        <WithToday pid={own.id}>
          {(t) => (
            <Card title="How are you feeling today?" icon={Smile}>
              <MoodCheckIn pid={own.id} today={t} onDone={() => qc.invalidateQueries({ queryKey: ['wellbeing', own.id] })} />
            </Card>
          )}
        </WithToday>
      )}
    </SeniorPage>
  );
}

function Journal({ patient }) {
  const qc = useQueryClient();
  const pid = patient.id;
  const [saved, setSaved] = useState('');
  const journal = useQuery({ queryKey: ['wellbeing', pid, 'journal'], queryFn: () => wellbeingApi.journal(pid) });
  const refresh = () => qc.invalidateQueries({ queryKey: ['wellbeing', pid] });
  return (
    <>
      <Card title="My journal" icon={NotebookPen}>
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
      <Card title="My past entries" icon={History}>
        <QueryState query={journal}>
          {(entries) => <JournalList pid={pid} entries={entries} own onChanged={refresh} emptyText="Your entries will appear here." />}
        </QueryState>
      </Card>
    </>
  );
}

export function JournalPage() {
  return (
    <SeniorPage title="Journal & Voice Notes" icon={NotebookPen} subtitle="Write or speak your thoughts. You choose who can see each entry.">
      {(own) => <Journal patient={own} />}
    </SeniorPage>
  );
}

export function BreathingPage() {
  return (
    <SeniorPage title="Breathing Exercises" icon={Wind} subtitle="A few slow breaths can help you feel calm.">
      {(own) => (
        <WithToday pid={own.id}>
          {(t) => (
            <Card title="Breathe slowly" icon={Wind}>
              <BreathingExercise exercises={t.breathing}
                onComplete={(s) => wellbeingApi.activity(own.id, 'breathing', s).catch(() => {})} />
            </Card>
          )}
        </WithToday>
      )}
    </SeniorPage>
  );
}

export function MessagePage() {
  return (
    <SeniorPage title="Daily Positive Message" icon={Sun}>
      {(own) => (
        <WithToday pid={own.id}>
          {(t) => (
            <Card title="A kind word for today" icon={Sun}>
              <KindMessage pid={own.id} message={t.message} />
            </Card>
          )}
        </WithToday>
      )}
    </SeniorPage>
  );
}

export function FamilyVoicePage() {
  return (
    <SeniorPage title="Family Voice Messages" icon={MessageCircleHeart}>
      {() => (
        <Card title="Messages from your family" icon={MessageCircleHeart}>
          <div className="space-y-3 text-xl text-slate-700">
            <p>
              Your family can record short voice messages for you. Your caretaker checks each one, then it plays on your
              reminder device when it is time for your medicine, even without Wi-Fi.
            </p>
            <p className="text-lg text-slate-600">Listening to the messages in this app is not available yet.</p>
          </div>
        </Card>
      )}
    </SeniorPage>
  );
}

export function PatientCareTeam() {
  return (
    <SeniorPage title="My Care Team" icon={HeartHandshake} subtitle="The people looking after you.">
      {(own) => <CareTeamContent patient={own} />}
    </SeniorPage>
  );
}

function CareTeamContent({ patient }) {
  const ec = patient.emergency_contact;
  return (
    <>
      <Card title="My emergency contact" icon={Phone}>
        {ec?.name ? (
          <div className="text-xl text-slate-800">
            <p className="font-semibold">{ec.name}{ec.relationship ? ` (${ec.relationship})` : ''}</p>
            {ec.phone && <a href={`tel:${ec.phone}`} className="mt-1 inline-block text-2xl font-bold text-brand-700 underline">{ec.phone}</a>}
          </div>
        ) : (
          <p className="text-xl text-slate-700">No emergency contact saved yet. Please ask your caretaker to add one.</p>
        )}
      </Card>
      <WithToday pid={patient.id}>
        {(t) => (
          <Card title="Talk to someone" icon={HeartHandshake}>
            <TalkToSomeone pid={patient.id} contacts={t.help_contacts} />
          </Card>
        )}
      </WithToday>
      <p className="text-lg text-slate-600">Your caretaker manages who is on your care team.</p>
    </>
  );
}

export function PatientProfilePage() {
  const { own } = useOwnPatient();
  return (
    <AccountPage title="My Profile">
      {own && (
        <Card title="My details" icon={UserRound}>
          <PatientProfile patient={own} />
          <p className="mt-4 text-lg text-slate-600">To change these details, please ask your caretaker.</p>
        </Card>
      )}
    </AccountPage>
  );
}
