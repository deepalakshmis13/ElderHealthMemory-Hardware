import { ChevronRight } from 'lucide-react';
import { Link } from 'react-router-dom';

/** Breadcrumb trail: [{label, to?}]; the last item is the current page. */
export function Breadcrumbs({ items }) {
  if (!items || items.length < 2) return null;
  return (
    <nav aria-label="Breadcrumb" className="mb-3">
      <ol className="flex flex-wrap items-center gap-1 text-base text-slate-600">
        {items.map((c, i) => {
          const last = i === items.length - 1;
          return (
            <li key={`${c.label}-${i}`} className="flex items-center gap-1">
              {c.to && !last ? (
                <Link to={c.to} className="rounded font-medium text-brand-700 hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-brand-600">
                  {c.label}
                </Link>
              ) : (
                <span aria-current={last ? 'page' : undefined} className={last ? 'font-semibold text-slate-800' : ''}>{c.label}</span>
              )}
              {!last && <ChevronRight className="h-4 w-4 text-slate-400" aria-hidden="true" />}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

/** Page title block with optional breadcrumbs, subtitle and actions. */
export function PageHeader({ title, subtitle, crumbs, actions, icon: Icon, large = false }) {
  return (
    <div>
      <Breadcrumbs items={crumbs} />
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="flex items-start gap-3">
          {Icon && (
            <span className="mt-1 hidden h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-brand-50 text-brand-700 sm:flex">
              <Icon className="h-6 w-6" aria-hidden="true" />
            </span>
          )}
          <div>
            <h1 className={`${large ? 'text-4xl' : 'text-3xl'} font-bold text-slate-900`}>{title}</h1>
            {subtitle && <p className={`mt-1 ${large ? 'text-xl' : 'text-lg'} text-slate-600`}>{subtitle}</p>}
          </div>
        </div>
        {actions && <div className="flex flex-wrap gap-3">{actions}</div>}
      </div>
    </div>
  );
}

/** Small summary figure. `value` null = unknown (shows a dash, never a made-up number). */
export function StatTile({ icon: Icon, label, value, hint, to, tone = 'brand' }) {
  const tones = {
    brand: 'bg-brand-50 text-brand-700',
    accent: 'bg-accent-100 text-accent-700',
    warn: 'bg-amber-100 text-amber-800',
    danger: 'bg-rose-100 text-rose-800',
  };
  const body = (
    <>
      <div className="flex items-center justify-between gap-3">
        <p className="text-base font-medium text-slate-600">{label}</p>
        {Icon && (
          <span className={`flex h-9 w-9 items-center justify-center rounded-lg ${tones[tone]}`}>
            <Icon className="h-5 w-5" aria-hidden="true" />
          </span>
        )}
      </div>
      <p className="mt-2 text-3xl font-bold text-slate-900">{value ?? '–'}</p>
      {hint && <p className="mt-1 text-sm text-slate-600">{hint}</p>}
    </>
  );
  const cls = 'block rounded-2xl border border-slate-200 bg-white p-5';
  return to ? (
    <Link to={to} className={`${cls} transition hover:border-brand-400 focus-visible:outline focus-visible:outline-2 focus-visible:outline-brand-600`}>
      {body}
    </Link>
  ) : (
    <div className={cls}>{body}</div>
  );
}

/** Dashed placeholder for "nothing here yet". */
export function EmptyState({ icon: Icon, title, children, action }) {
  return (
    <section className="rounded-2xl border-2 border-dashed border-slate-300 bg-white p-6 text-center sm:p-8">
      {Icon && (
        <span className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-full bg-brand-50 text-brand-700">
          <Icon className="h-6 w-6" aria-hidden="true" />
        </span>
      )}
      <h2 className="text-xl font-semibold text-slate-900">{title}</h2>
      {children && <div className="mx-auto mt-2 max-w-xl text-lg text-slate-600">{children}</div>}
      {action && <div className="mt-4 flex justify-center">{action}</div>}
    </section>
  );
}

/** Big tappable tile with icon, title and short text (used for quick links). */
export function TileLink({ to, icon: Icon, title, text, tone = 'brand' }) {
  const tones = { brand: 'bg-brand-50 text-brand-700', accent: 'bg-accent-100 text-accent-700' };
  return (
    <Link
      to={to}
      className="flex min-h-24 items-center gap-4 rounded-2xl border border-slate-200 bg-white p-5 transition hover:border-brand-400 focus-visible:outline focus-visible:outline-2 focus-visible:outline-brand-600"
    >
      {Icon && (
        <span className={`flex h-12 w-12 shrink-0 items-center justify-center rounded-xl ${tones[tone]}`}>
          <Icon className="h-6 w-6" aria-hidden="true" />
        </span>
      )}
      <span className="min-w-0 flex-1">
        <span className="block text-xl font-semibold text-slate-900">{title}</span>
        {text && <span className="block text-base text-slate-600">{text}</span>}
      </span>
      <ChevronRight className="h-5 w-5 shrink-0 text-slate-400" aria-hidden="true" />
    </Link>
  );
}
