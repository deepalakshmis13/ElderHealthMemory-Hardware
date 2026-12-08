import BrandMark from '../../components/BrandMark';

/** Responsive frame for sign-in / sign-up: a brand panel on wide screens, single column on phones. */
export default function AuthShell({ title, subtitle, children }) {
  return (
    <div className="flex min-h-screen flex-col bg-slate-50 lg:flex-row">
      <aside className="hidden flex-col justify-between bg-brand-700 p-12 text-white lg:flex lg:w-5/12">
        <div className="flex items-center gap-3">
          <BrandMark className="h-12 w-12" />
          <span className="text-2xl font-bold">Elder Health Memory</span>
        </div>
        <div className="max-w-md">
          <p className="text-3xl font-semibold leading-snug">
            Medicine reminders in a familiar voice, and a care team that stays in the loop.
          </p>
          <ul className="mt-8 space-y-3 text-lg text-brand-100">
            <li>Caretakers manage medicines and schedules</li>
            <li>Family members record voice reminders and get alerts</li>
            <li>Patients get simple, large-button views</li>
          </ul>
        </div>
        <p className="text-sm text-brand-200">This app does not replace medical advice or emergency services.</p>
      </aside>

      <main className="flex flex-1 items-center justify-center px-4 py-10 sm:px-8">
        <div className="w-full max-w-md">
          <div className="mb-8 flex items-center gap-3 lg:hidden">
            <BrandMark className="h-11 w-11" />
            <span className="text-xl font-bold text-brand-900">Elder Health Memory</span>
          </div>
          <h1 className="text-3xl font-bold text-slate-900">{title}</h1>
          {subtitle && <p className="mt-2 text-lg text-slate-600">{subtitle}</p>}
          <div className="mt-8">{children}</div>
        </div>
      </main>
    </div>
  );
}
