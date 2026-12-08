import { useQuery } from '@tanstack/react-query';
import { HeartHandshake } from 'lucide-react';
import { patientsApi } from '../../api/patients';
import { wellbeingApi } from '../../api/wellbeing';
import InvitationsInbox from '../../components/InvitationsInbox';
import QueryState from '../../components/QueryState';

/** The patient account's own profile (membership role "self"), or undefined while not linked. */
export function useOwnPatient() {
  const query = useQuery({ queryKey: ['patients'], queryFn: patientsApi.list });
  const own = Array.isArray(query.data) ? query.data.find((p) => p.my_access.role === 'self') : undefined;
  return { query, own };
}

/** GET /wellbeing/today for the patient's own profile (message, today's mood, breathing, help numbers). */
export function useWellbeingToday(pid) {
  return useQuery({ queryKey: ['wellbeing', pid, 'today'], queryFn: () => wellbeingApi.today(pid), enabled: !!pid });
}

export function ConnectionPending({ compact = false }) {
  return (
    <section className="rounded-2xl border-2 border-dashed border-brand-200 bg-white p-6">
      <div className="flex items-start gap-4">
        <span className="hidden h-12 w-12 shrink-0 items-center justify-center rounded-full bg-brand-50 text-brand-700 sm:flex">
          <HeartHandshake className="h-6 w-6" aria-hidden="true" />
        </span>
        <div>
          <h2 className="text-2xl font-semibold text-slate-900">Your care team is not connected yet</h2>
          <p className="mt-2 text-xl text-slate-600">
            {compact
              ? 'This page will work as soon as your caretaker links your account.'
              : 'Your caretaker will send you an invitation. When it arrives, it will appear on this page.'}
          </p>
        </div>
      </div>
    </section>
  );
}

/**
 * Renders `children(own)` once the account is linked to its profile. Until then it shows a
 * friendly "not connected yet" message and any waiting invitation (which links the account).
 * Every patient feature needs the linked profile: the server has no data for an unlinked account.
 */
export function OwnPatient({ children }) {
  const { query, own } = useOwnPatient();
  return (
    <QueryState query={query} label="Loading…">
      {() => (own ? children(own) : (
        <div className="space-y-6">
          <InvitationsInbox />
          <ConnectionPending compact />
        </div>
      ))}
    </QueryState>
  );
}
