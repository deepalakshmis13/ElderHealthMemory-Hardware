import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setAccessToken } from '../api/client';
import { dashboardHandlers, makePatient, mockFetch, ok, renderApp } from '../test/utils';

beforeEach(() => {
  setAccessToken(null);
  window.localStorage.clear();
});
afterEach(() => vi.restoreAllMocks());

const SUMMARY = { 'GET /api/alerts/summary': ok({ unread: 2, active: 2, urgent_active: 0 }) };

async function mainNav() {
  return screen.findByRole('navigation', { name: 'Main' });
}

function hrefs(nav) {
  return within(nav).getAllByRole('link').map((a) => [a.textContent.replace(/, \d+ unread/, '').replace(/\d+$/, '').trim(), a.getAttribute('href')]);
}

describe('caretaker navigation', () => {
  it('groups the sidebar and links every item to a working route', async () => {
    mockFetch({ ...dashboardHandlers('caretaker', { patients: [makePatient()] }), ...SUMMARY });
    renderApp('/caretaker');
    const nav = await mainNav();
    for (const group of ['Workspace', 'Care management', 'Wellbeing & safety', 'Connected care', 'Account']) {
      expect(within(nav).getByRole('group', { name: group })).toBeInTheDocument();
    }
    expect(hrefs(nav)).toEqual([
      ['Overview', '/caretaker'],
      ['Patients', '/caretaker/patients'],
      ['Medicines & Schedules', '/caretaker/medicines'],
      ['Prescription Scanner', '/caretaker/prescriptions'],
      ['Wellbeing', '/caretaker/wellbeing'],
      ['Alerts & Notifications', '/caretaker/alerts'],
      ['Family Voice Reminders', '/caretaker/voice'],
      ['Devices', '/caretaker/devices'],
      ['Care Team', '/caretaker/care-team'],
      ['Settings', '/caretaker/settings'],
    ]);
    expect(within(nav).getByRole('button', { name: /^sign out$/i })).toBeInTheDocument();
    expect(within(nav).getByRole('link', { name: 'Overview' })).toHaveAttribute('aria-current', 'page');
    // unread count from GET /alerts/summary
    expect(await within(nav).findByRole('link', { name: 'Alerts & Notifications, 2 unread' })).toBeInTheDocument();
  });

  it('opens a feature hub, then the patient workspace on the matching tab', async () => {
    mockFetch({
      ...dashboardHandlers('caretaker', { patients: [makePatient(), makePatient({ id: 'p2', full_name: 'Anil Kumar' })] }),
      'GET /api/patients/p1': ok(makePatient()),
      'GET /api/patients/p1/medications': ok([]),
      'GET /api/patients/p1/doses': ok({ today: '2026-12-08', timezone: 'Asia/Kolkata', doses: [] }),
    });
    renderApp('/caretaker/medicines');
    const list = await screen.findByRole('list', { name: 'Choose a patient' });
    expect(within(list).getByRole('link', { name: /Anil Kumar/ })).toHaveAttribute('href', '/caretaker/patients/p2/medications');
    await userEvent.click(within(list).getByRole('link', { name: /Radha Krishnan/ }));
    expect(await screen.findByRole('heading', { level: 1, name: 'Radha Krishnan' })).toBeInTheDocument();
    const tabs = screen.getByRole('navigation', { name: 'Patient sections' });
    expect(within(tabs).getByRole('link', { name: 'Medicines' })).toHaveAttribute('aria-current', 'page');
    expect(within(tabs).getAllByRole('link').map((a) => a.textContent)).toEqual([
      'Overview', 'Medicines', 'Prescriptions', 'Dose History', 'Wellbeing', 'Voice Reminders', 'Devices', 'Care Team',
    ]);
    // patient switcher keeps the current tab
    expect(screen.getByLabelText('Switch patient')).toHaveValue('p1');
  });

  it('renders a nested patient route directly (browser refresh) with breadcrumbs', async () => {
    mockFetch({
      ...dashboardHandlers('caretaker', { patients: [makePatient()] }),
      'GET /api/patients/p1': ok(makePatient()),
      'GET /api/patients/p1/doses': ok({ today: '2026-12-08', timezone: 'Asia/Kolkata', doses: [] }),
    });
    renderApp('/caretaker/patients/p1/doses');
    const crumbs = await screen.findByRole('navigation', { name: 'Breadcrumb' });
    expect(within(crumbs).getByRole('link', { name: 'Patients' })).toHaveAttribute('href', '/caretaker/patients');
    expect(within(crumbs).getByRole('link', { name: 'Radha Krishnan' })).toHaveAttribute('href', '/caretaker/patients/p1');
    expect(within(crumbs).getByText('Dose History')).toHaveAttribute('aria-current', 'page');
    expect(await screen.findByRole('heading', { name: 'Dose history' })).toBeInTheDocument();
  });

  it('opens the alert centre from the header bell', async () => {
    mockFetch({ ...dashboardHandlers('caretaker'), ...SUMMARY, 'GET /api/alerts': ok([]) });
    renderApp('/caretaker');
    await userEvent.click(await screen.findByRole('link', { name: 'Alerts, 2 unread' }));
    expect(await screen.findByRole('heading', { level: 1, name: 'Alerts' })).toBeInTheDocument();
    expect(await screen.findByText('No current alerts. All is well.')).toBeInTheDocument();
  });

  it('shows account settings', async () => {
    mockFetch(dashboardHandlers('caretaker'));
    renderApp('/caretaker/settings');
    expect(await screen.findByRole('heading', { level: 1, name: 'Settings' })).toBeInTheDocument();
    expect(screen.getAllByText('radha@example.com').length).toBeGreaterThan(0);
    expect(screen.getByText(/Nothing is sent by email, SMS or phone notification yet/)).toBeInTheDocument();
  });

  it('collapses the desktop sidebar to icons and remembers it', async () => {
    mockFetch(dashboardHandlers('caretaker'));
    renderApp('/caretaker');
    await userEvent.click(await screen.findByRole('button', { name: 'Collapse sidebar' }));
    expect(screen.getByRole('button', { name: 'Expand sidebar' })).toHaveAttribute('aria-pressed', 'true');
    // labels stay available to screen readers
    expect(within(await mainNav()).getByRole('link', { name: 'Devices' })).toBeInTheDocument();
    expect(window.localStorage.getItem('ehm.sidebar.collapsed')).toBe('1');
  });

  it('opens and closes the mobile navigation drawer', async () => {
    mockFetch(dashboardHandlers('caretaker'));
    renderApp('/caretaker');
    await userEvent.click(await screen.findByRole('button', { name: 'Open navigation' }));
    const drawer = screen.getByRole('dialog', { name: 'Navigation' });
    expect(within(drawer).getByRole('link', { name: 'Devices' })).toHaveAttribute('href', '/caretaker/devices');
    await userEvent.keyboard('{Escape}');
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Navigation' })).toBeNull());
    await userEvent.click(screen.getByRole('button', { name: 'Open navigation' }));
    await userEvent.click(within(screen.getByRole('dialog', { name: 'Navigation' })).getByRole('link', { name: 'Patients' }));
    expect(await screen.findByRole('heading', { level: 1, name: 'Patients' })).toBeInTheDocument();
    expect(screen.queryByRole('dialog', { name: 'Navigation' })).toBeNull();
  });
});

