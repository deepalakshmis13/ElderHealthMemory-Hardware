import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setAccessToken } from '../api/client';
import { dashboardHandlers, makePatient, mockFetch, ok, renderApp } from '../test/utils';

beforeEach(() => setAccessToken(null));
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function alert(o = {}) {
  return {
    id: 'a1', patient_id: 'p1', patient_name: 'Radha Krishnan', type: 'missed_dose', severity: 'warning',
    title: 'Missed dose', message: "Radha Krishnan's 08:00 dose of Metformin was not recorded.", status: 'open',
    read: false, acknowledged: false, acknowledged_by_name: null, acknowledged_at: null, resolved_at: null,
    resolved_automatically: false, resolution_note: null, local_date: '2026-12-07', local_time: '08:00',
    created_at: '2026-12-07T03:30:00Z', updated_at: '2026-12-07T03:30:00Z',
    actions: ['read', 'acknowledge', 'resolve', 'dismiss'], link: '/caretaker/patients/p1/medications', ...o,
  };
}

const HELP = alert({
  id: 'h1', type: 'help_request', severity: 'urgent', title: 'Asked to talk to someone',
  message: 'Radha pressed “I need to talk to someone”. Please contact them soon.',
  actions: ['read', 'acknowledge', 'resolve'], link: '/caretaker/patients/p1/wellbeing',
});

/** mockFetch matches on path only, so GET /api/alerts is routed by its ?status= here. */
function mockAlerts(role, { active = [], closed = [], summary, extra = {} } = {}) {
  const fn = mockFetch({
    ...dashboardHandlers(role, { patients: [makePatient({}, role)] }),
    'GET /api/alerts/summary': ok(summary || { unread: 0, active: 0, urgent_active: 0 }),
    ...extra,
  });
  const inner = fn.getMockImplementation();
  fn.mockImplementation(async (url, init = {}) => {
    if ((init.method || 'GET') === 'GET' && new URL(url, 'http://localhost').pathname === '/api/alerts') {
      const status = new URL(url, 'http://localhost').searchParams.get('status');
      return new Response(JSON.stringify(status === 'closed' ? closed : active), {
        status: 200, headers: { 'Content-Type': 'application/json' },
      });
    }
    return inner(url, init);
  });
  return fn;
}

const posted = (fetch, suffix) => fetch.mock.calls.find(([u, i]) => u.endsWith(suffix) && i?.method === 'POST');

describe('Header alert badge', () => {
  it('shows the unread and urgent counts and opens the alert centre', async () => {
    mockAlerts('caretaker', { active: [HELP], summary: { unread: 3, active: 4, urgent_active: 1 } });
    renderApp('/caretaker');
    const link = await screen.findByRole('link', { name: 'Alerts, 3 unread, 1 urgent' });
    expect(link).toHaveTextContent('3');
    await userEvent.click(link);
    expect(await screen.findByRole('heading', { name: 'Alerts' })).toBeInTheDocument();
  });

  it('is not shown to the patient', async () => {
    mockFetch(dashboardHandlers('patient', { patients: [makePatient({}, 'self')] }));
    renderApp('/patient');
    await screen.findByRole('heading', { name: /Hello/ });
    expect(screen.queryByRole('link', { name: /^Alerts/ })).toBeNull();
  });
});

