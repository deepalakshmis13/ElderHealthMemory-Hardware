import { useQuery } from '@tanstack/react-query';
import { NavLink, Outlet, useLocation, useNavigate, useParams } from 'react-router-dom';
import { patientsApi } from '../api/patients';
import QueryState from '../components/QueryState';
import { Breadcrumbs } from '../components/ui';
import { formatDate } from '../components/format';

/**
 * Header + secondary navigation (tabs) for one patient. `tabs`: [{ path, label, end?, show?(patient) }]
 * relative to `base(patientId)`. Child routes render in the Outlet and reuse the cached patient query.
 */
export function Workspace({ base, rootCrumb, tabs, switcherFilter }) {
  const { patientId } = useParams();
  const location = useLocation();
  const navigate = useNavigate();
  const root = base(patientId);
  const query = useQuery({ queryKey: ['patient', patientId], queryFn: () => patientsApi.get(patientId) });
  const list = useQuery({ queryKey: ['patients'], queryFn: patientsApi.list });
  const others = (Array.isArray(list.data) ? list.data : []).filter(switcherFilter);

  const suffix = location.pathname.slice(root.length); // keep the current tab when switching patient

  return (
    <QueryState query={query} label="Loading patient…">
      {(patient) => {
        const visible = tabs.filter((t) => !t.show || t.show(patient));
        const current = visible.find((t) => (t.path ? suffix === `/${t.path}` : suffix === '' || suffix === '/'));
        return (
          <div className="space-y-6">
            <div>
              <Breadcrumbs items={[rootCrumb, { label: patient.full_name, to: root }, ...(current?.path ? [{ label: current.label }] : [])]} />
              <div className="flex flex-wrap items-end justify-between gap-4">
                <div className="flex items-center gap-4">
                  <span className="flex h-14 w-14 shrink-0 items-center justify-center rounded-2xl bg-brand-50 text-xl font-bold text-brand-700" aria-hidden="true">
                    {patient.full_name.split(/\s+/).slice(0, 2).map((w) => w[0]).join('').toUpperCase()}
                  </span>
                  <div>
                    <h1 className="text-3xl font-bold text-slate-900">{patient.full_name}</h1>
                    <p className="text-base text-slate-600">
                      {patient.age} years · born {formatDate(patient.date_of_birth)}
                      {patient.my_access.role === 'guardian' && patient.my_access.relationship && ` · your ${patient.my_access.relationship.toLowerCase()}`}
                    </p>
                  </div>
                </div>
                {others.length > 1 && (
                  <div>
                    <label htmlFor="patient-switch" className="mb-1 block text-sm font-semibold text-slate-700">Switch patient</label>
                    <select
                      id="patient-switch"
                      value={patientId}
                      onChange={(e) => navigate(`${base(e.target.value)}${suffix}`)}
                      className="block min-h-12 rounded-xl border border-slate-300 bg-white px-4 py-2 text-lg focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-200"
                    >
                      {others.map((p) => <option key={p.id} value={p.id}>{p.full_name}</option>)}
                    </select>
                  </div>
                )}
              </div>
            </div>
            <nav aria-label="Patient sections" className="-mx-4 overflow-x-auto px-4 sm:mx-0 sm:overflow-visible sm:px-0">
              <ul className="flex min-w-max gap-1.5 rounded-2xl border border-slate-200 bg-white p-1.5 sm:min-w-0 sm:flex-wrap">
                {visible.map((t) => (
                  <li key={t.label}>
                    <NavLink
                      to={t.path ? `${root}/${t.path}` : root}
                      end={!t.path}
                      className={({ isActive }) =>
                        `inline-flex min-h-11 items-center gap-2 whitespace-nowrap rounded-xl px-3.5 text-base font-semibold transition
                         focus-visible:outline focus-visible:outline-2 focus-visible:outline-brand-600
                         ${isActive ? 'bg-brand-600 text-white' : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'}`}
                    >
                      {t.icon && <t.icon className="h-4 w-4" aria-hidden="true" />}
                      {t.label}
                    </NavLink>
                  </li>
                ))}
              </ul>
            </nav>
            <Outlet />
          </div>
        );
      }}
    </QueryState>
  );
}
