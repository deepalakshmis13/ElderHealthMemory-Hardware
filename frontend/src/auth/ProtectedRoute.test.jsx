import { screen } from '@testing-library/react';
import { beforeEach, describe, expect, it } from 'vitest';
import { setAccessToken } from '../api/client';
import { NO_SESSION, dashboardHandlers, fail, makePatient, mockFetch, renderApp, session } from '../test/utils';

beforeEach(() => setAccessToken(null));

describe('protected routes', () => {
  it('sends anonymous visitors to the login page', async () => {
    mockFetch({ 'POST /api/auth/refresh': NO_SESSION });
    renderApp('/caretaker');
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument();
  });

  it.each([
    ['guardian', '/caretaker'],
    ['guardian', '/caretaker/patients/p1'],
    ['patient', '/guardian/patients/p1'],
    ['caretaker', '/patient'],
  ])('blocks a %s from %s without calling patient APIs', async (role, path) => {
    const fetch = mockFetch({ 'POST /api/auth/refresh': session(role) });
    renderApp(path);
    expect(await screen.findByText('You don’t have access to this page')).toBeInTheDocument();
    expect(fetch.mock.calls.some(([url]) => url.includes('/api/patients'))).toBe(false);
  });

  it('restores a session from the refresh cookie and shows real patient data', async () => {
    mockFetch(dashboardHandlers('caretaker', { patients: [makePatient()] }));
    renderApp('/caretaker');
    expect(await screen.findByText('Radha Krishnan')).toBeInTheDocument();
  });

  it('shows the patient an empty state when not linked', async () => {
    mockFetch(dashboardHandlers('patient'));
    renderApp('/patient');
    expect(await screen.findByText('Your care team is not connected yet')).toBeInTheDocument();
  });

  it('shows an error with retry when the API fails', async () => {
    mockFetch({
      ...dashboardHandlers('guardian'),
      'GET /api/patients': fail(500, 'internal_error', 'Something went wrong. Please try again.'),
    });
    renderApp('/guardian');
    expect(await screen.findByRole('alert')).toHaveTextContent('Something went wrong');
    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument();
  });
});
