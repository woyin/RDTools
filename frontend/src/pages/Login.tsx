import { useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { LogIn, User, Lock, ShieldCheck , Globe } from 'lucide-react';
import useAuth from '../hooks/useAuth';

interface LoginResponse {
  data: {
    mfa_required?: boolean;
    must_change_password?: boolean;
    pending_token?: string;
    access_token?: string;
  };
}

interface LoginForm {
  username: string;
  password: string;
}

export default function Login() {
  const navigate = useNavigate();
  const { login, refreshUser } = useAuth();
  const [form, setForm] = useState<LoginForm>({ username: '', password: '' });
  const [mfaCode, setMfaCode] = useState('');
  const [mfaRequired, setMfaRequired] = useState(false);
  const [pendingToken, setPendingToken] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError('');
    setLoading(true);
    try {
      const res = (await login(form)) as LoginResponse;
      // Check if MFA is required
      if (res.data.mfa_required) {
        setMfaRequired(true);
        setPendingToken(res.data.pending_token ?? '');
        setLoading(false);
        return;
      }
      navigate(res.data.must_change_password ? '/account' : '/');
    } catch (err) {
      const detail = (err as { response?: { data?: { detail?: unknown } } }).response?.data?.detail;
      setError(typeof detail === 'string' ? detail : '登录失败，请检查用户名和密码');
      localStorage.removeItem('token');
    } finally {
      setLoading(false);
    }
  };

  const handleMfaSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError('');
    setLoading(true);
    try {
      const { authApi } = await import('../api/client');
      const res = (await authApi.mfaVerify({
        pending_token: pendingToken,
        code: mfaCode,
      })) as LoginResponse;
      localStorage.setItem('token', res.data.access_token ?? '');
      // MFAVerifyResponse does not carry must_change_password, so read the
      // authoritative flag from /auth/me before deciding where to land.
      let mustChange = false;
      try {
        const me = await authApi.me();
        mustChange = Boolean(me.data.must_change_password);
      } catch {
        // Best effort: fall back to the workspace when the probe fails.
      }
      await refreshUser();
      navigate(mustChange ? '/account' : '/');
    } catch (err) {
      const detail = (err as { response?: { data?: { detail?: unknown } } }).response?.data?.detail;
      setError(typeof detail === 'string' ? detail : 'MFA 验证码错误');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-gradient-to-br from-slate-100 to-slate-200 dark:from-gray-900 dark:to-gray-800 flex items-center justify-center p-4">
      <div className="w-full max-w-md">
        <div className="text-center mb-8">
          <h1 className="text-3xl font-bold text-slate-800 dark:text-white">RDTools</h1>
          <p className="text-slate-500 dark:text-slate-400 mt-1">R&D全流程管控工具</p>
        </div>

        <div className="bg-white dark:bg-gray-800 rounded-xl shadow-lg p-8">
          {!mfaRequired ? (
            <>
              <h2 className="text-xl font-semibold text-gray-800 dark:text-gray-100 mb-6">登录</h2>

              {error && (
                <div className="mb-4 p-3 bg-red-50 dark:bg-red-900/30 border border-red-200 dark:border-red-800 text-red-600 dark:text-red-400 rounded-lg text-sm">
                  {error}
                </div>
              )}

              <form onSubmit={handleSubmit} className="space-y-5">
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1.5">用户名</label>
                  <div className="relative">
                    <User className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-400" />
                    <input
                      type="text"
                      value={form.username}
                      onChange={(e) => setForm({ ...form, username: e.target.value })}
                      placeholder="请输入用户名"
                      className="w-full pl-10 pr-4 py-2.5 border border-gray-300 dark:border-gray-600 dark:bg-gray-700 dark:text-white rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none transition-colors"
                      required
                    />
                  </div>
                </div>

                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1.5">密码</label>
                  <div className="relative">
                    <Lock className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-400" />
                    <input
                      type="password"
                      value={form.password}
                      onChange={(e) => setForm({ ...form, password: e.target.value })}
                      placeholder="请输入密码"
                      className="w-full pl-10 pr-4 py-2.5 border border-gray-300 dark:border-gray-600 dark:bg-gray-700 dark:text-white rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none transition-colors"
                      required
                    />
                  </div>
                </div>
                <div className="text-right -mt-3 mb-1">
                  <button
                    type="button"
                    onClick={() => alert('请联系管理员重置密码')}
                    className="text-sm text-indigo-600 hover:text-indigo-700 transition-colors"
                  >
                    忘记密码?
                  </button>
                </div>

                <button
                  type="submit"
                  disabled={loading}
                  className="w-full flex items-center justify-center gap-2 bg-indigo-600 text-white py-2.5 rounded-lg hover:bg-indigo-700 active:bg-indigo-800 transition-colors font-medium disabled:opacity-50"
                >
                  <LogIn className="w-4 h-4" />
                  {loading ? '登录中...' : '登录'}
                </button>
              </form>

              <div className="mt-4 pt-4 border-t border-gray-100 dark:border-gray-700">
                <button
                  type="button"
                  className="w-full flex items-center justify-center gap-2 border border-gray-300 dark:border-gray-600 text-gray-700 dark:text-gray-300 py-2.5 rounded-lg hover:bg-gray-50 dark:hover:bg-gray-700 active:bg-gray-100 transition-colors font-medium"
                >
                  <Globe className="w-4 h-4" />
                  使用 Microsoft 账号登录
                </button>
                <p className="text-xs text-center text-gray-400 dark:text-gray-500 mt-2">
                  Microsoft SSO 即将上线
                </p>
                <p className="text-xs text-center text-gray-400 dark:text-gray-500 mt-1">
                  企业账号登录
                </p>
              </div>
            </>
          ) : (
            <>
              <h2 className="text-xl font-semibold text-gray-800 dark:text-gray-100 mb-6 flex items-center gap-2">
                <ShieldCheck className="w-5 h-5 text-indigo-600" />
                双因子认证
              </h2>

              {error && (
                <div className="mb-4 p-3 bg-red-50 dark:bg-red-900/30 border border-red-200 dark:border-red-800 text-red-600 dark:text-red-400 rounded-lg text-sm">
                  {error}
                </div>
              )}

              <p className="text-sm text-gray-600 dark:text-gray-400 mb-4">
                请输入您认证器应用中的 6 位验证码
              </p>

              <form onSubmit={handleMfaSubmit} className="space-y-5">
                <div>
                  <input
                    type="text"
                    value={mfaCode}
                    onChange={(e) => setMfaCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
                    placeholder="000000"
                    className="w-full text-center text-2xl tracking-widest py-3 border border-gray-300 dark:border-gray-600 dark:bg-gray-700 dark:text-white rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none transition-colors font-mono"
                    maxLength={6}
                    autoFocus
                    required
                  />
                </div>

                <button
                  type="submit"
                  disabled={loading || mfaCode.length !== 6}
                  className="w-full flex items-center justify-center gap-2 bg-indigo-600 text-white py-2.5 rounded-lg hover:bg-indigo-700 active:bg-indigo-800 transition-colors font-medium disabled:opacity-50"
                >
                  <ShieldCheck className="w-4 h-4" />
                  {loading ? '验证中...' : '验证'}
                </button>
              </form>

              <button
                onClick={() => {
                  setMfaRequired(false);
                  setPendingToken('');
                  setMfaCode('');
                  setError('');
                }}
                className="mt-4 w-full text-sm text-gray-500 dark:text-gray-400 hover:text-gray-700 dark:hover:text-gray-200 transition-colors"
              >
                ← 返回登录
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
