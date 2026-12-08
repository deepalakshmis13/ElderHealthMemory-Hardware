import { Navigate, Outlet, useLocation } from 'react-router-dom';
import { useAuth } from './AuthContext';
import { FullPageSpinner } from '../components/Spinner';

/**
 * Guards a group of routes.
 * - Not signed in  -> /login (remembers where the user was going)
 * - Wrong role     -> /forbidden
 *
 * This is a usability guard only. The real enforcement is on the backend:
 * every protected API route checks the token and role itself.
 */
export default function ProtectedRoute({ roles }) {
  const { status, user } = useAuth();
  const location = useLocation();

  if (status === 'loading') return <FullPageSpinner label="Checking your session…" />;
  if (status !== 'authenticated') {
    // Keep the #fragment so an invitation link survives the sign-in detour.
    return <Navigate to="/login" replace state={{ from: location.pathname + location.hash }} />;
  }
  if (roles && !roles.includes(user.account_type)) {
    return <Navigate to="/forbidden" replace />;
  }
  return <Outlet />;
}
