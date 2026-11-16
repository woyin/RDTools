import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { CheckCircle2, KeyRound, Power, Search, ShieldAlert, UserPlus, X } from 'lucide-react';
import { adminUsersApi } from '../api/client';
import { describeApiError } from '../lib/apiError';
import useAuth from '../hooks/useAuth';

type AdminUser = {
  id: string;
  username: string;
  email: string;
  full_name: string | null;
  role: string;
  is_active: boolean;
  must_change_password: boolean;
  created_at: string;
};

const PAGE_SIZE = 20;

const roleLabels: Record<string, string> = {
  admin: '管理员',
  manager: '项目经理',
  developer: '开发者',
  tester: '测试人员',
};

const emptyForm = {
  username: '',
  email: '',
  full_name: '',
  role: 'developer',
  password: '',
  must_change_password: true,
};

export default function AdminUsers() {
  const { user } = useAuth();
  const isAdmin = user?.role === 'admin';
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [offset, setOffset] = useState(0);
  const [query, setQuery] = useState('');
  const [search, setSearch] = useState('');
  const [listError, setListError] = useState('');
  const [loading, setLoading] = useState(true);
  const [form, setForm] = useState(emptyForm);
  const [createError, setCreateError] = useState('');
  const [notice, setNotice] = useState('');
  const [actionError, setActionError] = useState('');
  const [resetTarget, setResetTarget] = useState<AdminUser | null>(null);
  const [newPassword, setNewPassword] = useState('');
  const [resetError, setResetError] = useState('');

  const loadUsers = useCallback(async () => {
    setLoading(true);
    try {
      // Inactive accounts stay visible so an administrator can re-enable them.
      const response = await adminUsersApi.list({
        include_inactive: true,
        limit: PAGE_SIZE,
        offset,
        q: search || undefined,
      });
      setUsers((response.data || []) as AdminUser[]);
      setListError('');
    } catch (error) {
      setUsers([]);
      setListError(`用户列表加载失败：${describeApiError(error, '请求失败，请重试')}`);
    } finally {
      setLoading(false);
    }
  }, [offset, search]);

  useEffect(() => {
    if (!isAdmin) {
      setLoading(false);
      return;
    }
    void loadUsers();
  }, [isAdmin, loadUsers]);

  const handleCreate = async (event: FormEvent) => {
    event.preventDefault();
    setCreateError('');
    setNotice('');
    try {
      await adminUsersApi.create({
        username: form.username.trim(),
        email: form.email.trim(),
        full_name: form.full_name.trim() || null,
        role: form.role,
        password: form.password,
        must_change_password: form.must_change_password,
      });
    } catch (error) {
      setCreateError(describeApiError(error, '创建账号失败，请稍后重试'));
      return;
    }
    setForm(emptyForm);
    setNotice(`账号 ${form.username.trim()} 已创建`);
    await loadUsers();
  };

  const handleToggleActive = async (target: AdminUser) => {
    setActionError('');
    setNotice('');
    try {
      await adminUsersApi.update(target.id, { is_active: !target.is_active });
    } catch (error) {
      setActionError(`更新 ${target.username} 失败：${describeApiError(error, '请求失败，请重试')}`);
      return;
    }
    await loadUsers();
  };

  const handleReset = async (event: FormEvent) => {
    event.preventDefault();
    if (!resetTarget) return;
    setResetError('');
    try {
      await adminUsersApi.resetPassword(resetTarget.id, { new_password: newPassword });
    } catch (error) {
      setResetError(describeApiError(error, '重置密码失败，请稍后重试'));
      return;
    }
    setNotice(`已重置 ${resetTarget.username} 的密码，该账号下次登录必须修改密码`);
    setResetTarget(null);
    setNewPassword('');
    await loadUsers();
  };

  if (!isAdmin) {
    return (
      <p role="alert" className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800">
        仅系统管理员可管理用户。请使用管理员账号登录后再打开本页。
      </p>
    );
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-bold text-gray-800">用户管理</h1>
        <p className="text-sm text-gray-500 mt-1">开通团队账号；可要求成员首次登录后修改临时密码</p>
      </div>

      {listError && <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{listError}</p>}
      {actionError && <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{actionError}</p>}
      {notice && (
        <p role="status" className="flex items-center gap-2 rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-700">
          <CheckCircle2 className="w-4 h-4" />{notice}
        </p>
      )}

      <div className="grid gap-6 lg:grid-cols-[1fr_360px]">
        <div className="bg-white rounded-xl border border-gray-100 shadow-sm overflow-hidden">
          <div className="flex items-center gap-3 border-b border-gray-100 p-4">
            <div className="relative flex-1">
              <Search className="w-4 h-4 text-gray-400 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="search"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter') {
                    setOffset(0);
                    setSearch(query.trim());
                  }
                }}
                placeholder="按用户名或邮箱搜索"
                className="w-full pl-9 pr-3 py-2 border border-gray-300 rounded-lg text-sm outline-none focus:ring-2 focus:ring-indigo-500"
              />
            </div>
            <button
              type="button"
              onClick={() => { setOffset(0); setSearch(query.trim()); }}
              className="px-3 py-2 text-sm bg-gray-900 text-white rounded-lg hover:bg-gray-800"
            >
              搜索
            </button>
          </div>
          <table className="w-full text-sm">
            <thead className="bg-gray-50 text-gray-500">
              <tr>
                <th className="text-left px-4 py-3 font-medium">账号</th>
                <th className="text-left px-4 py-3 font-medium">邮箱</th>
                <th className="text-left px-4 py-3 font-medium">角色</th>
                <th className="text-left px-4 py-3 font-medium">状态</th>
                <th className="text-right px-4 py-3 font-medium">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {loading && (
                <tr><td colSpan={5} className="px-4 py-8 text-center text-gray-400">加载中…</td></tr>
              )}
              {!loading && users.length === 0 && (
                <tr><td colSpan={5} className="px-4 py-8 text-center text-gray-400">没有匹配的账号</td></tr>
              )}
              {!loading && users.map((item) => (
                <tr key={item.id} data-testid="admin-user-row">
                  <td className="px-4 py-3">
                    <div className="font-medium text-gray-800">{item.full_name || item.username}</div>
                    <div className="text-xs text-gray-400">{item.username}</div>
                  </td>
                  <td className="px-4 py-3 text-gray-500">{item.email}</td>
                  <td className="px-4 py-3 text-gray-600">{roleLabels[item.role] || item.role}</td>
                  <td className="px-4 py-3">
                    <span className={`text-xs px-2 py-1 rounded-full ${item.is_active ? 'bg-emerald-50 text-emerald-700' : 'bg-gray-100 text-gray-500'}`}>
                      {item.is_active ? '启用' : '停用'}
                    </span>
                    {item.must_change_password && (
                      <span className="ml-2 text-xs px-2 py-1 rounded-full bg-amber-50 text-amber-700">待改密</span>
                    )}
                  </td>
                  <td className="px-4 py-3">
                    <div className="flex items-center justify-end gap-2">
                      <button
                        type="button"
                        onClick={() => { setResetTarget(item); setNewPassword(''); setResetError(''); }}
                        className="inline-flex items-center gap-1 text-xs text-gray-500 hover:text-indigo-600 px-2 py-1 rounded hover:bg-indigo-50"
                      >
                        <KeyRound className="w-3.5 h-3.5" />重置密码
                      </button>
                      <button
                        type="button"
                        onClick={() => handleToggleActive(item)}
                        className="inline-flex items-center gap-1 text-xs text-gray-500 hover:text-indigo-600 px-2 py-1 rounded hover:bg-indigo-50"
                      >
                        <Power className="w-3.5 h-3.5" />{item.is_active ? '停用' : '启用'}
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="flex items-center justify-between border-t border-gray-100 px-4 py-3 text-sm text-gray-500">
            <span>第 {Math.floor(offset / PAGE_SIZE) + 1} 页</span>
            <div className="flex gap-2">
              <button
                type="button"
                disabled={offset === 0 || loading}
                onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
                className="px-3 py-1.5 rounded-lg border border-gray-200 disabled:opacity-50"
              >上一页</button>
              <button
                type="button"
                disabled={users.length < PAGE_SIZE || loading}
                onClick={() => setOffset(offset + PAGE_SIZE)}
                className="px-3 py-1.5 rounded-lg border border-gray-200 disabled:opacity-50"
              >下一页</button>
            </div>
          </div>
        </div>

        <form onSubmit={handleCreate} className="bg-white rounded-xl border border-gray-100 shadow-sm p-5 space-y-3">
          <div className="flex items-center gap-2">
            <UserPlus className="w-4 h-4 text-indigo-600" />
            <h2 className="font-semibold text-gray-800">创建账号</h2>
          </div>
          <div>
            <label htmlFor="new-username" className="block text-sm text-gray-700 mb-1">用户名</label>
            <input
              id="new-username" value={form.username} required minLength={3} maxLength={50}
              onChange={(event) => setForm({ ...form, username: event.target.value })}
              className="w-full px-3 py-2 border border-gray-300 rounded-lg text-sm outline-none focus:ring-2 focus:ring-indigo-500"
            />
          </div>
          <div>
            <label htmlFor="new-email" className="block text-sm text-gray-700 mb-1">邮箱</label>
            <input
              id="new-email" type="email" value={form.email} required
              onChange={(event) => setForm({ ...form, email: event.target.value })}
              className="w-full px-3 py-2 border border-gray-300 rounded-lg text-sm outline-none focus:ring-2 focus:ring-indigo-500"
            />
          </div>
          <div>
            <label htmlFor="new-full-name" className="block text-sm text-gray-700 mb-1">姓名（可选）</label>
            <input
              id="new-full-name" value={form.full_name}
              onChange={(event) => setForm({ ...form, full_name: event.target.value })}
              className="w-full px-3 py-2 border border-gray-300 rounded-lg text-sm outline-none focus:ring-2 focus:ring-indigo-500"
            />
          </div>
          <div>
            <label htmlFor="new-role" className="block text-sm text-gray-700 mb-1">角色</label>
            <select
              id="new-role" value={form.role}
              onChange={(event) => setForm({ ...form, role: event.target.value })}
              className="w-full px-3 py-2 border border-gray-300 rounded-lg text-sm bg-white outline-none focus:ring-2 focus:ring-indigo-500"
            >
              {Object.entries(roleLabels).map(([value, label]) => (
                <option key={value} value={value}>{label}</option>
              ))}
            </select>
          </div>
          <div>
            <label htmlFor="new-password" className="block text-sm text-gray-700 mb-1">初始密码</label>
            <input
              id="new-password" type="password" value={form.password} required autoComplete="new-password"
              onChange={(event) => setForm({ ...form, password: event.target.value })}
              className="w-full px-3 py-2 border border-gray-300 rounded-lg text-sm outline-none focus:ring-2 focus:ring-indigo-500"
            />
            <p className="mt-1 text-xs text-gray-500">至少 8 位，含大小写字母、数字和特殊字符。</p>
          </div>
          <label className="flex items-start gap-2 text-sm text-gray-700">
            <input
              type="checkbox"
              checked={form.must_change_password}
              onChange={(event) => setForm({ ...form, must_change_password: event.target.checked })}
              className="mt-0.5"
            />
            <span>要求首次登录后修改密码（缺省开启）</span>
          </label>
          {createError && (
            <p role="alert" className="flex items-start gap-2 text-sm text-red-600">
              <ShieldAlert className="w-4 h-4 mt-0.5 shrink-0" />{createError}
            </p>
          )}
          <button
            type="submit"
            className="w-full px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700"
          >创建账号</button>
        </form>
      </div>

      {resetTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50">
          <form onSubmit={handleReset} className="w-full max-w-md rounded-xl bg-white p-6 shadow-xl mx-4 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-lg font-semibold text-gray-800">重置 {resetTarget.username} 的密码</h3>
              <button type="button" onClick={() => setResetTarget(null)} className="text-gray-400 hover:text-gray-600">
                <X className="w-5 h-5" />
              </button>
            </div>
            <p className="text-sm text-gray-500">重置后该账号的所有会话失效，下次登录必须修改密码。</p>
            <div>
              <label htmlFor="reset-password" className="block text-sm text-gray-700 mb-1">新密码</label>
              <input
                id="reset-password" type="password" value={newPassword} required autoComplete="new-password"
                onChange={(event) => setNewPassword(event.target.value)}
                className="w-full px-3 py-2 border border-gray-300 rounded-lg text-sm outline-none focus:ring-2 focus:ring-indigo-500"
              />
            </div>
            {resetError && <p role="alert" className="text-sm text-red-600">{resetError}</p>}
            <div className="flex justify-end gap-3">
              <button type="button" onClick={() => setResetTarget(null)} className="px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 rounded-lg">取消</button>
              <button type="submit" className="px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700">重置</button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
