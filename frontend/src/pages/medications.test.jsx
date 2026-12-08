import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setAccessToken } from '../api/client';
import {
  EMPTY_MED, daysText, formToMed, time12, validateMedication, validateSchedule,
} from '../components/medications/medFormat';
import { dashboardHandlers, fail, makePatient, mockFetch, ok, renderApp } from '../test/utils';

beforeEach(() => setAccessToken(null));
afterEach(() => vi.restoreAllMocks());

const bodyOf = (fetch, method, path) => {
  const call = fetch.mock.calls.find(([url, init]) => url.includes(path) && (init?.method || 'GET') === method);
  return call ? JSON.parse(call[1].body) : undefined;
};

function makeMed(overrides = {}) {
  return {
    id: 'm1', patient_id: 'p1', name: 'Metformin', strength: '500 mg', form: 'tablet', dose_amount: 1,
    dose_unit: 'tablet', dose_text: '1 tablet', route: 'oral', instructions: 'After breakfast', notes: null,
    start_date: '2026-01-01', end_date: null, status: 'active', discontinued_at: null, discontinued_reason: null,
    source: 'manual', created_at: '2026-12-01T10:00:00Z', updated_at: '2026-12-01T10:00:00Z',
    schedules: [{ id: 's1', times: ['08:00', '20:00'], days_of_week: [0, 1, 2, 3, 4, 5, 6], start_date: '2026-01-01', end_date: null, status: 'active' }],
    ...overrides,
  };
}

function makeDose(overrides = {}) {
  return {
    id: 'd1', dose_key: 's1|2026-12-06|08:00', patient_id: 'p1', schedule_id: 's1', medication_id: 'm1',
    medication_name: 'Metformin', medication_strength: '500 mg', dose_text: '1 tablet', instructions: 'After breakfast',
    local_date: '2026-12-06', local_time: '08:00', timezone: 'Asia/Kolkata', scheduled_at: '2026-12-06T02:30:00Z',
    status: 'scheduled', status_at: '2026-12-06T00:00:00Z', snooze_count: 0, snoozed_until: null,
    last_report: null, allowed_actions: [], ...overrides,
  };
}

const doseList = (doses) => ok({ timezone: 'Asia/Kolkata', today: '2026-12-06', date_from: '2026-12-06', date_to: '2026-12-06', doses });

// ---------------------------------------------------------------- pure helpers

describe('medication helpers', () => {
  it('validates required medicine fields without inventing values', () => {
    const e = validateMedication(EMPTY_MED);
    expect(Object.keys(e).sort()).toEqual(['dose_amount', 'dose_unit', 'form', 'name', 'route', 'start_date']);
    const filled = { ...EMPTY_MED, name: ' Metformin ', form: 'tablet', dose_amount: '1', dose_unit: 'tablet', route: 'oral', start_date: '2026-01-01' };
    expect(validateMedication(filled)).toEqual({});
    expect(validateMedication({ ...filled, dose_amount: '0' }).dose_amount).toBeTruthy();
    expect(validateMedication({ ...filled, dose_amount: '1.2345' }).dose_amount).toBeTruthy();
    expect(validateMedication({ ...filled, end_date: '2025-12-31' }).end_date).toMatch(/before the start/);
    expect(formToMed(filled)).toEqual({
      name: 'Metformin', strength: null, form: 'tablet', dose_amount: 1, dose_unit: 'tablet', route: 'oral',
      instructions: null, notes: null, start_date: '2026-01-01', end_date: null,
    });
  });

  it('validates schedules', () => {
    const base = { times: ['08:00'], days_of_week: [0], start_date: '2026-12-01', end_date: '' };
    expect(validateSchedule(base)).toEqual({});
    expect(validateSchedule({ ...base, times: [] }).times).toBeTruthy();
    expect(validateSchedule({ ...base, times: ['08:00', '08:00'] }).times).toMatch(/twice/);
    expect(validateSchedule({ ...base, times: ['25:00'] }).times).toBeTruthy();
    expect(validateSchedule({ ...base, days_of_week: [] }).days_of_week).toBeTruthy();
    expect(validateSchedule({ ...base, end_date: '2026-11-01' }).end_date).toBeTruthy();
  });

  it('formats days and times', () => {
    expect(daysText([0, 1, 2, 3, 4, 5, 6])).toBe('Every day');
    expect(daysText([0, 2, 4])).toBe('Mon, Wed, Fri');
    expect(time12('08:00')).toBe('8:00 AM');
    expect(time12('00:30')).toBe('12:30 AM');
    expect(time12('21:15')).toBe('9:15 PM');
  });
});

