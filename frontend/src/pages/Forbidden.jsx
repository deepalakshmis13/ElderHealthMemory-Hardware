import { Link } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext';
import { homeFor } from '../auth/roles';

export default function Forbidden() {
  const { user } = useAuth();
  return (
    <div className="flex min-h-screen flex-col items-center justify-center gap-4 px-4 text-center">
      <h1 className="text-3xl font-bold text-slate-900">You don’t have access to this page</h1>
      <p className="text-lg text-slate-600">This page is for a different type of account.</p>
      <Link
        to={user ? homeFor(user.account_type) : '/login'}
        className="rounded-xl bg-brand-600 px-5 py-3 text-lg font-semibold text-white hover:bg-brand-700"
      >
        Go to my home page
      </Link>
    </div>
  );
}
