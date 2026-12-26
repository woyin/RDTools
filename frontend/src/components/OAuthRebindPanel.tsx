import { useState, type FormEvent } from 'react';
import { Link2, ShieldCheck, Copy, AlertTriangle, CheckCircle2, RefreshCw } from 'lucide-react';
import { authApi, oauthRebindApi } from '../api/client';
import { describeApiError } from '../lib/apiError';
import useAuth from '../hooks/useAuth';

type RebindPreview = {
  user_id: string;
  email: string;
  provider: string;
  subject: string;
  current_external_id: string;
  new_external_id: string;
  already_bound: boolean;
  eligible: boolean;
  reasons: string[];
  conflict_user_id?: string;
  confirmation_ttl_seconds: number;
};

type RebindConfirmation = {
  provider: string;
  subject: string;
  confirmation_code: string;
  expires_at: string;
  expires_in_seconds: number;
  single_use: boolean;
  completion_endpoint: string;
};

// OAuthRebindPanel is the P07 two-proof account rebind flow for the signed-in
// user: (1) re-confirm the existing account, (2) dry-run preview the new
// identity, (3) request a single-use confirmation code, (4) continue with the
// new identity's OIDC login. The one-time code lives only in component state so
// it is never written to localStorage or placed in a URL; the backend also sets
// an HttpOnly cookie so the browser callback completes without a URL parameter.
export default function OAuthRebindPanel() {
  const { user } = useAuth();
  const accountEmail = typeof user?.email === 'string' ? user.email : '';
  const [subject, setSubject] = useState('');
  const [reauthEmail, setReauthEmail] = useState('');
  const [preview, setPreview] = useState<RebindPreview | null>(null);
  const [confirmation, setConfirmation] = useState<RebindConfirmation | null>(null);
  const [error, setError] = useState('');
  const [status, setStatus] = useState('');
  const [loading, setLoading] = useState(false);
  const [copied, setCopied] = useState(false);

  const reauthenticated = accountEmail !== '' && reauthEmail.trim().toLowerCase() === accountEmail.toLowerCase();

  const reset = () => {
    setSubject('');
    setReauthEmail('');
    setPreview(null);
    setConfirmation(null);
    setError('');
    setStatus('');
    setCopied(false);
  };

  const handlePreview = async (e: FormEvent) => {
    e.preventDefault();
    setError('');
    setStatus('');
    setConfirmation(null);
    setPreview(null);
    const value = subject.trim();
    if (!value.includes('|')) {
      setError('身份标识必须为 issuer|sub（签发方与主体以竖线分隔）');
      return;
    }
    setLoading(true);
    try {
      const res = await oauthRebindApi.preview({ provider: 'oidc', subject: value });
      const data = (res as { data?: RebindPreview }).data;
      if (!data) throw new Error('预演未返回结果');
      setPreview(data);
      setStatus(data.eligible ? '预演通过：可继续确认重绑' : '预演发现阻断项，请先处理');
    } catch (err) {
      setError(describeApiError(err, '重绑预演失败，请稍后重试'));
    } finally {
      setLoading(false);
    }
  };

  const handleConfirm = async () => {
    if (!preview || !preview.eligible || !reauthenticated) return;
    setError('');
    setStatus('');
    setLoading(true);
    try {
      const res = await oauthRebindApi.createConfirmation({ provider: 'oidc', subject: preview.subject });
      const data = (res as { data?: RebindConfirmation }).data;
      if (!data || !data.confirmation_code) throw new Error('确认未返回一次性确认码');
      setConfirmation(data);
      setStatus('已签发一次性确认码，请尽快完成新身份登录');
    } catch (err) {
      setConfirmation(null);
      setError(describeApiError(err, '签发重绑确认失败，请重新预演后重试'));
    } finally {
      setLoading(false);
    }
  };

  const handleCopy = async () => {
    if (!confirmation) return;
    try {
      await navigator.clipboard.writeText(confirmation.confirmation_code);
      setCopied(true);
      setStatus('确认码已复制到剪贴板（请勿粘贴到任何网址或聊天外发）');
    } catch {
      setError('复制失败，请手动选择确认码文本');
    }
  };

  const handleContinueOidc = async () => {
    setError('');
    setLoading(true);
    try {
      const res = await authApi.oidcLogin();
      const authUrl = (res as { data?: { auth_url?: string } }).data?.auth_url;
      if (!authUrl || !/^https?:\/\//i.test(authUrl)) throw new Error('服务端未返回有效的单点登录地址');
      window.location.href = authUrl;
    } catch (err) {
      setError(describeApiError(err, '无法启动新身份单点登录'));
      setLoading(false);
    }
  };

  return (
    <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-6">
      <div className="flex items-center gap-2 mb-2">
        <Link2 className="w-5 h-5 text-indigo-600" />
        <h2 className="text-base font-semibold text-gray-800">企业身份重绑</h2>
      </div>
      <p className="text-xs text-gray-500 mb-4">
        仅可将当前登录账号（{accountEmail || '当前账号'}）绑定到受信任的企业 OIDC 身份。管理员无法代他人绑定或直接接管账号；换绑成功后旧会话会立即失效。
      </p>

      {error && (
        <p role="alert" className="mb-4 text-sm text-red-600">
          {error}
        </p>
      )}
      {status && (
        <div role="status" className="flex items-center gap-2 mb-4 text-sm text-emerald-700">
          <CheckCircle2 className="w-4 h-4 flex-shrink-0" />
          <span>{status}</span>
        </div>
      )}

      {!confirmation && (
        <form onSubmit={handlePreview} className="space-y-4">
          <div>
            <label htmlFor="oauth-rebind-subject" className="block text-sm font-medium text-gray-700 mb-1">
              新身份标识（issuer|sub）
            </label>
            <input
              id="oauth-rebind-subject"
              type="text"
              value={subject}
              onChange={(e) => { setSubject(e.target.value); setPreview(null); }}
              placeholder="https://idp.example.com|subject-id"
              className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none text-sm"
              required
            />
          </div>
          <div className="flex justify-end">
            <button
              type="submit"
              disabled={loading || subject.trim() === ''}
              className="px-4 py-2 text-sm bg-white border border-indigo-600 text-indigo-700 rounded-lg hover:bg-indigo-50 transition-colors disabled:opacity-60"
            >
              {loading ? '预演中...' : '预演（只读）'}
            </button>
          </div>
        </form>
      )}

      {preview && !confirmation && (
        <div className="mt-4 space-y-3">
          <dl className="grid grid-cols-1 gap-2 text-sm text-gray-700 bg-gray-50 rounded-lg p-4">
            <div className="flex justify-between gap-4">
              <dt className="text-gray-500">当前绑定</dt>
              <dd className="break-all text-right">{preview.current_external_id || '（未绑定）'}</dd>
            </div>
            <div className="flex justify-between gap-4">
              <dt className="text-gray-500">新绑定</dt>
              <dd className="break-all text-right">{preview.new_external_id}</dd>
            </div>
            <div className="flex justify-between gap-4">
              <dt className="text-gray-500">账号邮箱</dt>
              <dd className="break-all text-right">{preview.email}</dd>
            </div>
          </dl>

          {!preview.eligible && (
            <div role="alert" className="flex items-start gap-2 text-sm text-amber-800 bg-amber-50 border border-amber-200 rounded-lg p-3">
              <AlertTriangle className="w-4 h-4 flex-shrink-0 mt-0.5" />
              <ul className="list-disc pl-4 space-y-1">
                {preview.reasons.map((reason) => (
                  <li key={reason}>{reason}</li>
                ))}
              </ul>
            </div>
          )}

          {preview.eligible && (
            <div className="space-y-3 border-t border-gray-100 pt-3">
              <div className="flex items-center gap-2 text-sm font-medium text-gray-700">
                <ShieldCheck className="w-4 h-4 text-indigo-600" />
                账号再确认
              </div>
              <label htmlFor="oauth-rebind-reauth" className="block text-xs text-gray-500">
                为确认是本人操作，请输入当前账号邮箱：{accountEmail}
              </label>
              <input
                id="oauth-rebind-reauth"
                type="email"
                value={reauthEmail}
                onChange={(e) => setReauthEmail(e.target.value)}
                autoComplete="off"
                className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none text-sm"
              />
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => { setPreview(null); setReauthEmail(''); }}
                  className="px-4 py-2 text-sm text-gray-600 rounded-lg hover:bg-gray-100"
                >
                  取消
                </button>
                <button
                  type="button"
                  onClick={handleConfirm}
                  disabled={loading || !reauthenticated}
                  className="px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 transition-colors disabled:opacity-60"
                >
                  {loading ? '签发中...' : '确认并获取一次性确认码'}
                </button>
              </div>
            </div>
          )}
        </div>
      )}

      {confirmation && (
        <div className="mt-4 space-y-3">
          <div className="p-4 bg-indigo-50 border border-indigo-200 rounded-lg space-y-2">
            <p className="text-sm font-medium text-indigo-900">一次性确认码（仅显示一次）</p>
            <code
              data-testid="oauth-rebind-code"
              className="block break-all bg-white border border-indigo-200 rounded px-3 py-2 text-sm text-indigo-800"
            >
              {confirmation.confirmation_code}
            </code>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={handleCopy}
                className="inline-flex items-center gap-1 px-3 py-1.5 text-xs border border-indigo-300 text-indigo-700 rounded-lg hover:bg-indigo-100"
              >
                <Copy className="w-3.5 h-3.5" />
                {copied ? '已复制' : '复制'}
              </button>
              <span className="text-xs text-gray-500">
                有效期至 {new Date(confirmation.expires_at).toLocaleString()}（约 {confirmation.expires_in_seconds} 秒）
              </span>
            </div>
            <p className="text-xs text-amber-800">
              请勿把确认码放进网址、聊天或日志；离开本页后无法再次查看。确认码仅可使用一次，换绑成功后旧登录立即失效。
            </p>
          </div>
          <div className="flex flex-wrap justify-end gap-2">
            <button
              type="button"
              onClick={reset}
              className="inline-flex items-center gap-1 px-4 py-2 text-sm text-gray-600 rounded-lg hover:bg-gray-100"
            >
              <RefreshCw className="w-4 h-4" />
              重新开始
            </button>
            <button
              type="button"
              onClick={handleContinueOidc}
              disabled={loading}
              className="px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 transition-colors disabled:opacity-60"
            >
              {loading ? '跳转中...' : '使用新身份登录并完成换绑'}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