// ---------------------------------------------------------------- caretaker

function caretakerHandlers(extra = {}) {
  const patient = makePatient();
  return {
    ...dashboardHandlers('caretaker', { patients: [patient] }),
    'GET /api/patients/p1': ok(patient),
    'GET /api/patients/p1/medications': ok([
      makeMed(),
      makeMed({ id: 'm2', name: 'Atenolol', strength: '25 mg', status: 'discontinued', discontinued_at: '2026-12-02T10:00:00Z', discontinued_reason: 'Doctor stopped it', schedules: [] }),
    ]),
    'GET /api/patients/p1/doses': doseList([makeDose({ allowed_actions: ['taken', 'skipped'] })]),
    'GET /api/alerts': ok([]),
    ...extra,
  };
}

describe('caretaker medicines page', () => {
  it('shows active and discontinued medicines separately', async () => {
    mockFetch(caretakerHandlers());
    renderApp('/caretaker/patients/p1/medications');
    const current = await screen.findByRole('list', { name: 'Current medicines' });
    expect(within(current).getByText('Metformin')).toBeInTheDocument();
    expect(within(current).getByText('8:00 AM, 8:00 PM')).toBeInTheDocument();
    const stopped = screen.getByRole('list', { name: 'Discontinued medicines' });
    expect(within(stopped).getByText('Atenolol')).toBeInTheDocument();
    expect(within(stopped).getByText(/Doctor stopped it/)).toBeInTheDocument();
    expect(within(stopped).queryByRole('button', { name: 'Edit' })).toBeNull();
  });

  it('validates, then creates a medicine with exactly the entered values', async () => {
    const fetch = mockFetch(caretakerHandlers({ 'POST /api/patients/p1/medications': ok(makeMed({ id: 'm3', name: 'Amlodipine' }), 201) }));
    renderApp('/caretaker/patients/p1/medications');
    await userEvent.click(await screen.findByRole('button', { name: '+ Add medicine' }));
    const form = screen.getByRole('form', { name: 'Medicine details' });
    await userEvent.click(within(form).getByRole('button', { name: 'Save medicine' }));
    expect(within(form).getByText('Please fix the highlighted fields.')).toBeInTheDocument();
    expect(fetch.mock.calls.some(([u, i]) => i?.method === 'POST' && u.includes('/medications'))).toBe(false);

    await userEvent.type(within(form).getByLabelText('Medicine name'), 'Amlodipine');
    await userEvent.type(within(form).getByLabelText('Strength (optional)'), '5 mg');
    await userEvent.selectOptions(within(form).getByLabelText('Form'), 'tablet');
    await userEvent.selectOptions(within(form).getByLabelText('How it is taken'), 'oral');
    await userEvent.type(within(form).getByLabelText('Amount per dose'), '1');
    await userEvent.selectOptions(within(form).getByLabelText('Unit'), 'tablet');
    await userEvent.type(within(form).getByLabelText('Start date'), '2026-12-01');
    await userEvent.click(within(form).getByRole('button', { name: 'Save medicine' }));
    expect(await screen.findByText(/Amlodipine added/)).toBeInTheDocument();
    expect(bodyOf(fetch, 'POST', '/patients/p1/medications')).toEqual({
      name: 'Amlodipine', strength: '5 mg', form: 'tablet', dose_amount: 1, dose_unit: 'tablet', route: 'oral',
      instructions: null, notes: null, start_date: '2026-12-01', end_date: null,
    });
  });

  it('shows server validation errors', async () => {
    mockFetch(caretakerHandlers({
      'POST /api/patients/p1/medications': fail(409, 'duplicate_medication', 'This patient already has an active medication with this name and strength.'),
    }));
    renderApp('/caretaker/patients/p1/medications');
    await userEvent.click(await screen.findByRole('button', { name: '+ Add medicine' }));
    const form = screen.getByRole('form', { name: 'Medicine details' });
    await userEvent.type(within(form).getByLabelText('Medicine name'), 'Metformin');
    await userEvent.selectOptions(within(form).getByLabelText('Form'), 'tablet');
    await userEvent.selectOptions(within(form).getByLabelText('How it is taken'), 'oral');
    await userEvent.type(within(form).getByLabelText('Amount per dose'), '1');
    await userEvent.selectOptions(within(form).getByLabelText('Unit'), 'tablet');
    await userEvent.type(within(form).getByLabelText('Start date'), '2026-12-01');
    await userEvent.click(within(form).getByRole('button', { name: 'Save medicine' }));
    expect(await within(form).findByText(/already has an active medication/)).toBeInTheDocument();
  });

  it('adds a schedule with several times on selected weekdays', async () => {
    const fetch = mockFetch(caretakerHandlers({ 'POST /api/patients/p1/schedules': ok({}, 201) }));
    renderApp('/caretaker/patients/p1/medications');
    await userEvent.click(await screen.findByRole('button', { name: '+ Add times' }));
    const form = screen.getByRole('form', { name: 'Schedule for Metformin' });
    await userEvent.click(within(form).getByRole('button', { name: '+ Add time' }));
    const t2 = within(form).getByLabelText('Dose time 2');
    await userEvent.type(t2, '20:30');
    for (const day of ['Saturday', 'Sunday']) await userEvent.click(within(form).getByRole('button', { name: day }));
    expect(within(form).getByRole('button', { name: 'Saturday' })).toHaveAttribute('aria-pressed', 'false');
    await userEvent.click(within(form).getByRole('button', { name: 'Save times' }));
    expect(await screen.findByText('Times added.')).toBeInTheDocument();
    expect(bodyOf(fetch, 'POST', '/patients/p1/schedules')).toMatchObject({
      medication_id: 'm1', times: ['08:00', '20:30'], days_of_week: [0, 1, 2, 3, 4], grace_minutes: 60,
    });
  });

  it('discontinues after confirmation and keeps history wording', async () => {
    const fetch = mockFetch(caretakerHandlers({ 'POST /api/patients/p1/medications/m1/discontinue': ok(makeMed({ status: 'discontinued' })) }));
    renderApp('/caretaker/patients/p1/medications');
    await userEvent.click(await screen.findByRole('button', { name: 'Discontinue' }));
    const box = screen.getByRole('group', { name: 'Discontinue medicine' });
    expect(within(box).getByText(/Past doses stay in the history/)).toBeInTheDocument();
    await userEvent.type(within(box).getByLabelText('Reason (optional)'), 'Side effects');
    await userEvent.click(within(box).getByRole('button', { name: 'Yes, discontinue' }));
    expect(await screen.findByText(/Its dose history is kept/)).toBeInTheDocument();
    expect(bodyOf(fetch, 'POST', '/medications/m1/discontinue')).toEqual({ reason: 'Side effects' });
  });

  it('pauses a schedule', async () => {
    const fetch = mockFetch(caretakerHandlers({ 'PATCH /api/patients/p1/schedules/s1': ok({}) }));
    renderApp('/caretaker/patients/p1/medications');
    await userEvent.click(await screen.findByRole('button', { name: 'Pause' }));
    expect(await screen.findByText('Schedule paused.')).toBeInTheDocument();
    expect(bodyOf(fetch, 'PATCH', '/schedules/s1')).toEqual({ status: 'paused' });
  });

  it('records a caregiver-reported dose', async () => {
    const fetch = mockFetch(caretakerHandlers({ 'POST /api/patients/p1/doses/d1/events': ok({}, 201) }));
    renderApp('/caretaker/patients/p1/medications');
    await userEvent.click(await screen.findByRole('button', { name: 'Mark taken' }));
    expect(await screen.findByText('Recorded as taken (caretaker-reported).')).toBeInTheDocument();
    expect(bodyOf(fetch, 'POST', '/doses/d1/events')).toEqual({ type: 'taken', note: null });
    expect(screen.getByText(/not a confirmation that the medicine was swallowed/)).toBeInTheDocument();
  });

  it('shows missed-dose alerts on the dashboard and resolves them (Phase 6 lifecycle)', async () => {
    const alert = { id: 'a1', patient_id: 'p1', patient_name: 'Radha Krishnan', type: 'missed_dose', severity: 'warning',
      title: 'Missed dose', message: "Radha Krishnan's 08:00 dose of Metformin on 2026-12-06 was not recorded as taken or skipped.",
      status: 'open', read: false, acknowledged: false, acknowledged_by_name: null, acknowledged_at: null, resolved_at: null,
      resolved_automatically: false, resolution_note: null, local_date: '2026-12-06', local_time: '08:00',
      created_at: '2026-12-06T03:30:00Z', updated_at: '2026-12-06T03:30:00Z',
      actions: ['read', 'acknowledge', 'resolve', 'dismiss'], link: '/caretaker/patients/p1/medications' };
    let resolved = false;
    const fetch = mockFetch(caretakerHandlers({
      'GET /api/alerts': () => ok(resolved ? [] : [alert]),
      'POST /api/alerts/a1/resolve': () => { resolved = true; return { status: 204 }; },
    }));
    renderApp('/caretaker');
    const panel = await screen.findByRole('region', { name: 'Alerts' });
    expect(within(panel).getByText(/dose of Metformin/)).toBeInTheDocument();
    await userEvent.click(within(panel).getByRole('button', { name: 'Mark resolved' }));
    await userEvent.click(within(panel).getByRole('button', { name: 'Confirm resolved' }));
    await waitFor(() => expect(screen.queryByRole('region', { name: 'Alerts' })).toBeNull());
    expect(fetch.mock.calls.some(([u, i]) => u.endsWith('/alerts/a1/resolve') && i.method === 'POST')).toBe(true);
  });
});