describe('guardian navigation', () => {
  it('hides Wellbeing Updates unless a patient shares mood or journal', async () => {
    mockFetch(dashboardHandlers('guardian', { patients: [makePatient({}, 'guardian')] }));
    renderApp('/guardian');
    const nav = await mainNav();
    await waitFor(() => expect(within(nav).getByRole('link', { name: 'Linked Patients' })).toBeInTheDocument());
    expect(hrefs(nav)).toEqual([
      ['Home', '/guardian'],
      ['Linked Patients', '/guardian/patients'],
      ['Medicines & Adherence', '/guardian/medicines'],
      ['Record Voice Messages', '/guardian/voice'],
      ['Notifications', '/guardian/alerts'],
      ['My Profile', '/guardian/profile'],
    ]);
  });

  it('shows Wellbeing Updates when permitted, and tabs follow permissions', async () => {
    const patient = makePatient({}, 'guardian');
    patient.my_access.permissions = { ...patient.my_access.permissions, view_mood: true, record_voice: false };
    mockFetch({
      ...dashboardHandlers('guardian', { patients: [patient] }),
      'GET /api/patients/p1': ok(patient),
      'GET /api/patients/p1/doses': ok({ today: '2026-12-08', timezone: 'Asia/Kolkata', doses: [] }),
    });
    renderApp('/guardian/patients/p1');
    const nav = await mainNav();
    expect(await within(nav).findByRole('link', { name: 'Wellbeing Updates' })).toHaveAttribute('href', '/guardian/wellbeing');
    const tabs = await screen.findByRole('navigation', { name: 'Patient sections' });
    expect(within(tabs).getAllByRole('link').map((a) => a.textContent)).toEqual(['Overview', 'Medicines', 'Wellbeing']);
  });
});

describe('patient navigation', () => {
  it('groups the senior sidebar with no alert links', async () => {
    mockFetch(dashboardHandlers('patient', { patients: [makePatient({}, 'self')] }));
    renderApp('/patient/profile');
    const nav = await mainNav();
    expect(hrefs(nav).map(([, h]) => h)).toEqual([
      '/patient', '/patient/medicines', '/patient/schedule', '/patient/history', '/patient/mood', '/patient/journal',
      '/patient/breathing', '/patient/message', '/patient/voice-messages', '/patient/care-team', '/patient/profile',
    ]);
    expect(screen.queryByRole('link', { name: /Alerts/ })).toBeNull();
    expect(within(nav).getByRole('link', { name: 'My Profile' })).toHaveAttribute('aria-current', 'page');
  });

  it('keeps every page reachable while the care team is not connected', async () => {
    mockFetch(dashboardHandlers('patient'));
    renderApp('/patient/breathing');
    expect(await screen.findByRole('heading', { level: 1, name: 'Breathing Exercises' })).toBeInTheDocument();
    expect(await screen.findByText('Your care team is not connected yet')).toBeInTheDocument();
    expect(within(await mainNav()).getByRole('link', { name: 'Today’s Schedule' })).toBeInTheDocument();
  });
});
