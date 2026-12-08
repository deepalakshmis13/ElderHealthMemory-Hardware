import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it } from 'vitest';
import { setAccessToken } from '../../api/client';
import {
  dashboardHandlers, fail, makeInvitation, makePatient, mockFetch, ok, renderApp,
} from '../../test/utils';

beforeEach(() => setAccessToken(null));

describe('guardian dashboard', () => {
  it('shows linked patients (multiple)', async () => {
    mockFetch(dashboardHandlers('guardian', {
      patients: [makePatient({}, 'guardian'), makePatient({ id: 'p2', full_name: 'Anil Kumar' }, 'guardian')],
    }));
    renderApp('/guardian');
    expect(await screen.findByRole('link', { name: /Radha Krishnan/ })).toHaveAttribute('href', '/guardian/patients/p1');
    expect(screen.getByRole('link', { name: /Anil Kumar/ })).toBeInTheDocument();
    expect(screen.getAllByText('You are their son')).toHaveLength(2);
  });

  it('accepts a pending invitation and then shows the patient', async () => {
    let accepted = false;
    const fetch = mockFetch({
      ...dashboardHandlers('guardian'),
      'GET /api/invitations/mine': () => ok(accepted ? [] : [makeInvitation()]),
      'GET /api/patients': () => ok(accepted ? [makePatient({}, 'guardian')] : []),
      'POST /api/invitations/inv1/accept': () => {
        accepted = true;
        return ok({ patient_id: 'p1', patient_name: 'Radha Krishnan', role: 'guardian' });
      },
    });
    renderApp('/guardian');
    expect(await screen.findByText(/invited you to/)).toHaveTextContent('Veni Caretaker invited you to the care team of Radha Krishnan (as Son).');
    expect(screen.getByText(/You will be able to/)).toHaveTextContent('see medicines');
    await userEvent.click(screen.getByRole('button', { name: 'Accept' }));
    expect(await screen.findByText('You joined Radha Krishnan’s care team.')).toBeInTheDocument();
    expect(await screen.findByRole('link', { name: /Radha Krishnan/ })).toBeInTheDocument();
    expect(fetch.mock.calls.some(([url, init]) => url.endsWith('/invitations/inv1/accept') && init.method === 'POST')).toBe(true);
  });

  it('declines an invitation', async () => {
    let declined = false;
    mockFetch({
      ...dashboardHandlers('guardian'),
      'GET /api/invitations/mine': () => ok(declined ? [] : [makeInvitation()]),
      'POST /api/invitations/inv1/decline': () => { declined = true; return ok({ message: 'Invitation declined' }); },
    });
    renderApp('/guardian');
    await userEvent.click(await screen.findByRole('button', { name: 'Decline' }));
    expect(await screen.findByText('Invitation declined.')).toBeInTheDocument();
    expect(screen.getByText('Not linked to a family member yet')).toBeInTheDocument();
  });

  it('shows a read-only profile with the guardian’s access', async () => {
    mockFetch({ ...dashboardHandlers('guardian'), 'GET /api/patients/p1': ok(makePatient({}, 'guardian')) });
    renderApp('/guardian/patients/p1');
    expect(await screen.findByRole('heading', { level: 1, name: 'Radha Krishnan' })).toBeInTheDocument();
    expect(screen.getByText('Record voice reminders')).toBeInTheDocument();
    expect(screen.queryByText('See mood check-ins')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Edit profile' })).not.toBeInTheDocument();
  });

  it('shows the server’s refusal for an unlinked patient', async () => {
    mockFetch({
      ...dashboardHandlers('guardian'),
      'GET /api/patients/p9': fail(403, 'forbidden', 'You do not have access to this patient'),
    });
    renderApp('/guardian/patients/p9');
    expect(await screen.findByRole('alert')).toHaveTextContent('You do not have access to this patient');
  });
});

describe('patient home', () => {
  it('shows the patient’s own linked profile', async () => {
    mockFetch(dashboardHandlers('patient', { patients: [makePatient({ has_linked_account: true }, 'self')] }));
    renderApp('/patient/profile');
    expect(await screen.findByRole('heading', { name: 'My details' })).toBeInTheDocument();
    expect(screen.getByText('+91 98400 11223')).toBeInTheDocument();
  });

  it('shows a self-link invitation to accept', async () => {
    mockFetch(dashboardHandlers('patient', { invitations: [makeInvitation({ role: 'self', relationship: null })] }));
    renderApp('/patient');
    expect(await screen.findByText(/link your account to your own profile/)).toBeInTheDocument();
  });
});

describe('invitation link page', () => {
  it('sends the token in the request body and confirms', async () => {
    const fetch = mockFetch({
      ...dashboardHandlers('guardian'),
      'POST /api/invitations/accept': ok({ patient_id: 'p1', patient_name: 'Radha Krishnan', role: 'guardian' }),
    });
    renderApp('/invite#token=SECRET_TOKEN_123');
    await userEvent.click(await screen.findByRole('button', { name: 'Accept invitation' }));
    expect(await screen.findByText('You joined Radha Krishnan’s care team.')).toBeInTheDocument();
    const call = fetch.mock.calls.find(([url]) => url.endsWith('/api/invitations/accept'));
    expect(JSON.parse(call[1].body)).toEqual({ token: 'SECRET_TOKEN_123' });
    expect(fetch.mock.calls.every(([url]) => !url.includes('SECRET_TOKEN_123'))).toBe(true);
    expect(screen.getByRole('link', { name: 'Continue' })).toHaveAttribute('href', '/guardian/patients/p1');
  });

  it.each([
    [409, 'invitation_not_pending', 'This invitation has already been used.'],
    [410, 'invitation_expired', 'This invitation has expired. Ask the caretaker to send a new one.'],
    [403, 'invitation_not_yours', 'This invitation was sent to a different account.'],
  ])('shows a %s error clearly', async (status, code, message) => {
    mockFetch({ ...dashboardHandlers('guardian'), 'POST /api/invitations/accept': fail(status, code, message) });
    renderApp('/invite#token=SECRET_TOKEN_123');
    await userEvent.click(await screen.findByRole('button', { name: 'Accept invitation' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(message);
  });

  it('explains an incomplete link', async () => {
    mockFetch(dashboardHandlers('guardian'));
    renderApp('/invite');
    expect(await screen.findByText(/link is incomplete/)).toBeInTheDocument();
  });

  it('keeps the invitation through sign-in', async () => {
    let signedIn = false;
    const fetch = mockFetch({
      ...dashboardHandlers('guardian'),
      'POST /api/auth/refresh': () => (signedIn ? undefined : fail(401, 'invalid_refresh', 'Session expired.')),
      'POST /api/auth/login': () => {
        signedIn = true;
        return ok({ access_token: 't', token_type: 'bearer', expires_in: 900,
          user: { id: 'g1', name: 'Vijay', email: 'vijay@example.com', phone: null, account_type: 'guardian', created_at: '2026-12-06T10:00:00Z' } });
      },
      'POST /api/invitations/accept': ok({ patient_id: 'p1', patient_name: 'Radha Krishnan', role: 'guardian' }),
    });
    renderApp('/invite#token=SECRET_TOKEN_123');
    await userEvent.type(await screen.findByLabelText('Email address'), 'vijay@example.com');
    await userEvent.type(screen.getByLabelText('Password'), 'Secret123');
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Accept invitation' }));
    await waitFor(() => {
      const call = fetch.mock.calls.find(([url]) => url.endsWith('/api/invitations/accept'));
      expect(JSON.parse(call[1].body)).toEqual({ token: 'SECRET_TOKEN_123' });
    });
  });
});
