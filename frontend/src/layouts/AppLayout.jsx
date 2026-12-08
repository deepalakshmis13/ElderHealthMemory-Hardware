import { useQuery } from '@tanstack/react-query';
import { Bell, ChevronDown, LogOut, Menu, PanelLeftClose, PanelLeftOpen, UserRound, X } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import { alertsApi } from '../api/alerts';
import { patientsApi } from '../api/patients';
import { useAuth } from '../auth/AuthContext';
import { ROLES, homeFor } from '../auth/roles';
import BrandMark from '../components/BrandMark';
import { Spinner } from '../components/Spinner';
import { NAV, PROFILE_PATH } from '../navigation/nav';

const COLLAPSE_KEY = 'ehm.sidebar.collapsed';
const hasAlerts = (role) => role === 'caretaker' || role === 'guardian';

function useAlertSummary(role) {
  return useQuery({
    queryKey: ['alerts', 'summary'],
    queryFn: alertsApi.summary,
    refetchInterval: 60_000,
    enabled: hasAlerts(role),
  });
}

function initials(name = '') {
  return name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join('') || '?';
}

/** Header bell: unread count, red when something urgent is open (caretakers and guardians). */
function AlertsLink({ role }) {
  const q = useAlertSummary(role);
  const unread = q.data?.unread ?? 0;
  const urgent = q.data?.urgent_active ?? 0;
  const label = `Alerts, ${unread} unread${urgent ? `, ${urgent} urgent` : ''}`;
  return (
    <Link
      to={`/${role}/alerts`}
      aria-label={label}
      title={label}
      className={`relative inline-flex h-11 items-center gap-2 rounded-xl border px-3 text-base font-semibold transition
        focus-visible:outline focus-visible:outline-2 focus-visible:outline-brand-600
        ${urgent ? 'border-rose-300 bg-rose-50 text-rose-800' : 'border-slate-200 bg-white text-slate-700 hover:border-brand-400 hover:text-brand-700'}`}
    >
      <Bell className="h-5 w-5" aria-hidden="true" />
      <span className="hidden sm:inline">Alerts</span>
      {unread > 0 && (
        <span aria-hidden="true"
          className={`min-w-6 rounded-full px-1.5 text-center text-sm font-bold text-white ${urgent ? 'bg-rose-700' : 'bg-brand-600'}`}>
          {unread > 99 ? '99+' : unread}
        </span>
      )}
    </Link>
  );
}