describe('Alert centre (caretaker)', () => {
  it('lists urgent help requests clearly, with severity, patient, time and status', async () => {
    mockAlerts('caretaker', { active: [HELP, alert()] });
    renderApp('/caretaker/alerts');
    const items = within(await screen.findByRole('list', { name: 'Current alerts' })).getAllByRole('listitem');
    expect(items[0]).toHaveAccessibleName(/Urgent: Asked to talk to someone, Radha Krishnan, unread/);
    expect(within(items[0]).getByText('Urgent')).toBeInTheDocument();
    expect(within(items[0]).getByText('New')).toBeInTheDocument();
    expect(within(items[0]).getByRole('link', { name: 'See details' })).toHaveAttribute('href', '/caretaker/patients/p1/wellbeing');
    expect(within(items[0]).queryByRole('button', { name: 'Dismiss' })).toBeNull(); // help cannot be dismissed
    expect(within(items[0]).getByText((_, el) => el?.tagName === 'TIME')).toHaveAttribute('datetime', HELP.created_at);
    expect(within(items[1]).getByText('Needs attention')).toBeInTheDocument();
    expect(screen.getByText(/Nothing is sent by email, SMS or phone notification/)).toBeInTheDocument();
  });

  it('acknowledges, resolves with a note, dismisses and marks read', async () => {
    const fetch = mockAlerts('caretaker', {
      active: [alert(), alert({ id: 'a2', title: 'Reminder device offline', type: 'device_offline', link: '/caretaker/devices' })],
      extra: {
        'POST /api/alerts/a1/acknowledge': { status: 204 },
        'POST /api/alerts/a1/resolve': { status: 204 },
        'POST /api/alerts/a2/dismiss': { status: 204 },
        'POST /api/alerts/a2/read': { status: 204 },
        'POST /api/alerts/read-all': ok({ marked: 2 }),
      },
    });
    renderApp('/caretaker/alerts');
    const first = (await screen.findByText(/Missed dose: Radha/)).closest('li');
    await userEvent.click(within(first).getByRole('button', { name: 'I’m handling it' }));
    await waitFor(() => expect(posted(fetch, '/alerts/a1/acknowledge')).toBeTruthy());
    await userEvent.click(within(first).getByRole('button', { name: 'Mark resolved' }));
    await userEvent.type(within(first).getByLabelText(/What was done/), 'Gave it late');
    await userEvent.click(within(first).getByRole('button', { name: 'Confirm resolved' }));
    await waitFor(() => expect(posted(fetch, '/alerts/a1/resolve')).toBeTruthy());
    expect(JSON.parse(posted(fetch, '/alerts/a1/resolve')[1].body)).toEqual({ note: 'Gave it late' });

    const second = screen.getByText(/Reminder device offline: Radha/).closest('li');
    await userEvent.click(within(second).getByRole('button', { name: 'Mark as read' }));
    await waitFor(() => expect(posted(fetch, '/alerts/a2/read')).toBeTruthy());
    await userEvent.click(within(second).getByRole('button', { name: 'Dismiss' }));
    await userEvent.click(within(second).getByRole('button', { name: 'Confirm dismiss' }));
    await waitFor(() => expect(posted(fetch, '/alerts/a2/dismiss')).toBeTruthy());
    expect(JSON.parse(posted(fetch, '/alerts/a2/dismiss')[1].body)).toEqual({ note: null });

    await userEvent.click(screen.getByRole('button', { name: 'Mark all as read' }));
    await waitFor(() => expect(posted(fetch, '/alerts/read-all')).toBeTruthy());
  });

  it('shows server errors (e.g. someone else changed the alert)', async () => {
    mockAlerts('caretaker', {
      active: [alert()],
      extra: { 'POST /api/alerts/a1/acknowledge': { status: 409, body: { error: { code: 'alert_changed', message: 'Someone else changed this alert.' } } } },
    });
    renderApp('/caretaker/alerts');
    await userEvent.click(await screen.findByRole('button', { name: 'I’m handling it' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Someone else changed this alert.');
  });

  it('shows resolved and dismissed alerts in their own tab', async () => {
    mockAlerts('caretaker', {
      active: [],
      closed: [alert({ status: 'resolved', read: true, resolved_at: '2026-12-07T05:00:00Z', resolved_automatically: true,
        resolution_note: 'The device is connected again.', actions: [], title: 'Reminder device offline' })],
    });
    renderApp('/caretaker/alerts');
    expect(await screen.findByText('No current alerts. All is well.')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('tab', { name: 'Resolved and dismissed' }));
    expect(await screen.findByText(/\(automatically\)/)).toBeInTheDocument();
    expect(screen.getByText(/The device is connected again/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Mark resolved' })).toBeNull();
  });

  it('dashboard highlights urgent alerts', async () => {
    mockAlerts('caretaker', { active: [HELP, alert({ read: true })] });
    renderApp('/caretaker');
    const panel = await screen.findByRole('region', { name: 'Alerts' });
    expect(within(panel).getByRole('heading', { level: 2 })).toHaveTextContent('1 urgent · Alerts (2)');
    expect(within(panel).getByText(/Asked to talk to someone/)).toBeInTheDocument();
    expect(within(panel).queryByText(/Missed dose/)).toBeNull(); // read, non-urgent ones are only in the centre
    expect(within(panel).getByRole('link', { name: 'Open all alerts' })).toHaveAttribute('href', '/caretaker/alerts');
  });
});

describe('Alert centre (guardian)', () => {
  it('guardian can only mark as read and is told the caretaker handles alerts', async () => {
    const fetch = mockAlerts('guardian', {
      active: [alert({ actions: ['read'], message: "Radha Krishnan's 08:00 dose of a scheduled medicine was not recorded.",
        link: '/guardian/patients/p1', status: 'acknowledged', acknowledged_by_name: 'Veni' })],
      extra: { 'POST /api/alerts/a1/read': { status: 204 } },
    });
    renderApp('/guardian/alerts');
    expect(await screen.findByText(/The caretaker handles and closes alerts/)).toBeInTheDocument();
    expect(await screen.findByText((_, el) => el?.tagName === 'P' && /Being handled by Veni/.test(el.textContent))).toBeInTheDocument();
    for (const name of ['I’m handling it', 'Mark resolved', 'Dismiss']) {
      expect(screen.queryByRole('button', { name })).toBeNull();
    }
    await userEvent.click(screen.getByRole('button', { name: 'Mark as read' }));
    await waitFor(() => expect(posted(fetch, '/alerts/a1/read')).toBeTruthy());
  });
});
