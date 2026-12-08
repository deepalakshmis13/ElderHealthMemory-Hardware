/** Rounded white surface with an optional title row (icon, title, actions). */
export default function Card({ title, icon: Icon, actions, children, className = '', description }) {
  return (
    <section className={`rounded-2xl border border-slate-200 bg-white p-5 sm:p-6 ${className}`}>
      {(title || actions) && (
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          {title && (
            <div className="flex items-center gap-3">
              {Icon && (
                <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-brand-50 text-brand-700">
                  <Icon className="h-5 w-5" aria-hidden="true" />
                </span>
              )}
              <div>
                <h2 className="text-xl font-semibold text-slate-900">{title}</h2>
                {description && <p className="text-base text-slate-600">{description}</p>}
              </div>
            </div>
          )}
          {actions}
        </div>
      )}
      {children}
    </section>
  );
}