function UserMenu({ user, onSignOut, signingOut }) {
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  const location = useLocation();
  useEffect(() => setOpen(false), [location.pathname]);
  useEffect(() => {
    if (!open) return undefined;
    const onDown = (e) => ref.current && !ref.current.contains(e.target) && setOpen(false);
    const onKey = (e) => e.key === 'Escape' && setOpen(false);
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  const role = ROLES[user.account_type]?.label;
  return (
    <div className="relative" ref={ref}>
      <button
        type="button"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={`Account menu for ${user.name}`}
        onClick={() => setOpen((o) => !o)}
        className="flex h-11 items-center gap-2 rounded-xl px-1.5 text-left hover:bg-slate-100 focus-visible:outline focus-visible:outline-2 focus-visible:outline-brand-600 sm:px-2"
      >
        <span className="flex h-9 w-9 items-center justify-center rounded-full bg-accent-100 text-sm font-bold text-accent-900" aria-hidden="true">
          {initials(user.name)}
        </span>
        <span className="hidden leading-tight md:block">
          <span className="block max-w-[12rem] truncate text-base font-semibold text-slate-900">{user.name}</span>
          <span className="block text-sm text-slate-600">{role}</span>
        </span>
        <ChevronDown className="hidden h-4 w-4 text-slate-500 md:block" aria-hidden="true" />
      </button>
      {open && (
        <div role="menu" className="absolute right-0 z-40 mt-2 w-64 rounded-2xl border border-slate-200 bg-white p-2 shadow-lg">
          <div className="border-b border-slate-100 px-3 pb-2 pt-1">
            <p className="truncate font-semibold text-slate-900">{user.name}</p>
            <p className="truncate text-sm text-slate-600">{user.email}</p>
          </div>
          <Link role="menuitem" to={PROFILE_PATH[user.account_type]}
            className="mt-1 flex min-h-11 items-center gap-3 rounded-xl px-3 text-base text-slate-800 hover:bg-slate-100">
            <UserRound className="h-5 w-5 text-slate-500" aria-hidden="true" />
            {user.account_type === 'caretaker' ? 'Settings' : 'My profile'}
          </Link>
          <button role="menuitem" type="button" onClick={onSignOut} disabled={signingOut}
            className="flex min-h-11 w-full items-center gap-3 rounded-xl px-3 text-base text-slate-800 hover:bg-slate-100">
            {signingOut ? <Spinner /> : <LogOut className="h-5 w-5 text-slate-500" aria-hidden="true" />}
            Sign out
          </button>
        </div>
      )}
    </div>
  );
}

function SideNav({ role, collapsed, onSignOut, signingOut, idPrefix }) {
  const alerts = useAlertSummary(role);
  const patients = useQuery({ queryKey: ['patients'], queryFn: patientsApi.list, enabled: role === 'guardian' });
  const ctx = { patients: Array.isArray(patients.data) ? patients.data : [] };
  const unread = alerts.data?.unread ?? 0;
  const urgent = alerts.data?.urgent_active ?? 0;
  const big = role === 'patient';

  return (
    <nav aria-label="Main" className="flex flex-col gap-5 px-3 py-4">
      {NAV[role].map((group) => {
        const items = group.items.filter((it) => !it.when || it.when(ctx));
        const isAccount = group.section === 'Account';
        const headingId = `${idPrefix}-${group.section.replace(/\W+/g, '-').toLowerCase()}`;
        return (
          <div key={group.section} role="group" aria-labelledby={headingId}>
            <p id={headingId}
              className={`mb-1.5 px-3 text-xs font-bold uppercase tracking-wider text-slate-500 ${collapsed ? 'sr-only' : ''}`}>
              {group.section}
            </p>
            <ul className="space-y-1">
              {items.map((it) => {
                const Icon = it.icon;
                const count = it.badge === 'alerts' ? unread : 0;
                return (
                  <li key={it.to}>
                    <NavLink
                      to={it.to}
                      end={it.end}
                      title={collapsed ? it.label : undefined}
                      aria-label={count > 0 ? `${it.label}, ${count} unread${urgent ? `, ${urgent} urgent` : ''}` : undefined}
                      className={({ isActive }) =>
                        `group relative flex items-center gap-3 rounded-xl px-3 font-medium transition
                         focus-visible:outline focus-visible:outline-2 focus-visible:outline-brand-600
                         ${big ? 'min-h-14 text-lg' : 'min-h-11 text-base'} ${collapsed ? 'justify-center' : ''}
                         ${isActive ? 'bg-brand-50 font-semibold text-brand-800' : 'text-slate-700 hover:bg-slate-100 hover:text-slate-900'}`}
                    >
                      {({ isActive }) => (
                        <>
                          {isActive && <span className="absolute inset-y-2 left-0 w-1 rounded-full bg-brand-600" aria-hidden="true" />}
                          <Icon className={`h-5 w-5 shrink-0 ${isActive ? 'text-brand-700' : 'text-slate-500 group-hover:text-slate-700'}`} aria-hidden="true" />
                          <span className={collapsed ? 'sr-only' : 'flex-1'}>{it.label}</span>
                          {count > 0 && (
                            <span aria-hidden="true"
                              className={`rounded-full px-2 text-center text-xs font-bold leading-5 text-white
                                ${urgent ? 'bg-rose-700' : 'bg-brand-600'} ${collapsed ? 'absolute right-1 top-1' : ''}`}>
                              {count > 99 ? '99+' : count}
                            </span>
                          )}
                        </>
                      )}
                    </NavLink>
                  </li>
                );
              })}
              {isAccount && (
                <li>
                  <button
                    type="button"
                    onClick={onSignOut}
                    disabled={signingOut}
                    title={collapsed ? 'Sign out' : undefined}
                    className={`flex w-full items-center gap-3 rounded-xl px-3 font-medium text-slate-700 transition hover:bg-slate-100
                      focus-visible:outline focus-visible:outline-2 focus-visible:outline-brand-600
                      ${big ? 'min-h-14 text-lg' : 'min-h-11 text-base'} ${collapsed ? 'justify-center' : ''}`}
                  >
                    {signingOut ? <Spinner /> : <LogOut className="h-5 w-5 shrink-0 text-slate-500" aria-hidden="true" />}
                    <span className={collapsed ? 'sr-only' : ''}>Sign Out</span>
                  </button>
                </li>
              )}
            </ul>
          </div>
        );
      })}
    </nav>
  );
}

/** Shell for signed-in pages: header (brand, alerts, account), role sidebar, content. */
export default function AppLayout() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const role = user.account_type;
  const [signingOut, setSigningOut] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(() => {
    try { return window.localStorage.getItem(COLLAPSE_KEY) === '1'; } catch { return false; }
  });
  const menuButton = useRef(null);
  const drawer = useRef(null);

  useEffect(() => {
    try { window.localStorage.setItem(COLLAPSE_KEY, collapsed ? '1' : '0'); } catch { /* storage unavailable */ }
  }, [collapsed]);

  // Close the mobile drawer when navigating, and on Escape.
  useEffect(() => setMobileOpen(false), [location.pathname]);
  useEffect(() => {
    if (!mobileOpen) return undefined;
    drawer.current?.querySelector('a,button')?.focus();
    const onKey = (e) => e.key === 'Escape' && setMobileOpen(false);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('keydown', onKey);
      menuButton.current?.focus();
    };
  }, [mobileOpen]);

  async function handleLogout() {
    setSigningOut(true);
    try {
      await logout();
    } finally {
      navigate('/login', { replace: true });
    }
  }

  if (!NAV[role]) return <Outlet />;

  return (
    <div className="min-h-screen bg-slate-50">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-50 focus:rounded-xl focus:bg-white focus:px-4 focus:py-2 focus:font-semibold focus:text-brand-700">
        Skip to content
      </a>
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur">
        <div className="flex h-16 items-center gap-2 px-3 sm:px-5">
          <button
            ref={menuButton}
            type="button"
            className="inline-flex h-11 w-11 items-center justify-center rounded-xl text-slate-700 hover:bg-slate-100 focus-visible:outline focus-visible:outline-2 focus-visible:outline-brand-600 lg:hidden"
            aria-label="Open navigation"
            aria-expanded={mobileOpen}
            aria-controls="mobile-nav"
            onClick={() => setMobileOpen(true)}
          >
            <Menu className="h-6 w-6" aria-hidden="true" />
          </button>
          <button
            type="button"
            className="hidden h-11 w-11 items-center justify-center rounded-xl text-slate-600 hover:bg-slate-100 focus-visible:outline focus-visible:outline-2 focus-visible:outline-brand-600 lg:inline-flex"
            aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            aria-pressed={collapsed}
            onClick={() => setCollapsed((c) => !c)}
          >
            {collapsed ? <PanelLeftOpen className="h-5 w-5" aria-hidden="true" /> : <PanelLeftClose className="h-5 w-5" aria-hidden="true" />}
          </button>
          <Link to={homeFor(role)} className="flex min-w-0 items-center gap-2.5 rounded-xl px-1 focus-visible:outline focus-visible:outline-2 focus-visible:outline-brand-600">
            <BrandMark className="h-9 w-9 shrink-0" />
            <span className="truncate text-lg font-bold text-brand-800">Elder Health Memory</span>
          </Link>
          <div className="ml-auto flex items-center gap-2 sm:gap-3">
            {hasAlerts(role) && <AlertsLink role={role} />}
            <UserMenu user={user} onSignOut={handleLogout} signingOut={signingOut} />
          </div>
        </div>
      </header>

      <div className="flex">
        <aside
          aria-label="Sidebar"
          className={`sticky top-16 hidden h-[calc(100vh-4rem)] shrink-0 overflow-y-auto border-r border-slate-200 bg-white transition-[width] lg:block
            ${collapsed ? 'w-20' : role === 'patient' ? 'w-80' : 'w-72'}`}
        >
          <SideNav role={role} collapsed={collapsed} onSignOut={handleLogout} signingOut={signingOut} idPrefix="side" />
        </aside>

        {mobileOpen && (
          <div className="fixed inset-0 z-40 lg:hidden" id="mobile-nav">
            <div className="absolute inset-0 bg-slate-900/40" aria-hidden="true" onClick={() => setMobileOpen(false)} />
            <div ref={drawer} role="dialog" aria-modal="true" aria-label="Navigation"
              className="absolute inset-y-0 left-0 flex w-[86%] max-w-sm flex-col overflow-y-auto bg-white shadow-xl">
              <div className="flex h-16 items-center justify-between border-b border-slate-200 px-4">
                <span className="flex items-center gap-2.5">
                  <BrandMark className="h-8 w-8" />
                  <span className="font-bold text-brand-800">Elder Health Memory</span>
                </span>
                <button type="button" onClick={() => setMobileOpen(false)} aria-label="Close navigation"
                  className="inline-flex h-11 w-11 items-center justify-center rounded-xl text-slate-700 hover:bg-slate-100">
                  <X className="h-6 w-6" aria-hidden="true" />
                </button>
              </div>
              <SideNav role={role} collapsed={false} onSignOut={handleLogout} signingOut={signingOut} idPrefix="drawer" />
            </div>
          </div>
        )}

        <main id="main" className={`min-w-0 flex-1 ${role === 'patient' ? 'senior' : ''}`}>
          <div className="mx-auto max-w-6xl px-4 py-6 sm:px-6 sm:py-8 lg:px-8">
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  );
}
