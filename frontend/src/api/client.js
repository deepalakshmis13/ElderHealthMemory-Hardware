/**
 * Small fetch wrapper for the FastAPI backend.
 *
 * - The access token is kept in memory only (never localStorage), so a page
 *   script injection cannot read a long-lived credential from storage.
 * - The refresh token lives in an httpOnly cookie set by the backend; JS never sees it.
 * - On a 401 the client refreshes once and retries the request.
 * - Concurrent refreshes share one request: the backend rotates refresh tokens and
 *   treats re-use of an old one as theft, so two parallel refreshes must never happen.
 */

const BASE_URL = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '');

let accessToken = null;
let refreshPromise = null;
let unauthorizedHandler = null;

export class ApiError extends Error {
  constructor(status, code, message, details = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export function setAccessToken(token) {
  accessToken = token;
}

export function getAccessToken() {
  return accessToken;
}

/** Called when the session can no longer be refreshed (e.g. to show the login page). */
export function onUnauthorized(handler) {
  unauthorizedHandler = handler;
}

/**
 * `body`: a plain object is sent as JSON; a FormData (file upload) is sent as multipart.
 * `responseType: 'blob'` returns the raw file (e.g. a private image) instead of JSON.
 */
async function rawRequest(path, { method = 'GET', body, auth = true, responseType = 'json' } = {}) {
  const isForm = typeof FormData !== 'undefined' && body instanceof FormData;
  const headers = { Accept: responseType === 'blob' ? '*/*' : 'application/json' };
  if (body !== undefined && !isForm) headers['Content-Type'] = 'application/json';
  if (auth && accessToken) headers.Authorization = `Bearer ${accessToken}`;

  let response;
  try {
    response = await fetch(`${BASE_URL}/api${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : isForm ? body : JSON.stringify(body),
      credentials: 'include',
    });
  } catch {
    throw new ApiError(0, 'network_error', 'Cannot reach the server. Check your connection and try again.');
  }

  if (response.ok && responseType === 'blob') return response.blob();
  const data = response.status === 204 ? null : await response.json().catch(() => null);
  if (!response.ok) {
    const err = data && data.error;
    throw new ApiError(
      response.status,
      (err && err.code) || 'error',
      (err && err.message) || `Request failed (${response.status})`,
      (err && err.details) || null,
    );
  }
  return data;
}

/** Exchange the refresh cookie for a new access token. Returns {access_token, user, ...}. */
export function refreshSession() {
  if (!refreshPromise) {
    refreshPromise = rawRequest('/auth/refresh', { method: 'POST', auth: false })
      .then((data) => {
        accessToken = data.access_token;
        return data;
      })
      .catch((err) => {
        accessToken = null;
        throw err;
      })
      .finally(() => {
        refreshPromise = null;
      });
  }
  return refreshPromise;
}

export async function apiRequest(path, options = {}) {
  try {
    return await rawRequest(path, options);
  } catch (err) {
    const canRetry = err instanceof ApiError && err.status === 401 && options.auth !== false && accessToken;
    if (!canRetry) throw err;
    try {
      await refreshSession();
    } catch {
      if (unauthorizedHandler) unauthorizedHandler();
      throw err;
    }
    return rawRequest(path, options);
  }
}
