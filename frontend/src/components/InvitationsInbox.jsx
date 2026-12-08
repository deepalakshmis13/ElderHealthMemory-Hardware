import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { invitationsApi } from '../api/invitations';
import Alert from './Alert';
import Button from './Button';
import Card from './Card';
import { formatDate, PERMISSION_LABELS } from './format';

/** Pending invitations for the signed-in account, with Accept / Decline. Hidden when empty. */
export default function InvitationsInbox() {
  const qc = useQueryClient();
  const [message, setMessage] = useState({ kind: 'success', text: '' });
  const query = useQuery({ queryKey: ['my-invitations'], queryFn: invitationsApi.mine });

  const respond = useMutation({
    mutationFn: ({ id, action }) => (action === 'accept' ? invitationsApi.accept(id) : invitationsApi.decline(id)),
    onSuccess: (data, { action }) => {
      setMessage({
        kind: 'success',
        text: action === 'accept' ? `You joined ${data.patient_name}’s care team.` : 'Invitation declined.',
      });
      qc.invalidateQueries({ queryKey: ['my-invitations'] });
      qc.invalidateQueries({ queryKey: ['patients'] });
    },
    onError: (err) => {
      setMessage({ kind: 'error', text: err.message });
      qc.invalidateQueries({ queryKey: ['my-invitations'] });
    },
  });

  if (query.isError) return <Alert>{`Could not load invitations: ${query.error.message}`}</Alert>;
  const invitations = query.data || [];
  if (!invitations.length) return message.text ? <Alert kind={message.kind}>{message.text}</Alert> : null;

  return (
    <Card title="Invitations waiting for you" className="border-2 border-amber-300 bg-amber-50">
      <div className="space-y-4">
        <Alert kind={message.kind}>{message.text}</Alert>
        <ul className="space-y-4">
          {invitations.map((inv) => {
            const busy = respond.isPending && respond.variables?.id === inv.id;
            const granted = Object.entries(inv.permissions).filter(([k, v]) => v && PERMISSION_LABELS[k]);
            return (
              <li key={inv.id} className="rounded-xl border border-amber-200 bg-white p-4">
                <p className="text-lg text-slate-900">
                  <strong>{inv.invited_by}</strong> invited you to{' '}
                  {inv.role === 'self' ? (
                    <>link your account to your own profile, <strong>{inv.patient_name}</strong>.</>
                  ) : (
                    <>the care team of <strong>{inv.patient_name}</strong>{inv.relationship ? ` (as ${inv.relationship})` : ''}.</>
                  )}
                </p>
                {inv.role === 'guardian' && granted.length > 0 && (
                  <p className="mt-1 text-base text-slate-600">
                    You will be able to: {granted.map(([k]) => PERMISSION_LABELS[k].toLowerCase()).join(', ')}.
                  </p>
                )}
                <p className="mt-1 text-sm text-slate-600">Expires {formatDate(inv.expires_at)}</p>
                <div className="mt-3 flex flex-wrap gap-3">
                  <Button onClick={() => respond.mutate({ id: inv.id, action: 'accept' })} loading={busy && respond.variables?.action === 'accept'} disabled={respond.isPending}>
                    Accept
                  </Button>
                  <Button variant="secondary" onClick={() => respond.mutate({ id: inv.id, action: 'decline' })} disabled={respond.isPending}>
                    Decline
                  </Button>
                </div>
              </li>
            );
          })}
        </ul>
      </div>
    </Card>
  );
}
