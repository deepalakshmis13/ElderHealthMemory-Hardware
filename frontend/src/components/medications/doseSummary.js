/** Counts for a list of doses from GET /doses. "Taken" is always *reported* taken. */
export function summarizeDoses(doses = []) {
  const s = { total: doses.length, taken: 0, missed: 0, skipped: 0, pending: 0 };
  for (const d of doses) {
    if (d.status === 'taken') s.taken += 1;
    else if (d.status === 'missed') s.missed += 1;
    else if (d.status === 'skipped') s.skipped += 1;
    else s.pending += 1;
  }
  return s;
}

/** The next dose still to come today (not yet taken / skipped / missed), or null. */
export function nextPendingDose(doses = []) {
  return doses.find((d) => !['taken', 'skipped', 'missed'].includes(d.status)) || null;
}

export function doseSummaryText(s) {
  if (!s.total) return 'No doses scheduled today';
  const parts = [`${s.taken} of ${s.total} reported taken`];
  if (s.missed) parts.push(`${s.missed} missed`);
  if (s.pending) parts.push(`${s.pending} still to come`);
  return parts.join(' · ');
}
