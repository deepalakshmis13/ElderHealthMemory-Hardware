import { useState } from 'react';
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom';
import { useAuth } from '../../auth/AuthContext';
import { homeFor } from '../../auth/roles';
import Alert from '../../components/Alert';
import Button from '../../components/Button';
import TextField, { PasswordField } from '../../components/TextField';
import AuthShell from './AuthShell';

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export function validateLogin({ email, password }) {
  const errors = {};
  if (!email.trim()) errors.email = 'Enter your email address';
  else if (!EMAIL_RE.test(email.trim())) errors.email = 'Enter a valid email address';
  if (!password) errors.password = 'Enter your password';
  return errors;
}

export default function Login() {
  const { status, user, login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [form, setForm] = useState({ email: '', password: '' });
  const [errors, setErrors] = useState({});
  const [formError, setFormError] = useState('');
  const [submitting, setSubmitting] = useState(false);

  if (status === 'authenticated') return <Navigate to={homeFor(user.account_type)} replace />;

  const update = (field) => (e) => {
    setForm((f) => ({ ...f, [field]: e.target.value }));
    setErrors((errs) => ({ ...errs, [field]: undefined }));
  };

  async function handleSubmit(e) {
    e.preventDefault();
    setFormError('');
    const found = validateLogin(form);
    setErrors(found);
    if (Object.keys(found).length) return;

    setSubmitting(true);
    try {
      const signedInUser = await login(form.email.trim(), form.password);
      const from = location.state && location.state.from;
      const home = homeFor(signedInUser.account_type);
      const allowed = from && (from.startsWith(home) || from.startsWith('/invite'));
      navigate(allowed ? from : home, { replace: true });
    } catch (err) {
      setFormError(err.message || 'Sign-in failed. Please try again.');
      setSubmitting(false);
    }
  }

  return (
    <AuthShell title="Sign in" subtitle="Welcome back. Please enter your details.">
      <form onSubmit={handleSubmit} noValidate className="space-y-5">
        <Alert>{formError}</Alert>
        <TextField
          label="Email address"
          type="email"
          name="email"
          autoComplete="email"
          inputMode="email"
          value={form.email}
          onChange={update('email')}
          error={errors.email}
        />
        <PasswordField
          name="password"
          autoComplete="current-password"
          value={form.password}
          onChange={update('password')}
          error={errors.password}
        />
        <Button type="submit" fullWidth loading={submitting}>
          {submitting ? 'Signing in…' : 'Sign in'}
        </Button>
      </form>
      <p className="mt-8 text-center text-lg text-slate-700">
        New here?{' '}
        <Link to="/register" className="font-semibold text-brand-700 underline underline-offset-4">
          Create an account
        </Link>
      </p>
    </AuthShell>
  );
}
