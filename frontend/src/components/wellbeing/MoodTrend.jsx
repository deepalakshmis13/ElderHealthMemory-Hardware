import { MOODS } from '../../api/wellbeing';

const COLORS = { 1: 'bg-rose-300', 2: 'bg-amber-300', 3: 'bg-slate-300', 4: 'bg-emerald-300', 5: 'bg-emerald-500' };

function dayLabel(iso) {
  return new Date(`${iso}T00:00:00`).toLocaleDateString(undefined, { weekday: 'short', day: 'numeric' });
}

/** 14 days of mood as simple bars, plus the same data as a table for screen readers. */
export default function MoodTrend({ days }) {
  return (
    <figure>
      <div className="flex h-40 items-end gap-1 sm:gap-2" aria-hidden="true">
        {days.map((d) => (
          <div key={d.local_date} className="flex flex-1 flex-col items-center justify-end gap-1">
            {d.mood ? (
              <div className={`w-full rounded-t-md ${COLORS[d.mood]}`} style={{ height: `${d.mood * 20}%` }}
                title={`${dayLabel(d.local_date)}: ${MOODS[d.mood - 1].label}`} />
            ) : (
              <div className="w-full border-b-2 border-dashed border-slate-200" />
            )}
          </div>
        ))}
      </div>
      <div className="mt-1 flex gap-1 sm:gap-2" aria-hidden="true">
        {days.map((d, i) => (
          <span key={d.local_date} className="flex-1 text-center text-xs text-slate-500">
            {i % 2 === days.length % 2 ? dayLabel(d.local_date) : ''}
          </span>
        ))}
      </div>
      <figcaption className="mt-2 text-base text-slate-600">
        Taller bar = better mood (1 very low … 5 very good). A dashed line means no check-in that day.
      </figcaption>
      <table className="sr-only">
        <caption>Mood check-ins, last 14 days</caption>
        <thead><tr><th>Day</th><th>Mood</th></tr></thead>
        <tbody>
          {days.map((d) => (
            <tr key={d.local_date}><td>{dayLabel(d.local_date)}</td><td>{d.mood ? MOODS[d.mood - 1].label : 'No check-in'}</td></tr>
          ))}
        </tbody>
      </table>
    </figure>
  );
}
