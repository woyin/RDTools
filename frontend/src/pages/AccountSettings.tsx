import { useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { KeyRound, ShieldAlert, CheckCircle2 } from 'lucide-react';
import useAuth from '../hooks/useAuth';
import { authApi } from '../api/client';
import OAuthRebindPanel from '../components/OAuthRebindPanel';

type ChangePasswordForm = {
  current_password: string;
  new_password: string;
  confirm_password: string;
};

const emptyForm: ChangePasswordForm = {
  current_password: '',
  new_password: '',
  confirm_password: '',
};

export default function AccountSettings() {
  const navigate = useNavigate();
  const { user, refreshUser } = useAuth();
  const mustChange = Boolean(user?.must_change_password);
  const [form, setForm] = useState<ChangePasswordForm>(emptyForm);
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError('');
    setSuccess('');
    if (form.new_password !== form.confirm_password) {
      setError('两次输入的新密码不一致');
      return;
    }
    if (form.new_password === form.current_password) {
      setError('新密码不能与当前密码相同');
      return;
    }
    setSubmitting(true);
    try {
      const res = await authApi.changePassword({
        current_password: form.current_password,
        new_password: form.new_password,
      });
      // The backend bumps auth_epoch on password change, so the previous
      // token is already invalid; store the new one before refreshing.
      localStorage.setItem('token', res.data.access_token);
      localStorage.removeItem('user');
      await refreshUser();
      setForm(emptyForm);
      if (mustChange) {
        navigate('/', { replace: true });
        return;
      }
      setSuccess('密码修改成功');
    } catch (err) {
      const detail = (err as { response?: { data?: { detail?: unknown } } }).response?.data?.detail;
      setError(typeof detail === 'string' && detail ? detail : '密码修改失败，请稍后重试');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="max-w-xl">
      <div className="mb-6">
        <h1 className="text-xl font-bold text-gray-800">账号设置</h1>
        <p className="text-sm text-gray-500 mt-1">管理账号密码与安全设置</p>
      </div>

      {mustChange && (
        <div
          role="alert"
          className="flex items-start gap-3 mb-6 p-4 bg-amber-50 border border-amber-200 rounded-xl text-sm text-amber-800"
        >
          <ShieldAlert className="w-5 h-5 flex-shrink-0 mt-0.5" />
          <p>当前为临时密码，其他功能暂不可用。请先修改密码。</p>
        </div>
      )}

      {success && (
        <div
          role="status"
          className="flex items-center gap-2 mb-6 p-4 bg-emerald-50 border border-emerald-200 rounded-xl text-sm text-emerald-700"
        >
          <CheckCircle2 className="w-5 h-5 flex-shrink-0" />
          <p>{success}</p>
        </div>
      )}

      <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-6">
        <div className="flex items-center gap-2 mb-5">
          <KeyRound className="w-5 h-5 text-indigo-600" />
          <h2 className="text-base font-semibold text-gray-800">修改密码</h2>
        </div>
        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label htmlFor="current_password" className="block text-sm font-medium text-gray-700 mb-1">
              当前密码
            </label>
            <input
              id="current_password"
              type="password"
              autoComplete="current-password"
              value={form.current_password}
              onChange={(e) => setForm({ ...form, current_password: e.target.value })}
              className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none text-sm"
              required
            />
          </div>
          <div>
            <label htmlFor="new_password" className="block text-sm font-medium text-gray-700 mb-1">
              新密码
            </label>
            <input
              id="new_password"
              type="password"
              autoComplete="new-password"
              value={form.new_password}
              onChange={(e) => setForm({ ...form, new_password: e.target.value })}
              className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none text-sm"
              required
            />
            <p className="mt-1 text-xs text-gray-500">
              至少 8 个字符，须包含大写字母、小写字母、数字和特殊字符。
            </p>
          </div>
          <div>
            <label htmlFor="confirm_password" className="block text-sm font-medium text-gray-700 mb-1">
              确认新密码
            </label>
            <input
              id="confirm_password"
              type="password"
              autoComplete="new-password"
              value={form.confirm_password}
              onChange={(e) => setForm({ ...form, confirm_password: e.target.value })}
              className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none text-sm"
              required
            />
          </div>

          {error && (
            <p role="alert" className="text-sm text-red-600">
              {error}
            </p>
          )}

          <div className="flex justify-end pt-2">
            <button
              type="submit"
              disabled={submitting}
              className="px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 transition-colors disabled:opacity-60"
            >
              {submitting ? '提交中...' : '修改密码'}
            </button>
          </div>
        </form>
      </div>

      {!mustChange && (
        <div className="mt-6">
          <OAuthRebindPanel />
        </div>
      )}
    </div>
  );
}
