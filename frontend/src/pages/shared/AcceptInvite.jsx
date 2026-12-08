import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { invitationsApi } from '../../api/invitations';
import { useAuth } from '../../auth/AuthContext';
import { homeFor } from '../../auth/roles';
import Alert from '../../components/Alert';
import Button from '../../components/Button';
import Card from '../../components/Card';

function tokenFromHash(hash) {
  return new URLSearchParams((hash || '').replace(/^#/, '')).get('token') || '';
}

/** /invite#token=... : the token stays in the URL fragment, which is never sent to any server. */
export default function AcceptInvite() {
  const { user } = useAuth();
  const qc = useQueryClient();
  const location = useLocation();
  const navigate = useNavigate();
  const [token] = useState(() => tokenFromHash(location.hash));

  // Remove the token from the address bar and history once captured.
  useEffect(() => {
    if (location.hash) navigate(location.pathname, { replace: true });
  }, [location.hash, location.pathname, navigate]);

  const accept = useMutation({
    mutationFn: () => invitationsApi.acceptToken(token),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['patients'] });
      qc.invalidateQueries({ queryKey: ['my-invitations'] });
    },
  });

  const home = homeFor(user.account_type);
  const patientLink = (pid) =>
    user.account_type === 'guardian' ? `/guardian/patients/${pid}` : home;

  return (
    <div className="mx-auto max-w-xl space-y-6">
      <h1 className="text-3xl font-bold text-slate-900">Care team invitation</h1>
      <Card>
        {!token ? (
          <Alert>This invitation link is incomplete. Please open the full link you were sent.</Alert>
        ) : accept.isSuccess ? (
          <div className="space-y-4">
            <Alert kind="success">
              {accept.data.role === 'self'
                ? 'Your account is now linked to your profile.'
                : `You joined ${accept.data.patient_name}’s care team.`}
            </Alert>
            <Link to={patientLink(accept.data.patient_id)} className="inline-flex min-h-12 items-center rounded-xl bg-brand-600 px-5 py-3 text-lg font-semibold text-white">
              Continue
            </Link>
          </div>
        ) : (
          <div className="space-y-4">
            <p className="text-lg text-slate-700">
              You are signed in as <strong className="break-all">{user.email}</strong>. Accept this invitation to join the
              patient’s care team. It only works for the account it was sent to.
            </p>
            {accept.isError && <Alert>{accept.error.message}</Alert>}
            <div className="flex flex-wrap gap-3">
              <Button onClick={() => accept.mutate()} loading={accept.isPending}>
                Accept invitation
              </Button>
              <Link to={home} className="inline-flex min-h-12 items-center px-3 text-lg font-semibold text-brand-700 underline">
                Not now
              </Link>
            </div>
          </div>
        )}
      </Card>
    </div>
  );
}