// ---------------------------------------------------------------- patient

function patientHandlers(doses, extra = {}) {
  const own = makePatient({}, 'self');
  return {
    ...dashboardHandlers('patient', { patients: [own] }),
    'GET /api/patients/p1/doses': doseList(doses),
    'GET /api/patients/p1/doses/upcoming': ok([makeDose({ id: 'd9', local_date: '2026-12-07', local_time: '08:00' })]),
    'GET /api/patients/p1/medications': ok([makeMed()]),
    ...extra,
  };
}

describe('patient home', () => {
  it('shows today’s medicines with simple self-report buttons', async () => {
    const fetch = mockFetch(patientHandlers(
      [makeDose({ allowed_actions: ['taken', 'skipped', 'acknowledged', 'snoozed'] })],
      { 'POST /api/patients/p1/doses/d1/events': ok({}, 201) },
    ));
    renderApp('/patient');
    const today = await screen.findByRole('heading', { name: 'Today’s medicines' });
    const card = today.closest('section');
    expect(await within(card).findByText('After breakfast', { exact: false })).toBeInTheDocument();
    await userEvent.click(within(card).getByRole('button', { name: 'I took it' }));
    expect(await screen.findByText('Thank you. Recorded as taken.')).toBeInTheDocument();
    expect(bodyOf(fetch, 'POST', '/doses/d1/events')).toEqual({ type: 'taken', note: null });
    // Read-only medicine list: no edit controls for the patient
    expect(screen.queryByRole('button', { name: /Edit|Discontinue|Add medicine|Add times/ })).toBeNull();
    expect(await screen.findByRole('heading', { name: 'Coming up next' })).toBeInTheDocument();
  });

  it('lists the patient’s medicines read-only on My Medicines', async () => {
    mockFetch(patientHandlers([makeDose()]));
    renderApp('/patient/medicines');
    expect(await screen.findByRole('heading', { level: 1, name: 'My Medicines' })).toBeInTheDocument();
    expect(await screen.findByText('To change a medicine or its times, please ask your caretaker.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Edit|Discontinue|Add medicine|Add times/ })).toBeNull();
  });

  it('never presents an acknowledged reminder as taken', async () => {
    mockFetch(patientHandlers([makeDose({
      status: 'acknowledged', allowed_actions: ['taken', 'skipped'],
      last_report: { type: 'acknowledged', occurred_at: '2026-12-06T02:35:00Z', actor_name: 'Radha', actor_role: 'self', report_kind: 'self_reported' },
    })]));
    renderApp('/patient');
    expect(await screen.findByText('Reminder seen – not confirmed taken')).toBeInTheDocument();
    expect(screen.getByText('Seeing a reminder does not mean the medicine was taken.')).toBeInTheDocument();
    expect(screen.queryByText('Reported taken')).toBeNull();
    expect(screen.getByRole('button', { name: 'I took it' })).toBeInTheDocument();
  });

  it('asks before recording a skipped dose', async () => {
    const fetch = mockFetch(patientHandlers([makeDose({ allowed_actions: ['taken', 'skipped'] })]));
    vi.spyOn(window, 'confirm').mockReturnValue(false);
    renderApp('/patient');
    await userEvent.click(await screen.findByRole('button', { name: 'Skip this dose' }));
    expect(fetch.mock.calls.some(([, i]) => i?.method === 'POST' && i.body?.includes('skipped'))).toBe(false);
  });

  it('shows the server error when recording fails', async () => {
    mockFetch(patientHandlers(
      [makeDose({ allowed_actions: ['taken'] })],
      { 'POST /api/patients/p1/doses/d1/events': fail(409, 'invalid_transition', 'This dose is already marked taken; it cannot be changed to taken.') },
    ));
    renderApp('/patient');
    await userEvent.click(await screen.findByRole('button', { name: 'I took it' }));
    expect(await screen.findByText(/already marked taken/)).toBeInTheDocument();
  });
});

// ---------------------------------------------------------------- guardian

describe('guardian patient view', () => {
  it('shows medicines and doses read-only', async () => {
    const patient = makePatient({}, 'guardian');
    mockFetch({
      ...dashboardHandlers('guardian', { patients: [patient] }),
      'GET /api/patients/p1': ok(patient),
      'GET /api/patients/p1/medications': ok([makeMed()]),
      'GET /api/patients/p1/doses': doseList([makeDose({ status: 'taken', last_report: {
        type: 'taken', occurred_at: '2026-12-06T02:40:00Z', actor_name: 'Veni', actor_role: 'caretaker', report_kind: 'caregiver_reported' } })]),
    });
    renderApp('/guardian/patients/p1/medicines');
    expect(await screen.findByRole('list', { name: 'Current medicines' })).toBeInTheDocument();
    expect((await screen.findAllByText('Reported taken')).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/by Veni .*reported by the caretaker/).length).toBeGreaterThan(0);
    expect(screen.queryByRole('button', { name: /Mark taken|Mark skipped|Edit|Discontinue|Add/ })).toBeNull();
  });

  it('hides medicines and doses when not permitted', async () => {
    const patient = makePatient({}, 'guardian');
    patient.my_access.permissions = { ...patient.my_access.permissions, view_medications: false, view_adherence: false };
    const fetch = mockFetch({
      ...dashboardHandlers('guardian', { patients: [patient] }),
      'GET /api/patients/p1': ok(patient),
    });
    renderApp('/guardian/patients/p1');
    expect(await screen.findByRole('heading', { name: 'Profile' })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Medicines' })).toBeNull();
    expect(screen.queryByRole('heading', { name: 'Dose history' })).toBeNull();
    expect(fetch.mock.calls.some(([u]) => u.includes('/medications') || u.includes('/doses'))).toBe(false);
  });
});

