import { ChevronRight } from 'lucide-react';
import { Link } from 'react-router-dom';
import { formatDate } from './format';

export function initialsOf(name = '') {
  return name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join('');
}

/** Patient summary card linking to `to`. `children` adds extra lines (e.g. today's doses). */
export default function PatientCard({ patient, to, children }) {
  const team = patient.care_team;
  return (
    <li>
      <Link
        to={to}
        className="group flex h-full gap-4 rounded-2xl border border-slate-200 bg-white p-5 transition hover:border-brand-400 focus-visible:outline focus-visible:outline-2 focus-visible:outline-brand-600"
      >
        <span className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-brand-50 text-lg font-bold text-brand-700" aria-hidden="true">
          {initialsOf(patient.full_name)}
        </span>
        <span className="min-w-0 flex-1">
          <span className="block text-xl font-semibold text-slate-900">{patient.full_name}</span>
          <span className="mt-0.5 block text-base text-slate-600">
            {patient.age} years · born {formatDate(patient.date_of_birth)}
          </span>
          {patient.my_access.role === 'guardian' && patient.my_access.relationship && (
            <span className="mt-0.5 block text-base text-slate-600">You are their {patient.my_access.relationship.toLowerCase()}</span>
          )}
          {team && (
            <span className="mt-2 block text-sm text-slate-700">
              {team.guardians} guardian{team.guardians === 1 ? '' : 's'}
              {team.pending_invitations > 0 && ` · ${team.pending_invitations} pending invitation${team.pending_invitations === 1 ? '' : 's'}`}
              {patient.has_linked_account && ' · patient account linked'}
            </span>
          )}
          {children}
        </span>
        <ChevronRight className="mt-1 h-5 w-5 shrink-0 text-slate-400 group-hover:text-brand-600" aria-hidden="true" />
      </Link>
    </li>
  );
}
