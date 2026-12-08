import { beforeEach, describe, expect, it } from 'vitest';
import { ApiError, apiRequest, getAccessToken, refreshSession, setAccessToken } from './client';
import { mockFetch } from '../test/utils';

beforeEach(() => setAccessToken(null));

describe('apiRequest', () => {
  it('sends the bearer token and credentials, and parses JSON', async () => {
    setAccessToken('abc');
    const fetch = mockFetch({ 'GET /api/auth/me': { body: { id: '1' } } });
    await expect(apiRequest('/auth/me')).resolves.toEqual({ id: '1' });
    const [, init] = fetch.mock.calls[0];
    expect(init.headers.Authorization).toBe('Bearer abc');
    expect(init.credentials).toBe('include');
  });

  it('turns the backend error format into ApiError', async () => {
    mockFetch({
      'POST /api/auth/login': {
        status: 401,
        body: { error: { code: 'invalid_credentials', message: 'Incorrect email or password', details: null } },
      },
    });
    const err = await apiRequest('/auth/login', { method: 'POST', body: {}, auth: false }).catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(401);
    expect(err.code).toBe('invalid_credentials');
    expect(err.message).toBe('Incorrect email or password');
  });

  it('reports network failures clearly', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('Failed to fetch'); }));
    const err = await apiRequest('/health').catch((e) => e);
    expect(err.code).toBe('network_error');
  });

  it('refreshes once on 401 and retries the request', async () => {
    setAccessToken('expired');
    let meCalls = 0;
    mockFetch({
      'GET /api/auth/me': (init) => {
        meCalls += 1;
        return init.headers.Authorization === 'Bearer fresh'
          ? { body: { id: '1' } }
          : { status: 401, body: { error: { code: 'not_authenticated', message: 'expired' } } };
      },
      'POST /api/auth/refresh': { body: { access_token: 'fresh', user: {} } },
    });
    await expect(apiRequest('/auth/me')).resolves.toEqual({ id: '1' });
    expect(meCalls).toBe(2);
    expect(getAccessToken()).toBe('fresh');
  });

  it('shares one refresh request between concurrent callers', async () => {
    const fetch = mockFetch({ 'POST /api/auth/refresh': { body: { access_token: 'fresh', user: {} } } });
    await Promise.all([refreshSession(), refreshSession(), refreshSession()]);
    expect(fetch).toHaveBeenCalledTimes(1);
  });
});
