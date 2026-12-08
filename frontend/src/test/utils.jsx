import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';
import { AuthProvider } from '../auth/AuthContext';
import AppRoutes from '../routes';

export function jsonResponse(status, body) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
    blob: async () => new Blob([typeof body === 'string' ? body : JSON.stringify(body ?? null)]),
  };
}

/**
 * Stub global fetch. `handlers` maps "METHOD /api/path" to a body/status pair or a function
 * receiving (init) and returning one. Unmatched requests return 404.
 */
export function mockFetch(handlers) {
  const fn = vi.fn(async (url, init = {}) => {
    const path = new URL(url, 'http://localhost').pathname;
    const key = `${init.method || 'GET'} ${path}`;
    let h = handlers[key];
    if (typeof h === 'function') h = await h(init);
    if (!h) return jsonResponse(404, { error: { code: 'not_found', message: 'Not found' } });
    return jsonResponse(h.status ?? 200, h.body);
  });
  vi.stubGlobal('fetch', fn);
  return fn;
}

export const NO_SESSION = {
  status: 401,
  body: { error: { code: 'invalid_refresh', message: 'Session expired. Please log in again.' } },
};

export function makeUser(role = 'caretaker', extra = {}) {
  return {
    id: '65f000000000000000000001',
    name: 'Radha Krishnan',
    email: 'radha@example.com',
    phone: null,
    account_type: role,
    created_at: '2026-12-06T10:00:00Z',
    ...extra,
  };
}

export function session(role = 'caretaker') {
  return { status: 200, body: { access_token: 'tok', token_type: 'bearer', expires_in: 900, user: makeUser(role) } };
}

const ALL_PERMS = {
  view_medications: true, view_adherence: true, view_mood: true, view_journal: true,
  record_voice: true, receive_alerts: true, manage: true,
};

/** A patient as returned by GET /api/patients(/:id). */
export function makePatient(overrides = {}, access = 'caretaker') {
  const accessByRole = {
    caretaker: { role: 'caretaker', relationship: null, permissions: ALL_PERMS, can_manage: true },
    guardian: {
      role: 'guardian', relationship: 'Son', can_manage: false,
      permissions: { ...ALL_PERMS, manage: false, view_mood: false, view_journal: false },
    },
    self: { role: 'self', relationship: null, can_manage: false, permissions: { ...ALL_PERMS, manage: false } },
  };
  return {
    id: 'p1',
    full_name: 'Radha Krishnan',
    preferred_name: null,
    date_of_birth: '1952-04-10',
    age: 74,
    phone: '+91 98400 11223',
    address: '12 Gandhi Road, Chennai',
    timezone: 'Asia/Kolkata',
    language: 'English',
    emergency_contact: { name: 'Vijay Krishnan', relationship: 'Son', phone: '+91 98406 12345' },
    has_linked_account: false,
    created_at: '2026-12-06T10:00:00Z',
    updated_at: '2026-12-06T10:00:00Z',
    my_access: accessByRole[access],
    care_team: access === 'caretaker' ? { guardians: 0, pending_invitations: 0 } : null,
    ...overrides,
  };
}

export function makeInvitation(overrides = {}) {
  return {
    id: 'inv1',
    patient_id: 'p1',
    patient_name: 'Radha Krishnan',
    email: 'vijay@example.com',
    role: 'guardian',
    relationship: 'Son',
    permissions: { view_medications: true, view_adherence: true, view_mood: false, view_journal: false, record_voice: true, receive_alerts: true, manage: false },
    status: 'pending',
    expires_at: '2026-12-13T10:00:00Z',
    created_at: '2026-12-06T10:00:00Z',
    accepted_at: null,
    invited_by: 'Veni Caretaker',
    ...overrides,
  };
}

export const ok = (body, status = 200) => ({ status, body });
export const fail = (status, code, message, details = null) => ({ status, body: { error: { code, message, details } } });

/** Default list endpoints for a signed-in role so dashboards render. */
export function dashboardHandlers(role, { patients = [], invitations = [] } = {}) {
  return {
    'POST /api/auth/refresh': session(role),
    'GET /api/patients': ok(patients),
    'GET /api/invitations/mine': ok(invitations),
  };
}

export function renderApp(route = '/') {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[route]}>
        <AuthProvider>
          <AppRoutes />
        </AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}
