import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { useParams } from 'react-router-dom';
import { patientsApi } from '../../api/patients';
import { MOODS, wellbeingApi } from '../../api/wellbeing';
import Alert from '../../components/Alert';
import Button from '../../components/Button';
import Card from '../../components/Card';
import QueryState from '../../components/QueryState';
import { formatDate } from '../../components/format';
import JournalList from '../../components/wellbeing/JournalList';
import MoodTrend from '../../components/wellbeing/MoodTrend';

function FlagCard({ pid, flag, onChanged }) {
  const [note, setNote] = useState('');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const urgent = flag.severity === 'urgent';
  const open = flag.status === 'open';

  async function review() {
    setError('');
    setSaving(true);
    try {
      await wellbeingApi.review(pid, flag.id, note.trim());
      await onChanged();
    } catch (e) {
      setError(e.message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <li className={`space-y-3 rounded-2xl border-2 p-4 ${!open ? 'border-slate-200 bg-slate-50' : urgent ? 'border-rose-300 bg-rose-50' : 'border-amber-300 bg-amber-50'}`}>
      <div className="flex flex-wrap items-center gap-3">
        <span className={`rounded-full px-3 py-1 text-sm font-bold ${!open ? 'bg-slate-200 text-slate-700' : urgent ? 'bg-rose-700 text-white' : 'bg-amber-200 text-amber-900'}`}>
          {!open ? 'Reviewed' : urgent ? 'Please contact soon' : 'Worth a check-in'}
        </span>
        <h3 className="text-xl font-semibold text-slate-900">{flag.title}</h3>
      </div>
      <p className="text-lg text-slate-800">{flag.explanation}</p>
      <details>
        <summary className="cursor-pointer text-base font-semibold text-brand-700">Why am I seeing this?</summary>
        <ul className="mt-2 list-disc pl-6 text-base text-slate-700">
          {flag.evidence.map((e, i) => <li key={i}>{e.date ? `${formatDate(e.date)}: ` : ''}{e.detail}</li>)}
        </ul>
        <p className="mt-2 text-sm text-slate-600">Rule {flag.rule_id}. This is a simple automatic check, not a medical assessment.</p>
      </details>
      {open ? (
        <div className="space-y-2">
          <label className="block text-base text-slate-800">
            What did you do? (optional)
            <input className="mt-1 w-full rounded-xl border-2 border-slate-300 p-2 text-lg" value={note} maxLength={500}
              onChange={(e) => setNote(e.target.value)} placeholder="e.g. Called her, she is fine" />
          </label>
          <Button variant="secondary" onClick={review} loading={saving}>Mark as reviewed</Button>
          <Alert>{error}</Alert>
        </div>
      ) : (
        <p className="text-base text-slate-600">
          Reviewed {formatDate(flag.reviewed_at)}{flag.review_note ? `: “${flag.review_note}”` : ''}
        </p>
      )}
    </li>
  );
}

function Stat({ label, value }) {
  return (
    <div className="rounded-2xl bg-slate-50 p-4">
      <p className="text-base text-slate-600">{label}</p>
      <p className="text-2xl font-bold text-slate-900">{value}</p>
    </div>
  );
}

/** Caretaker (with concern prompts) and guardian (`view_mood`, optionally `view_journal`) view. */
export default function WellbeingOverview() {
  const { patientId: pid } = useParams();
  const qc = useQueryClient();
  const patient = useQuery({ queryKey: ['patient', pid], queryFn: () => patientsApi.get(pid) });
  const perms = patient.data?.my_access.permissions;
  const canMood = !!perms?.view_mood || !!patient.data?.my_access.can_manage;
  const canJournal = !!perms?.view_journal || !!patient.data?.my_access.can_manage;
  const overview = useQuery({ queryKey: ['wellbeing', pid, 'overview'], queryFn: () => wellbeingApi.overview(pid), enabled: canMood });
  const journal = useQuery({ queryKey: ['wellbeing', pid, 'journal'], queryFn: () => wellbeingApi.journal(pid), enabled: canJournal });
  const moods = useQuery({ queryKey: ['wellbeing', pid, 'moods'], queryFn: () => wellbeingApi.moods(pid, 14), enabled: canMood });
  const refresh = () => qc.invalidateQueries({ queryKey: ['wellbeing', pid] });

  return (
    <div className="space-y-6">
      <QueryState query={patient}>
        {(p) => (
          <>
            <h2 className="text-2xl font-bold text-slate-900">Wellbeing{p.preferred_name ? `: ${p.preferred_name}` : ''}</h2>
            {!canMood ? (
              <Alert kind="info">You do not have permission to see mood check-ins for this patient. The caretaker can change this.</Alert>
            ) : (
              <QueryState query={overview}>
                {(o) => {
                  const open = o.flags.filter((f) => f.status === 'open');
                  return (
                    <>
                      <Alert kind="info">{o.disclaimer}</Alert>
                      {o.flags_visible && (
                        <Card title={open.length ? `Needs your attention (${open.length})` : 'Needs your attention'}>
                          {o.flags.length ? (
                            <ul className="space-y-4">
                              {o.flags.map((f) => <FlagCard key={f.id} pid={pid} flag={f} onChanged={refresh} />)}
                            </ul>
                          ) : (
                            <p className="text-lg text-slate-700">Nothing needs attention right now.</p>
                          )}
                        </Card>
                      )}
                      <Card title="Mood over the last 14 days">
                        <MoodTrend days={o.days} />
                        <div className="mt-4 grid gap-3 sm:grid-cols-3">
                          <Stat label="Check-ins in the last 7 days" value={o.checkins_7d} />
                          <Stat label="Average mood (7 days)"
                            value={o.average_7d ? `${o.average_7d} – ${MOODS[Math.round(o.average_7d) - 1].label}` : '–'} />
                          <Stat label="Last check-in" value={o.last_checkin_date ? formatDate(o.last_checkin_date) : 'Never'} />
                          <Stat label="Breathing exercises (7 days)" value={o.breathing_7d} />
                          <Stat label="Kind messages listened to (7 days)" value={o.messages_7d} />
                        </div>
                      </Card>
                      <QueryState query={moods}>
                        {(list) => list.some((m) => m.note) && (
                          <Card title="Notes with check-ins">
                            <ul className="space-y-2">
                              {list.filter((m) => m.note).map((m) => (
                                <li key={m.id} className="text-lg text-slate-800">
                                  <span className="font-semibold">{formatDate(m.local_date)} ({m.label}):</span> {m.note}
                                </li>
                              ))}
                            </ul>
                          </Card>
                        )}
                      </QueryState>
                    </>
                  );
                }}
              </QueryState>
            )}
            {canJournal ? (
              <Card title="Journal entries shared with you">
                <QueryState query={journal}>
                  {(entries) => (
                    <JournalList pid={pid} entries={entries}
                      emptyText="The patient has not shared any journal entries with you. Private entries are never shown." />
                  )}
                </QueryState>
              </Card>
            ) : (
              <p className="text-base text-slate-600">You do not have permission to read shared journal entries.</p>
            )}
          </>
        )}
      </QueryState>
    </div>
  );
}
