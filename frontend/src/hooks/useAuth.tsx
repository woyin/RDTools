import { useState, useEffect, useCallback, createContext, useContext, type ReactNode } from 'react';
import { authApi } from '../api/client';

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
      setUser(res.data as AuthUser);
      // Cache user info in localStorage for instant display
      localStorage.setItem('user', JSON.stringify(res.data));
    } catch {
      setUser(null);
      localStorage.removeItem('user');
      localStorage.removeItem('token');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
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
