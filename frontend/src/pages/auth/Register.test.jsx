import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it } from 'vitest';
import { setAccessToken } from '../../api/client';
import { NO_SESSION, dashboardHandlers, mockFetch, renderApp, session } from '../../test/utils';
import { validateRegister } from './Register';

beforeEach(() => setAccessToken(null));

const valid = {
  name: 'Vijay',
  email: 'vijay@example.com',
  phone: '',
  password: 'Secret123',
  confirm: 'Secret123',
  account_type: 'guardian',
};

describe('validateRegister', () => {
  it('accepts a valid form', () => {
    expect(validateRegister(valid)).toEqual({});
  });
  it('enforces the same password rules as the backend', () => {
    expect(validateRegister({ ...valid, password: 'short1', confirm: 'short1' }).password).toMatch(/8 characters/);
    expect(validateRegister({ ...valid, password: 'lettersonly', confirm: 'lettersonly' }).password).toMatch(/letter and one number/);
    expect(validateRegister({ ...valid, confirm: 'Secret124' }).confirm).toBe('Passwords do not match');
  });
  it('requires a role and checks the phone format', () => {
    expect(validateRegister({ ...valid, account_type: '' }).account_type).toBeTruthy();
    expect(validateRegister({ ...valid, phone: 'call me' }).phone).toBeTruthy();
  });
});

describe('Register page', () => {
  async function fillForm() {
    await userEvent.click(await screen.findByLabelText(/Guardian \/ Family/));
    await userEvent.type(screen.getByLabelText('Full name'), 'Vijay Krishnan');
    await userEvent.type(screen.getByLabelText('Email address'), 'vijay@example.com');
    await userEvent.type(screen.getByLabelText('Password'), 'Secret123');
    await userEvent.type(screen.getByLabelText('Confirm password'), 'Secret123');
  }

  it('creates the account and opens the role home', async () => {
    const fetch = mockFetch({
      ...dashboardHandlers('guardian'),
      'POST /api/auth/refresh': NO_SESSION,
      'POST /api/auth/register': { ...session('guardian'), status: 201 },
    });
    renderApp('/register');
    await fillForm();
    await userEvent.click(screen.getByRole('button', { name: 'Create account' }));
    expect(await screen.findByText('Not linked to a family member yet')).toBeInTheDocument();
    const call = fetch.mock.calls.find(([url]) => url.includes('/auth/register'));
    const body = JSON.parse(call[1].body);
    expect(body).toEqual({
      name: 'Vijay Krishnan',
      email: 'vijay@example.com',
      phone: null,
      password: 'Secret123',
      account_type: 'guardian',
    });
    expect(body).not.toHaveProperty('confirm');
  });

  it('shows "email taken" next to the email field', async () => {
    mockFetch({
      'POST /api/auth/refresh': NO_SESSION,
      'POST /api/auth/register': {
        status: 409,
        body: { error: { code: 'email_taken', message: 'An account with this email already exists' } },
      },
    });
    renderApp('/register');
    await fillForm();
    await userEvent.click(screen.getByRole('button', { name: 'Create account' }));
    expect(await screen.findAllByText('An account with this email already exists')).toHaveLength(2);
    expect(screen.getByLabelText('Email address')).toHaveAttribute('aria-invalid', 'true');
  });
});
