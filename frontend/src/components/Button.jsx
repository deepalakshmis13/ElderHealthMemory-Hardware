import { Link } from 'react-router-dom';
import { Spinner } from './Spinner';

const BASE = `inline-flex min-h-12 items-center justify-center gap-2 rounded-xl px-5 py-3 text-lg font-semibold
  transition focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2`;

const VARIANTS = {
  primary:
    'bg-brand-600 text-white hover:bg-brand-700 focus-visible:outline-brand-600 disabled:bg-brand-600/60',
  secondary:
    'bg-white text-brand-700 border border-brand-200 hover:border-brand-500 hover:bg-brand-50 focus-visible:outline-brand-600',
  ghost: 'text-slate-700 hover:bg-slate-100 focus-visible:outline-slate-500',
  accent: 'bg-accent-100 text-accent-900 hover:bg-accent-200 focus-visible:outline-accent-600',
};

export default function Button({
  children,
  variant = 'primary',
  loading = false,
  fullWidth = false,
  className = '',
  type = 'button',
  disabled,
  ...props
}) {
  return (
    <button
      type={type}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      className={`${BASE} disabled:cursor-not-allowed ${VARIANTS[variant]} ${fullWidth ? 'w-full' : ''} ${className}`}
      {...props}
    >
      {loading && <Spinner />}
      {children}
    </button>
  );
}

/** A router link styled like a Button. */
export function LinkButton({ to, variant = 'primary', className = '', children, ...props }) {
  return (
    <Link to={to} className={`${BASE} ${VARIANTS[variant]} ${className}`} {...props}>
      {children}
    </Link>
  );
}
