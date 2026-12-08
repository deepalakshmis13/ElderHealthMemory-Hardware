import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { medsApi } from '../../api/medications';
import Button from '../Button';
import QueryState from '../QueryState';
import TextField from '../TextField';
import DoseList from './DoseList';
import { addDays, todayIso } from './medFormat';

const SUMMARY = ['taken', 'skipped', 'missed', 'acknowledged'];

/** Read-only dose history for a date range (patient's local dates). */
export default function DoseHistory({ patientId }) {
  const today = todayIso();
  const [range, setRange] = useState({ from: addDays(today, -6), to: today });
  const [draft, setDraft] = useState(range);
  const [error, setError] = useState('');
  const query = useQuery({
    queryKey: ['doses', patientId, range.from, range.to],
    queryFn: () => medsApi.doses(patientId, range.from, range.to),
  });

  function apply(e) {
    e.preventDefault();
    if (!draft.from || !draft.to) return setError('Choose both dates');
    if (draft.to < draft.from) return setError('“To” cannot be before “From”');
    setError('');
    setRange(draft);
  }

  return (
    <div className="space-y-4">
      <form onSubmit={apply} className="flex flex-wrap items-end gap-3" aria-label="History dates">
        <TextField label="From" type="date" value={draft.from} onChange={(e) => setDraft({ ...draft, from: e.target.value })} />
        <TextField label="To" type="date" value={draft.to} onChange={(e) => setDraft({ ...draft, to: e.target.value })} error={error} />
        <Button type="submit" variant="secondary">Show</Button>
      </form>
      <QueryState query={query} label="Loading history…">
        {(data) => {
          const past = data.doses.filter((d) => d.status !== 'scheduled' || d.local_date < data.today);
          const counts = Object.fromEntries(SUMMARY.map((s) => [s, past.filter((d) => d.status === s).length]));
          return (
            <>
              <p className="text-lg text-slate-800" aria-label="History summary">
                {counts.taken} reported taken · {counts.skipped} skipped · {counts.missed} missed
                {counts.acknowledged > 0 && ` · ${counts.acknowledged} seen but not confirmed`}
              </p>
              <DoseList doses={[...data.doses].reverse()} showDate emptyText="No doses in this period." />
            </>
          );
        }}
      </QueryState>
    </div>
  );
}
