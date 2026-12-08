import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it } from 'vitest';
import { setAccessToken } from '../../api/client';
import { NO_SESSION, dashboardHandlers, mockFetch, renderApp, session } from '../../test/utils';
import { validateLogin } from './Login';

beforeEach(() => setAccessToken(null));

describe('validateLogin', () => {
  it('requires a valid email and a password', () => {
    expect(validateLogin({ email: '', password: '' })).toEqual({
      email: 'Enter your email address',
      password: 'Enter your password',
    });
    expect(validateLogin({ email: 'nope', password: 'x' }).email).toBe('Enter a valid email address');
    expect(validateLogin({ email: 'a@b.co', password: 'x' })).toEqual({});
  });
});

describe('Login page', () => {
  it('shows field errors without calling the login API', async () => {
    const fetch = mockFetch({ 'POST /api/auth/refresh': NO_SESSION });
    renderApp('/login');
    await userEvent.click(await screen.findByRole('button', { name: 'Sign in' }));
    expect(screen.getByText('Enter your email address')).toBeInTheDocument();
    expect(screen.getByText('Enter your password')).toBeInTheDocument();
    expect(fetch.mock.calls.some(([url]) => url.includes('/auth/login'))).toBe(false);
  });

  it('shows the server message on wrong credentials', async () => {
    mockFetch({
      'POST /api/auth/refresh': NO_SESSION,
      'POST /api/auth/login': {
        status: 401,
        body: { error: { code: 'invalid_credentials', message: 'Incorrect email or password' } },
      },
    });
    renderApp('/login');
    await userEvent.type(await screen.findByLabelText('Email address'), 'radha@example.com');
    await userEvent.type(screen.getByLabelText('Password'), 'Wrong1234');
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Incorrect email or password');
  });

  it.each(['caretaker', 'guardian', 'patient'])('signs a %s in and opens their home', async (role) => {
    const fetch = mockFetch({
      ...dashboardHandlers(role),
      'POST /api/auth/refresh': NO_SESSION,
      'POST /api/auth/login': session(role),
    });
    renderApp('/login');
    await userEvent.type(await screen.findByLabelText('Email address'), 'radha@example.com');
    await userEvent.type(screen.getByLabelText('Password'), 'Secret123');
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }));
    expect(await screen.findByRole('heading', { level: 1 })).toHaveTextContent('Radha');
    expect(screen.getByRole('button', { name: /^sign out$/i })).toBeInTheDocument();
    const loginCall = fetch.mock.calls.find(([url]) => url.includes('/auth/login'));
    expect(JSON.parse(loginCall[1].body)).toEqual({ email: 'radha@example.com', password: 'Secret123' });
  });

  it('signs out and returns to the login page', async () => {
    mockFetch({
      ...dashboardHandlers('guardian'),
      'POST /api/auth/logout': { body: { message: 'Logged out' } },
    });
    renderApp('/guardian');
    await userEvent.click(await screen.findByRole('button', { name: /^sign out$/i }));
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Sign in' })).toBeInTheDocument());
  });
});
