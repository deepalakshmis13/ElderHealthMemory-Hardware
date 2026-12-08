import { Bell, LogOut, Settings, ShieldCheck, UserRound } from 'lucide-react';
import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useAuth } from '../../auth/AuthContext';
import { ROLES } from '../../auth/roles';
import Button from '../../components/Button';
import Card from '../../components/Card';
import { formatDate } from '../../components/format';
import { PageHeader } from '../../components/ui';

function Row({ label, children }) {
  return (
    <div className="py-3 sm:grid sm:grid-cols-3 sm:gap-4">
      <dt className="text-base font-semibold text-slate-600">{label}</dt>
      <dd className="mt-1 break-words text-lg text-slate-900 sm:col-span-2 sm:mt-0">{children || <span className="text-slate-500">Not provided</span>}</dd>
    </div>
  );
}

/**
 * Account details for the signed-in user (caretaker "Settings", guardian / patient "My profile").
 * Read-only: the API has no endpoint for changing account details yet.
 */
export default function AccountPage({ title, children }) {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const [signingOut, setSigningOut] = useState(false);
  const role = user.account_type;

  async function signOut() {
    setSigningOut(true);
    try {
      await logout();
    } finally {
      navigate('/login', { replace: true });
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader icon={role === 'caretaker' ? Settings : UserRound} title={title} large={role === 'patient'} />
      {children}
      <Card title="My account" icon={UserRound}>
        <dl className="divide-y divide-slate-100">
          <Row label="Name">{user.name}</Row>
          <Row label="Email">{user.email}</Row>
          <Row label="Phone">{user.phone}</Row>
          <Row label="Account type">{ROLES[role]?.label}</Row>
          <Row label="Member since">{formatDate(user.created_at)}</Row>
        </dl>
        <p className="mt-4 text-base text-slate-600">Changing account details is not available in the app yet.</p>
      </Card>
      {role !== 'patient' && (
        <Card title="Notifications" icon={Bell}>
          <p className="text-lg text-slate-700">
            Alerts appear in this app only, with an unread count in the header. Nothing is sent by email, SMS or phone
            notification yet.
          </p>
          <Link to={`/${role}/alerts`} className="mt-3 inline-block text-lg font-semibold text-brand-700 hover:underline">
            Open {role === 'caretaker' ? 'alerts' : 'notifications'}
          </Link>
        </Card>
      )}
      <Card title="Privacy and sign-in" icon={ShieldCheck}>
        <p className="text-lg text-slate-700">
          You stay signed in on this device until you sign out. Your session is renewed securely in the background.
        </p>
        <Button variant="secondary" className="mt-4" onClick={signOut} loading={signingOut}>
          <LogOut className="h-5 w-5" aria-hidden="true" /> Sign out
        </Button>
      </Card>
    </div>
  );
}
