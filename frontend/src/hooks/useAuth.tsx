import { useState, useEffect, useCallback, useRef, createContext, useContext, type ReactNode } from 'react';
import { authApi } from '../api/client';
import { hasPendingOidcHandoff } from '../lib/oidcHandoff';

interface AuthUser {
  role?: string;
  [key: string]: unknown;
}

interface AuthContextValue {
  user: AuthUser | null;
  loading: boolean;
  login: (credentials: unknown) => Promise<unknown>;
  logout: () => void;
  refreshUser: () => Promise<void>;
  roleLabel: string;
  isAuthenticated: boolean;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [loading, setLoading] = useState(true);

  const fetchUser = useCallback(async () => {
    const token = localStorage.getItem('token');
    if (!token) {
      setUser(null);
      setLoading(false);
      return;
    }
    try {
      const res = await authApi.me();
      // P07: a session that was replaced while /auth/me was in flight (e.g. the
      // revoked pre-rebind JWT racing a fresh OIDC handoff session) must not
      // overwrite the newer user or cache.
      if (localStorage.getItem('token') !== token) return;
      setUser(res.data as AuthUser);
      // Cache user info in localStorage for instant display
      localStorage.setItem('user', JSON.stringify(res.data));
    } catch {
      if (localStorage.getItem('token') !== token) return;
      setUser(null);
      localStorage.removeItem('user');
      localStorage.removeItem('token');
    } finally {
      setLoading(false);
    }
  }, []);

  // Captured during render, before the login screen's effect strips the
  // #oidc_handoff fragment: on a handoff landing the stored token is the
  // previous (revoked) session and must never be used for /auth/me.
  const pendingHandoff = useRef(hasPendingOidcHandoff());

  useEffect(() => {
    if (pendingHandoff.current) {
      localStorage.removeItem('token');
      localStorage.removeItem('user');
      setUser(null);
      setLoading(false);
      return;
    }
    // Try to load cached user first for instant display
    const cached = localStorage.getItem('user');
    if (cached) {
      try {
        setUser(JSON.parse(cached) as AuthUser);
      } catch {
        localStorage.removeItem('user');
      }
    }
    // Always fetch fresh data
    void fetchUser();
  }, [fetchUser]);

  const login = useCallback(async (credentials: unknown) => {
    const res = await authApi.login(credentials);
    localStorage.setItem('token', res.data.access_token);
    await fetchUser();
    return res;
  }, [fetchUser]);

  const logout = useCallback(() => {
    localStorage.removeItem('token');
    localStorage.removeItem('user');
    setUser(null);
    window.location.href = '/login';
  }, []);

  const roleLabels: Record<string, string> = {
    admin: '管理员',
    manager: '项目经理',
    developer: '开发者',
    tester: '测试人员',
  };

  const value: AuthContextValue = {
    user,
    loading,
    login,
    logout,
    refreshUser: fetchUser,
    roleLabel: user?.role ? (roleLabels[user.role] || user.role) : '',
    isAuthenticated: !!user,
  };

  return (
    <AuthContext.Provider value={value}>
      {children}
    </AuthContext.Provider>
  );
}

export default function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within AuthProvider');
  }
  return context;
}
