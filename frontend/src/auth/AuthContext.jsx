import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { authApi } from '../api/auth';
import { onUnauthorized, setAccessToken } from '../api/client';

const AuthContext = createContext(null);

/**
 * status: 'loading'       – restoring a session from the refresh cookie
 *         'authenticated' – user is signed in
 *         'anonymous'     – no session
 */
export function AuthProvider({ children }) {
  const queryClient = useQueryClient();
  const [state, setState] = useState({ status: 'loading', user: null });

  const signedIn = useCallback((data) => {
    setAccessToken(data.access_token);
    setState({ status: 'authenticated', user: data.user });
    return data.user;
  }, []);

  const signedOut = useCallback(() => {
    setAccessToken(null);
    queryClient.clear();
    setState({ status: 'anonymous', user: null });
  }, [queryClient]);

  // Restore a session on page load (the refresh token is an httpOnly cookie).
  useEffect(() => {
    let cancelled = false;
    authApi
      .refresh()
      .then((data) => !cancelled && signedIn(data))
      .catch(() => !cancelled && setState({ status: 'anonymous', user: null }));
    onUnauthorized(signedOut);
    return () => {
      cancelled = true;
    };
  }, [signedIn, signedOut]);

  const login = useCallback(
    async (email, password) => signedIn(await authApi.login(email, password)),
    [signedIn],
  );

  const register = useCallback(async (payload) => signedIn(await authApi.register(payload)), [signedIn]);

  const logout = useCallback(async () => {
    try {
      await authApi.logout();
    } finally {
      signedOut();
    }
  }, [signedOut]);

  const value = useMemo(
    () => ({ ...state, login, register, logout }),
    [state, login, register, logout],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside <AuthProvider>');
  return ctx;
}
