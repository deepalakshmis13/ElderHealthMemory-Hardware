import { useState } from 'react';
import { Link, Navigate, useNavigate } from 'react-router-dom';
import { useAuth } from '../../auth/AuthContext';
import { ROLES, homeFor } from '../../auth/roles';
import Alert from '../../components/Alert';
import Button from '../../components/Button';
import TextField, { PasswordField } from '../../components/TextField';
import AuthShell from './AuthShell';

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const PHONE_RE = /^\+?[0-9][0-9 -]{6,19}$/;

const EMPTY = { name: '', email: '', phone: '', password: '', confirm: '', account_type: '' };

/** Mirrors the backend rules so users get instant feedback; the backend re-validates everything. */
export function validateRegister(form) {
  const errors = {};
  if (!form.name.trim()) errors.name = 'Enter your full name';
  else if (form.name.trim().length > 100) errors.name = 'Name must be 100 characters or fewer';
  if (!form.email.trim()) errors.email = 'Enter your email address';
  else if (!EMAIL_RE.test(form.email.trim())) errors.email = 'Enter a valid email address';
  if (form.phone.trim() && !PHONE_RE.test(form.phone.trim())) {
    errors.phone = 'Enter a valid phone number, e.g. +91 98400 11223';
  }
  if (!form.account_type) errors.account_type = 'Choose how you will use the app';
  if (form.password.length < 8) errors.password = 'Use at least 8 characters';
  else if (form.password.length > 128) errors.password = 'Use 128 characters or fewer';
  else if (!/[A-Za-z]/.test(form.password) || !/[0-9]/.test(form.password)) {
    errors.password = 'Include at least one letter and one number';
  } else if (form.password.trim() !== form.password) {
    errors.password = 'Password must not start or end with a space';
  }
  if (form.confirm !== form.password) errors.confirm = 'Passwords do not match';
  return errors;
}

export default function Register() {
  const { status, user, register } = useAuth();
  const navigate = useNavigate();
  const [form, setForm] = useState(EMPTY);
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
    const found = validateRegister(form);
    setErrors(found);
    if (Object.keys(found).length) return;

    setSubmitting(true);
    try {
      const created = await register({
        name: form.name.trim(),
        email: form.email.trim(),
        phone: form.phone.trim() || null,
        password: form.password,
        account_type: form.account_type,
      });
      navigate(homeFor(created.account_type), { replace: true });
    } catch (err) {
      // Show backend field errors next to the matching inputs
      if (err.details && Array.isArray(err.details)) {
        const fieldErrors = {};
        for (const d of err.details) if (d.field) fieldErrors[d.field] = d.message;
        setErrors(fieldErrors);
      }
      if (err.code === 'email_taken') setErrors((errs) => ({ ...errs, email: err.message }));
      setFormError(err.message || 'Could not create the account. Please try again.');
      setSubmitting(false);
    }
  }

  return (
    <AuthShell title="Create your account" subtitle="It takes about a minute.">
      <form onSubmit={handleSubmit} noValidate className="space-y-5">
        <Alert>{formError}</Alert>

        <fieldset>
          <legend className="mb-2 text-base font-semibold text-slate-800">I am a…</legend>
          <div className="grid gap-3" role="radiogroup" aria-describedby={errors.account_type ? 'role-error' : undefined}>
            {Object.values(ROLES).map((role) => {
              const selected = form.account_type === role.value;
              return (
                <label
                  key={role.value}
                  className={`flex cursor-pointer items-start gap-3 rounded-xl border-2 bg-white p-4 transition
                    ${selected ? 'border-brand-600 ring-4 ring-brand-100' : 'border-slate-300 hover:border-brand-200'}`}
                >
                  <input
                    type="radio"
                    name="account_type"
                    value={role.value}
                    checked={selected}
                    onChange={update('account_type')}
                    className="mt-1 h-5 w-5 accent-brand-600"
                  />
                  <span>
                    <span className="block text-lg font-semibold text-slate-900">{role.label}</span>
                    <span className="block text-sm text-slate-600">{role.description}</span>
                  </span>
                </label>
              );
            })}
          </div>
          {errors.account_type && (
            <p id="role-error" className="mt-1.5 text-sm font-medium text-red-700">
              {errors.account_type}
            </p>
          )}
        </fieldset>

        <TextField label="Full name" name="name" autoComplete="name" value={form.name} onChange={update('name')} error={errors.name} />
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
        <TextField
          label="Phone number (optional)"
          type="tel"
          name="phone"
          autoComplete="tel"
          value={form.phone}
          onChange={update('phone')}
          error={errors.phone}
        />
        <PasswordField
          name="password"
          autoComplete="new-password"
          value={form.password}
          onChange={update('password')}
          error={errors.password}
          hint="At least 8 characters, with a letter and a number."
        />
        <PasswordField
          label="Confirm password"
          name="confirm"
          autoComplete="new-password"
          value={form.confirm}
          onChange={update('confirm')}
          error={errors.confirm}
        />
        <Button type="submit" fullWidth loading={submitting}>
          {submitting ? 'Creating account…' : 'Create account'}
        </Button>
      </form>
      <p className="mt-8 text-center text-lg text-slate-700">
        Already have an account?{' '}
        <Link to="/login" className="font-semibold text-brand-700 underline underline-offset-4">
          Sign in
        </Link>
      </p>
    </AuthShell>
  );
}
