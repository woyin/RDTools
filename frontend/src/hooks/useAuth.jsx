import { useState, useEffect, useCallback, createContext, useContext } from 'react';
import { authApi } from '../api/client';

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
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
      setUser(res.data);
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
        setUser(JSON.parse(cached));
      } catch {
        localStorage.removeItem('user');
      }
    }
    // Always fetch fresh data
    fetchUser();
  }, [fetchUser]);

  const login = useCallback(async (credentials) => {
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

  const roleLabels = {
    admin: '管理员',
    manager: '项目经理',
    developer: '开发者',
    tester: '测试人员',
  };

  const value = {
    user,
    loading,
    login,
    logout,
    refreshUser: fetchUser,
    roleLabel: user ? (roleLabels[user.role] || user.role) : '',
    isAuthenticated: !!user,
  };

  return (
    <AuthContext.Provider value={value}>
      {children}
    </AuthContext.Provider>
  );
}

export default function useAuth() {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within AuthProvider');
  }
  return context;
}
