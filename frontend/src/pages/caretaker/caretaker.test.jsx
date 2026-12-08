import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { setAccessToken } from '../../api/client';
import {
  dashboardHandlers, fail, makeInvitation, makePatient, mockFetch, ok, renderApp,
} from '../../test/utils';

beforeEach(() => setAccessToken(null));

const bodyOf = (fetch, method, path) => {
  const call = fetch.mock.calls.find(([url, init]) => url.endsWith(path) && (init?.method || 'GET') === method);
  return call ? JSON.parse(call[1].body) : undefined;
};

function detailHandlers(patient = makePatient(), extra = {}) {
  return {
    ...dashboardHandlers('caretaker', { patients: [patient] }),
    'GET /api/patients/p1': ok(patient),
    'GET /api/patients/p1/members': ok([
      { user_id: 'u1', name: 'Radha Krishnan', email: 'radha@example.com', role: 'caretaker', relationship: null,
        permissions: patient.my_access.permissions, status: 'active', joined_at: '2026-12-06T10:00:00Z' },
    ]),
    'GET /api/patients/p1/invitations': ok([]),
    ...extra,
  };
}

describe('caretaker dashboard', () => {
  it('lists multiple patients with care-team status', async () => {
    mockFetch(dashboardHandlers('caretaker', {
      patients: [
        makePatient({ id: 'p1', care_team: { guardians: 2, pending_invitations: 1 } }),
        makePatient({ id: 'p2', full_name: 'Anil Kumar' }),
      ],
    }));
    renderApp('/caretaker');
    const list = await screen.findByRole('list', { name: 'Your patients' });
    expect(within(list).getAllByRole('listitem')).toHaveLength(2);
    expect(within(list).getByText('2 guardians · 1 pending invitation')).toBeInTheDocument();
    expect(within(list).getByRole('link', { name: /Anil Kumar/ })).toHaveAttribute('href', '/caretaker/patients/p2');
  });

  it('shows an empty state with an add button', async () => {
    mockFetch(dashboardHandlers('caretaker'));
    renderApp('/caretaker');
    expect(await screen.findByText('No patients yet')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Add patient' })).toHaveAttribute('href', '/caretaker/patients/new');
  });
});

describe('add patient', () => {
  it('validates before sending', async () => {
    const fetch = mockFetch(dashboardHandlers('caretaker'));
    renderApp('/caretaker/patients/new');
    await userEvent.click(await screen.findByRole('button', { name: 'Save patient' }));
    expect(screen.getByText('Enter the patient’s full name')).toBeInTheDocument();
    expect(screen.getByText('Enter the date of birth')).toBeInTheDocument();
    expect(fetch.mock.calls.some(([, init]) => init?.method === 'POST' && init.body?.includes('full_name'))).toBe(false);
  });

  it('creates a patient and opens the profile', async () => {
    const created = makePatient({ id: 'p1', full_name: 'Meena Iyer' });
    const fetch = mockFetch(detailHandlers(created, { 'POST /api/patients': ok(created, 201) }));
    renderApp('/caretaker/patients/new');
    await userEvent.type(await screen.findByLabelText('Full name'), 'Meena Iyer');
    await userEvent.type(screen.getByLabelText('Date of birth'), '1948-07-21');
    await userEvent.click(screen.getByRole('button', { name: 'Save patient' }));
    expect(await screen.findByRole('heading', { level: 1, name: 'Meena Iyer' })).toBeInTheDocument();
    expect(bodyOf(fetch, 'POST', '/api/patients')).toMatchObject({
      full_name: 'Meena Iyer', date_of_birth: '1948-07-21', timezone: 'Asia/Kolkata', emergency_contact: null,
    });
  });

  it('shows a duplicate-patient error from the server', async () => {
    mockFetch({
      ...dashboardHandlers('caretaker'),
      'POST /api/patients': fail(409, 'duplicate_patient', 'You already manage a patient with this name and date of birth.'),
    });
    renderApp('/caretaker/patients/new');
    await userEvent.type(await screen.findByLabelText('Full name'), 'Radha Krishnan');
    await userEvent.type(screen.getByLabelText('Date of birth'), '1952-04-10');
    await userEvent.click(screen.getByRole('button', { name: 'Save patient' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('already manage a patient');
  });
});

describe('patient detail', () => {
  it('edits the profile', async () => {
    const fetch = mockFetch(detailHandlers(makePatient(), {
      'PATCH /api/patients/p1': ok(makePatient({ preferred_name: 'Radha Amma' })),
    }));
    renderApp('/caretaker/patients/p1');
    await userEvent.click(await screen.findByRole('button', { name: 'Edit profile' }));
    await userEvent.type(screen.getByLabelText('Preferred name (optional)'), 'Radha Amma');
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }));
    expect(await screen.findByText('Profile saved.')).toBeInTheDocument();
    expect(screen.getByText('Radha Amma')).toBeInTheDocument();
    expect(bodyOf(fetch, 'PATCH', '/api/patients/p1')).toMatchObject({ preferred_name: 'Radha Amma', full_name: 'Radha Krishnan' });
  });

  it('invites a guardian and shows a one-time link instead of pretending to email', async () => {
    const fetch = mockFetch(detailHandlers(makePatient(), {
      'POST /api/patients/p1/invitations': ok({
        invitation: makeInvitation(), invite_token: 'TOKEN_abc123', delivery: 'manual_link', message: 'x',
      }, 201),
    }));
    renderApp('/caretaker/patients/p1/care-team');
    await userEvent.click(await screen.findByRole('button', { name: 'Invite someone' }));
    await userEvent.type(screen.getByLabelText('Email of the guardian’s account'), 'vijay@example.com');
    await userEvent.type(screen.getByLabelText('Relationship (optional)'), 'Son');
    await userEvent.click(screen.getByLabelText('See mood check-ins'));
    await userEvent.click(screen.getByRole('button', { name: 'Create invitation' }));

    const box = await screen.findByTestId('invite-link-box');
    expect(box).toHaveTextContent('No email was sent');
    expect(within(box).getByLabelText('Invitation link')).toHaveValue('http://localhost:3000/invite#token=TOKEN_abc123');
    expect(bodyOf(fetch, 'POST', '/api/patients/p1/invitations')).toEqual({
      email: 'vijay@example.com', role: 'guardian', relationship: 'Son',
      permissions: { view_medications: true, view_adherence: true, view_mood: true, view_journal: false, record_voice: true, receive_alerts: true },
    });
  });

  it('shows why an invitation was refused next to the email', async () => {
    mockFetch(detailHandlers(makePatient(), {
      'POST /api/patients/p1/invitations': fail(422, 'wrong_account_type', 'This email belongs to a caretaker account.'),
    }));
    renderApp('/caretaker/patients/p1/care-team');
    await userEvent.click(await screen.findByRole('button', { name: 'Invite someone' }));
    await userEvent.type(screen.getByLabelText('Email of the guardian’s account'), 'other@example.com');
    await userEvent.click(screen.getByRole('button', { name: 'Create invitation' }));
    expect(await screen.findByText('This email belongs to a caretaker account.')).toBeInTheDocument();
    expect(screen.queryByTestId('invite-link-box')).not.toBeInTheDocument();
  });

  it('offers linking the patient’s own account only when not yet linked', async () => {
    mockFetch(detailHandlers(makePatient({ has_linked_account: true })));
    renderApp('/caretaker/patients/p1/care-team');
    await userEvent.click(await screen.findByRole('button', { name: 'Invite someone' }));
    expect(screen.queryByLabelText(/own patient account/)).not.toBeInTheDocument();
  });

  it('shows invitation status and revokes a pending one', async () => {
    let revoked = false;
    const fetch = mockFetch(detailHandlers(makePatient(), {
      'GET /api/patients/p1/invitations': () => ok([
        makeInvitation({ status: revoked ? 'revoked' : 'pending' }),
        makeInvitation({ id: 'inv2', email: 'old@example.com', status: 'expired' }),
      ]),
      'POST /api/patients/p1/invitations/inv1/revoke': () => { revoked = true; return ok(makeInvitation({ status: 'revoked' })); },
    }));
    renderApp('/caretaker/patients/p1/care-team');
    expect(await screen.findByText('expired')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Revoke' }));
    await waitFor(() => expect(screen.getByText('revoked')).toBeInTheDocument());
    expect(fetch.mock.calls.some(([url]) => url.endsWith('/invitations/inv1/revoke'))).toBe(true);
  });

  it('removes a guardian after confirmation', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    const guardian = { user_id: 'g1', name: 'Vijay', email: 'vijay@example.com', role: 'guardian', relationship: 'Son',
      permissions: makeInvitation().permissions, status: 'active', joined_at: '2026-12-06T10:00:00Z' };
    const fetch = mockFetch(detailHandlers(makePatient(), {
      'GET /api/patients/p1/members': ok([guardian]),
      'DELETE /api/patients/p1/members/g1': { status: 204 },
    }));
    renderApp('/caretaker/patients/p1/care-team');
    await userEvent.click(await screen.findByRole('button', { name: 'Remove' }));
    await waitFor(() => expect(fetch.mock.calls.some(([url, init]) => init?.method === 'DELETE')).toBe(true));
  });
});
