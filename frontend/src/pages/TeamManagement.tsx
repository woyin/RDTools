import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { Users, UserPlus, Shield, Crown, Eye, Trash2, X, Search, type LucideIcon } from 'lucide-react';
import { teamsApi, projectsApi, teamNormsApi, portfoliosApi } from '../api/client';
import { describeApiError } from '../lib/apiError';

type Project = { id: string | number; name: string };

type Member = {
  id: number | string;
  user_id: number | string;
  name: string;
  email: string;
  role: string;
  joined_at?: string;
  avatar_color?: string;
};

// Raw member rows from the API may carry alternate name/date fields that the
// page normalizes into `Member` shape.
type MemberRow = Member & { full_name?: string; username?: string; created_at?: string };

type User = { id: number | string; name?: string; email?: string };

// The candidate endpoint pages results; the native select shows one page.
const CANDIDATE_LIMIT = 200;

type RoleConfig = { label: string; color: string; icon: LucideIcon };
const roleConfig: Record<string, RoleConfig> = {
  owner: { label: '拥有者', color: 'bg-purple-100 text-purple-700', icon: Crown },
  admin: { label: '管理员', color: 'bg-red-100 text-red-700', icon: Shield },
  member: { label: '成员', color: 'bg-blue-100 text-blue-700', icon: Users },
  viewer: { label: '观察者', color: 'bg-gray-100 text-gray-600', icon: Eye },
};

const roleOptions = ['owner', 'admin', 'member', 'viewer'];

type NewMemberForm = { user_id: string; role: string };

// 团队规范（E22）：优先级 team+project > team > project_dod > system。
// 未设置的键会继承下一层基线，所以表单用「未设置」保留继承语义。
type TeamOption = { id: string; name: string };

type TeamNormsRow = {
  id: string | null;
  team_id: string;
  project_id?: string | null;
  norms: Record<string, unknown>;
  version: number;
  updated_at?: string | null;
  inherited_from?: string | null;
};

type NormsForm = {
  overrideClauses: boolean;
  clauses: string[];
  enforce_on_done: string;
  require_spec_gate_on_start: string;
  max_pending_reviews_warn: string;
  max_pending_reviews_crit: string;
  rework_rate_warn_pct: string;
  rework_rate_crit_pct: string;
};

const normClauseOptions = [
  { value: 'independent_code_review', label: '独立代码评审' },
  { value: 'independent_seen_red_test', label: '独立见证红灯测试' },
  { value: 'contract_verified', label: '契约已验证' },
];

const triStateOptions = [
  { value: '', label: '继承（未设置）' },
  { value: 'true', label: '是' },
  { value: 'false', label: '否' },
];

function requestError(error: unknown): string {
  const status = (error as { response?: { status?: number } })?.response?.status;
  // The server usually names the missing permission; keep a page-specific
  // hint for 403 bodies that do not carry a detail.
  if (status === 403) return describeApiError(error, '没有权限管理此项目的成员');
  return describeApiError(error, status ? `请求失败（HTTP ${status}）` : '网络请求失败');
}

const normTriStateFields = [
  ['enforce_on_done', '完成时强制门禁'],
  ['require_spec_gate_on_start', '开始时要求规格门禁'],
] as const;

const normNumberFields = [
  ['max_pending_reviews_warn', '待评审告警阈值'],
  ['max_pending_reviews_crit', '待评审严重阈值'],
  ['rework_rate_warn_pct', '返工率告警阈值(%)'],
  ['rework_rate_crit_pct', '返工率严重阈值(%)'],
] as const;

function normsFormFrom(row: TeamNormsRow | null): NormsForm {
  const norms = row?.norms || {};
  const boolText = (value: unknown) => (typeof value === 'boolean' ? String(value) : '');
  const numberText = (value: unknown) => (typeof value === 'number' ? String(value) : '');
  return {
    overrideClauses: Array.isArray(norms.enabled_clauses),
    clauses: Array.isArray(norms.enabled_clauses) ? norms.enabled_clauses.filter((item): item is string => typeof item === 'string') : [],
    enforce_on_done: boolText(norms.enforce_on_done),
    require_spec_gate_on_start: boolText(norms.require_spec_gate_on_start),
    max_pending_reviews_warn: numberText(norms.max_pending_reviews_warn),
    max_pending_reviews_crit: numberText(norms.max_pending_reviews_crit),
    rework_rate_warn_pct: numberText(norms.rework_rate_warn_pct),
    rework_rate_crit_pct: numberText(norms.rework_rate_crit_pct),
  };
}

// 表单只编辑这 7 个闭合字段；其余键（未知键）必须原样保留，避免保存时丢失。
const knownNormKeys = new Set([
  'enabled_clauses',
  'enforce_on_done',
  'require_spec_gate_on_start',
  'max_pending_reviews_warn',
  'max_pending_reviews_crit',
  'rework_rate_warn_pct',
  'rework_rate_crit_pct',
]);

function normsPayload(form: NormsForm, original: Record<string, unknown>): Record<string, unknown> {
  const payload: Record<string, unknown> = { ...original };
  if (form.overrideClauses) payload.enabled_clauses = form.clauses;
  else if (Array.isArray(original.enabled_clauses)) delete payload.enabled_clauses;
  for (const key of ['enforce_on_done', 'require_spec_gate_on_start'] as const) {
    if (form[key] === 'true') payload[key] = true;
    else if (form[key] === 'false') payload[key] = false;
    // 只有标准布尔值才会在“继承”时被移除；非标准存量值保持原样。
    else if (typeof original[key] === 'boolean') delete payload[key];
  }
  for (const key of ['max_pending_reviews_warn', 'max_pending_reviews_crit', 'rework_rate_warn_pct', 'rework_rate_crit_pct'] as const) {
    const text = form[key].trim();
    if (!text) {
      if (typeof original[key] === 'number') delete payload[key];
      continue;
    }
    const value = Number(text);
    if (Number.isFinite(value)) payload[key] = value;
  }
  return payload;
}

function invalidNormNumberField(form: NormsForm): string | null {
  for (const [key, label] of normNumberFields) {
    const text = form[key].trim();
    if (text && !Number.isFinite(Number(text))) return label;
  }
  return null;
}

function TeamNormsPanel({ projectId }: { projectId: string }) {
  const [teams, setTeams] = useState<TeamOption[]>([]);
  const [teamsLoading, setTeamsLoading] = useState(true);
  const [teamsError, setTeamsError] = useState('');
  const [teamsReload, setTeamsReload] = useState(0);
  const [selectedTeamId, setSelectedTeamId] = useState('');
  const [norms, setNorms] = useState<TeamNormsRow | null>(null);
  const [normsLoading, setNormsLoading] = useState(false);
  const [normsError, setNormsError] = useState('');
  const [normsReload, setNormsReload] = useState(0);
  const [portfolios, setPortfolios] = useState<TeamOption[]>([]);
  const [portfoliosError, setPortfoliosError] = useState('');
  const [showCreateTeam, setShowCreateTeam] = useState(false);
  const [createTeamNotice, setCreateTeamNotice] = useState('');

  useEffect(() => {
    let active = true;
    setTeamsLoading(true);
    setTeamsError('');
    teamsApi.list()
      .then((res) => {
        if (!active) return;
        const rows = ((res.data || []) as Array<{ id: string; name: string }>);
        setTeams(rows);
        setSelectedTeamId((current) => (
          current && rows.some((team) => team.id === current) ? current : rows[0]?.id || ''
        ));
      })
      .catch((error: unknown) => {
        if (!active) return;
        setTeams([]);
        setTeamsError('团队列表加载失败：' + requestError(error));
      })
      .finally(() => {
        if (active) setTeamsLoading(false);
      });
    return () => { active = false; };
  }, [teamsReload]);

  useEffect(() => {
    let active = true;
    portfoliosApi.list()
      .then((res) => {
        if (!active) return;
        setPortfolios((res.data || []) as TeamOption[]);
        setPortfoliosError('');
      })
      .catch((error: unknown) => {
        if (!active) return;
        setPortfolios([]);
        setPortfoliosError('组合列表加载失败：' + requestError(error));
      });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (!selectedTeamId) {
      setNorms(null);
      setNormsError('');
      return;
    }
    let active = true;
    setNormsLoading(true);
    setNormsError('');
    teamNormsApi.get(selectedTeamId, projectId || undefined)
      .then((res) => {
        if (active) setNorms((res.data || null) as TeamNormsRow | null);
      })
      .catch((error: unknown) => {
        if (!active) return;
        setNorms(null);
        setNormsError('团队规范加载失败：' + requestError(error));
      })
      .finally(() => {
        if (active) setNormsLoading(false);
      });
    return () => { active = false; };
  }, [selectedTeamId, projectId, normsReload]);

  return (
    <section className="mt-6 bg-white rounded-xl shadow-sm border border-gray-100 p-5">
      <div className="flex items-start justify-between gap-3 mb-4">
        <div>
          <h2 className="font-semibold text-gray-800">团队规范</h2>
          <p className="text-sm text-gray-500 mt-1">
            生效优先级：团队+项目规范 &gt; 团队规范 &gt; 项目 DoD 策略 &gt; 系统默认；未设置的键继承下一层基线
          </p>
        </div>
        <div className="flex items-center gap-3 shrink-0">
          <button
            type="button"
            onClick={() => {
              setShowCreateTeam((open) => !open);
              setCreateTeamNotice('');
            }}
            className="text-sm text-indigo-600 hover:text-indigo-800"
          >
            新建团队
          </button>
          <button
            type="button"
            onClick={() => setNormsReload((key) => key + 1)}
            className="text-sm text-gray-600 hover:text-indigo-600"
          >
            刷新
          </button>
        </div>
      </div>

      {createTeamNotice && <p role="status" className="mb-3 rounded-lg bg-green-50 px-3 py-2 text-sm text-green-700">{createTeamNotice}</p>}

      {showCreateTeam && (
        <TeamCreateForm
          portfolios={portfolios}
          portfoliosError={portfoliosError}
          onCancel={() => setShowCreateTeam(false)}
          onCreated={(row, name) => {
            setTeams((current) => [...current, row]);
            setSelectedTeamId(row.id || '');
            setShowCreateTeam(false);
            setCreateTeamNotice('团队「' + (row.name || name) + '」已创建');
          }}
        />
      )}

      {teamsError && (
        <div role="alert" className="mb-3 flex items-center justify-between gap-3 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">
          <span>{teamsError}</span>
          <button type="button" onClick={() => setTeamsReload((key) => key + 1)} className="shrink-0 underline">重试</button>
        </div>
      )}

      <div className="flex flex-wrap items-end gap-4">
        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1" htmlFor="team-norms-team">团队</label>
          <select
            id="team-norms-team"
            value={selectedTeamId}
            onChange={(e) => setSelectedTeamId(e.target.value)}
            className="px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none text-sm bg-white min-w-[200px]"
          >
            {teamsLoading && <option value="">团队加载中...</option>}
            {!teamsLoading && teams.length === 0 && <option value="">暂无可管理团队</option>}
            {teams.map((team) => (
              <option key={team.id} value={team.id}>{team.name}</option>
            ))}
          </select>
        </div>
        <p className="text-sm text-gray-500 pb-2">
          作用范围：{projectId ? '当前所选项目（团队+项目规范）' : '团队全局（未选择项目）'}
        </p>
      </div>

      {normsError && (
        <div role="alert" className="mt-3 flex items-center justify-between gap-3 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">
          <span>{normsError}</span>
          <button type="button" onClick={() => setNormsReload((key) => key + 1)} className="shrink-0 underline">重试</button>
        </div>
      )}
      {normsLoading && <p className="mt-3 text-sm text-gray-500">团队规范加载中...</p>}
      {!teamsLoading && !teamsError && teams.length === 0 && (
        <p className="mt-3 text-sm text-gray-400">当前没有可查看的团队，无法编辑团队规范</p>
      )}
      {selectedTeamId && !normsError && norms && (
        <NormsEditor
          key={selectedTeamId + ':' + (projectId || '') + ':' + norms.version + ':' + (norms.updated_at || '')}
          teamId={selectedTeamId}
          projectId={projectId}
          norms={norms}
          onReload={() => setNormsReload((key) => key + 1)}
        />
      )}
    </section>
  );
}

function TeamCreateForm({
  portfolios,
  portfoliosError,
  onCancel,
  onCreated,
}: {
  portfolios: TeamOption[];
  portfoliosError: string;
  onCancel: () => void;
  onCreated: (row: TeamOption, name: string) => void;
}) {
  const [form, setForm] = useState({ name: '', key: '', portfolio_id: '' });
  const [error, setError] = useState('');
  const [creating, setCreating] = useState(false);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    const name = form.name.trim();
    const key = form.key.trim();
    if (!name) {
      setError('团队名称不能为空');
      return;
    }
    if (!key) {
      setError('团队标识不能为空');
      return;
    }
    setCreating(true);
    setError('');
    const payload: Record<string, unknown> = { name, key };
    if (form.portfolio_id) payload.portfolio_id = form.portfolio_id;
    try {
      const res = await teamsApi.create(payload);
      const row = (res.data || { id: '', name }) as TeamOption;
      onCreated(row, name);
    } catch (err: unknown) {
      const status = (err as { response?: { status?: number } })?.response?.status;
      if (status === 403) setError('创建团队失败：' + describeApiError(err, '仅管理员或经理可以创建团队'));
      else setError('创建团队失败：' + requestError(err));
    } finally {
      setCreating(false);
    }
  };

  return (
    <form onSubmit={handleSubmit} className="mb-4 rounded-lg border border-gray-200 bg-gray-50 p-4 space-y-3">
      <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1" htmlFor="new-team-name">团队名称</label>
          <input
            id="new-team-name"
            type="text"
            value={form.name}
            onChange={(e) => setForm({ ...form, name: e.target.value })}
            className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm bg-white"
            placeholder="例如：平台团队"
          />
        </div>
        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1" htmlFor="new-team-key">团队标识</label>
          <input
            id="new-team-key"
            type="text"
            value={form.key}
            onChange={(e) => setForm({ ...form, key: e.target.value.toUpperCase() })}
            className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm bg-white"
            placeholder="例如：PLATFORM"
          />
        </div>
        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1" htmlFor="new-team-portfolio">所属组合（可选）</label>
          <select
            id="new-team-portfolio"
            value={form.portfolio_id}
            onChange={(e) => setForm({ ...form, portfolio_id: e.target.value })}
            className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm bg-white"
          >
            <option value="">不属于任何组合</option>
            {portfolios.map((portfolio) => (
              <option key={portfolio.id} value={portfolio.id}>{portfolio.name}</option>
            ))}
          </select>
          {portfoliosError && <p className="mt-1 text-xs text-amber-700">{portfoliosError}</p>}
        </div>
      </div>
      {error && <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>}
      <div className="flex justify-end gap-3">
        <button type="button" onClick={onCancel} className="px-3 py-1.5 text-sm text-gray-700 hover:bg-gray-100 rounded-lg">
          取消
        </button>
        <button
          type="submit"
          disabled={creating}
          className="px-3 py-1.5 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 disabled:opacity-50"
        >
          {creating ? '创建中...' : '创建团队'}
        </button>
      </div>
    </form>
  );
}

function NormsStatusLine({ norms }: { norms: TeamNormsRow }) {
  const inherited = norms.id === null || norms.inherited_from === 'project_dod';
  return (
    <p className="mt-3 rounded-lg bg-gray-50 border border-gray-100 px-3 py-2 text-sm text-gray-600">
      {inherited
        ? '当前范围尚未保存团队规范，生效值继承自项目 DoD 策略（inherited_from=' + (norms.inherited_from || 'project_dod') + '）'
        : '已保存团队规范，版本 ' + norms.version + (norms.updated_at ? '，更新于 ' + norms.updated_at : '')}
    </p>
  );
}

function NormsEditor({
  teamId,
  projectId,
  norms,
  onReload,
}: {
  teamId: string;
  projectId: string;
  norms: TeamNormsRow;
  onReload: () => void;
}) {
  const [current, setCurrent] = useState<TeamNormsRow>(norms);
  const [form, setForm] = useState<NormsForm>(() => normsFormFrom(norms));
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState('');
  const [conflict, setConflict] = useState(false);
  const [notice, setNotice] = useState('');

  const unknownKeys = Object.keys(current.norms || {}).filter((key) => !knownNormKeys.has(key));

  const handleSave = async (e: FormEvent) => {
    e.preventDefault();
    const badNumber = invalidNormNumberField(form);
    if (badNumber) {
      setSaveError('保存失败：' + badNumber + ' 必须是数字');
      return;
    }
    setSaving(true);
    setSaveError('');
    setConflict(false);
    setNotice('');
    const payload: Record<string, unknown> = { norms: normsPayload(form, current.norms || {}), version: current.version };
    if (projectId) payload.project_id = projectId;
    try {
      const res = await teamNormsApi.put(teamId, payload);
      const row = (res.data || { ...current, version: current.version + 1 }) as TeamNormsRow;
      setCurrent(row);
      setForm(normsFormFrom(row));
      setNotice('团队规范已保存（版本 ' + row.version + '）');
    } catch (error: unknown) {
      const status = (error as { response?: { status?: number } })?.response?.status;
      if (status === 409) {
        setConflict(true);
        setSaveError('保存失败：团队规范已被其他人修改（版本冲突），请重新加载后再保存');
      } else if (status === 403) {
        setSaveError('保存失败：' + describeApiError(error, '只有团队所有者、管理员或平台管理员可以修改团队规范'));
      } else {
        setSaveError('保存失败：' + requestError(error));
      }
    } finally {
      setSaving(false);
    }
  };

  return (
    <>
      <NormsStatusLine norms={current} />
      {unknownKeys.length > 0 && (
        <p data-testid="norms-unknown-notice" className="mt-3 rounded-lg bg-amber-50 border border-amber-200 px-3 py-2 text-sm text-amber-800">
          该规范还包含 {unknownKeys.length} 个此表单不支持的字段（{unknownKeys.join('、')}）：保存时会原样保留、不会丢失，如需修改请通过其他方式编辑。
        </p>
      )}
      <form onSubmit={handleSave} className="mt-4 space-y-4">
        <ClauseFields form={form} setForm={setForm} />
        <GateFields form={form} setForm={setForm} />
        {saveError && (
          <div role="alert" className="flex items-center justify-between gap-3 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">
            <span>{saveError}</span>
            {conflict && <button type="button" onClick={onReload} className="shrink-0 underline">重新加载</button>}
          </div>
        )}
        {notice && <p role="status" className="rounded-lg bg-green-50 px-3 py-2 text-sm text-green-700">{notice}</p>}
        <div className="flex justify-end">
          <button
            type="submit"
            disabled={saving}
            className="px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 disabled:opacity-50 disabled:cursor-not-allowed"
          >
            {saving ? '保存中...' : '保存团队规范'}
          </button>
        </div>
      </form>
    </>
  );
}

function ClauseFields({ form, setForm }: { form: NormsForm; setForm: (next: NormsForm) => void }) {
  const toggleClause = (clause: string) => {
    const clauses = form.clauses.includes(clause)
      ? form.clauses.filter((item) => item !== clause)
      : [...form.clauses, clause];
    setForm({ ...form, clauses });
  };
  return (
    <div>
      <label className="flex items-center gap-2 text-sm font-medium text-gray-700">
        <input
          type="checkbox"
          checked={form.overrideClauses}
          onChange={(e) => setForm({ ...form, overrideClauses: e.target.checked })}
        />
        覆盖 DoD 条款（不勾选则继承项目 DoD 条款）
      </label>
      {form.overrideClauses && (
        <div className="mt-2 flex flex-wrap gap-3 pl-6">
          {normClauseOptions.map((clause) => (
            <label key={clause.value} className="flex items-center gap-1.5 text-sm text-gray-700">
              <input
                type="checkbox"
                checked={form.clauses.includes(clause.value)}
                onChange={() => toggleClause(clause.value)}
              />
              {clause.label}
            </label>
          ))}
        </div>
      )}
    </div>
  );
}

function GateFields({ form, setForm }: { form: NormsForm; setForm: (next: NormsForm) => void }) {
  return (
    <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
      {normTriStateFields.map(([key, label]) => (
        <div key={key}>
          <label className="block text-sm font-medium text-gray-700 mb-1" htmlFor={'norm-' + key}>{label}</label>
          <select
            id={'norm-' + key}
            value={form[key]}
            onChange={(e) => setForm({ ...form, [key]: e.target.value })}
            className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm bg-white"
          >
            {triStateOptions.map((option) => (
              <option key={option.value} value={option.value}>{option.label}</option>
            ))}
          </select>
        </div>
      ))}
      {normNumberFields.map(([key, label]) => (
        <div key={key}>
          <label className="block text-sm font-medium text-gray-700 mb-1" htmlFor={'norm-' + key}>{label}</label>
          <input
            id={'norm-' + key}
            type="number"
            value={form[key]}
            onChange={(e) => setForm({ ...form, [key]: e.target.value })}
            placeholder="留空则继承"
            className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm"
          />
        </div>
      ))}
    </div>
  );
}

export default function TeamManagement() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [projectsError, setProjectsError] = useState('');
  const [selectedProjectId, setSelectedProjectId] = useState('');
  const [members, setMembers] = useState<Member[]>([]);
  const [membersError, setMembersError] = useState('');
  const [membersReloadKey, setMembersReloadKey] = useState(0);
  const [availableUsers, setAvailableUsers] = useState<User[]>([]);
  const [candidatesError, setCandidatesError] = useState('');
  const [candidatesLoading, setCandidatesLoading] = useState(false);
  const [candidateQuery, setCandidateQuery] = useState('');
  const [showAddModal, setShowAddModal] = useState(false);
  const [showRoleModal, setShowRoleModal] = useState<number | string | null>(null);
  const [newMember, setNewMember] = useState<NewMemberForm>({ user_id: '', role: 'member' });
  const [addError, setAddError] = useState('');
  const [actionError, setActionError] = useState('');

  useEffect(() => {
    let active = true;
    projectsApi.list()
      .then((res) => {
        if (!active) return;
        const rows = (res.data || []) as Project[];
        setProjects(rows);
        setProjectsError('');
        setSelectedProjectId((current) => (
          current && rows.some((p) => String(p.id) === current) ? current : String(rows[0]?.id || '')
        ));
      })
      .catch((error: unknown) => {
        if (!active) return;
        setProjects([]);
        setSelectedProjectId('');
        setProjectsError(`项目列表加载失败：${requestError(error)}`);
      });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (!selectedProjectId) {
      setMembers([]);
      setMembersError('');
      return;
    }
    let active = true;
    setMembersError('');
    teamsApi.listMembers(selectedProjectId)
      .then((res) => {
        if (!active) return;
        const rows = (res.data || []) as MemberRow[];
        setMembers(rows.map((m) => ({
          ...m,
          name: m.full_name || m.username || m.name || '',
          email: m.email || '',
          joined_at: m.joined_at || m.created_at || '',
        })));
      })
      .catch((error: unknown) => {
        if (!active) return;
        setMembers([]);
        setMembersError(`成员列表加载失败：${requestError(error)}`);
      });
    return () => { active = false; };
  }, [selectedProjectId, membersReloadKey]);

  const loadCandidates = useCallback(async (projectId: string, query: string) => {
    if (!projectId) {
      setAvailableUsers([]);
      return;
    }
    setCandidatesLoading(true);
    try {
      const res = await teamsApi.listCandidateUsers(projectId, {
        q: query.trim() || undefined,
        limit: CANDIDATE_LIMIT,
      });
      const rows = (res.data || []) as Array<User & { full_name?: string; username?: string }>;
      setAvailableUsers(rows.map((u) => ({
        ...u,
        name: u.full_name || u.username || u.name || '',
      })));
      setCandidatesError('');
    } catch (error) {
      setAvailableUsers([]);
      setCandidatesError(`候选用户加载失败：${requestError(error)}`);
    } finally {
      setCandidatesLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!showAddModal || !selectedProjectId) return;
    const timer = window.setTimeout(() => {
      void loadCandidates(selectedProjectId, candidateQuery);
    }, candidateQuery ? 300 : 0);
    return () => window.clearTimeout(timer);
  }, [showAddModal, selectedProjectId, candidateQuery, loadCandidates]);

  const handleAddMember = async (e: FormEvent) => {
    e.preventDefault();
    const user = availableUsers.find((u) => String(u.id) === String(newMember.user_id));
    if (!user || !selectedProjectId) return;
    setAddError('');
    try {
      const res = await teamsApi.addMember(selectedProjectId, { user_id: user.id, role: newMember.role });
      setMembers((current) => [...current, res.data]);
    } catch (error) {
      setAddError(requestError(error));
      if ((error as { response?: { status?: number } })?.response?.status === 409) {
        // The user joined meanwhile: refresh the list and drop them from the candidates.
        setMembersReloadKey((key) => key + 1);
        void loadCandidates(selectedProjectId, candidateQuery);
      }
      return;
    }
    setShowAddModal(false);
    setNewMember({ user_id: '', role: 'member' });
    setCandidateQuery('');
  };

  const handleChangeRole = async (member: Member, newRole: string) => {
    setActionError('');
    try {
      await teamsApi.updateMember(selectedProjectId, String(member.user_id), { role: newRole });
    } catch (error) {
      setActionError(`更改角色失败：${requestError(error)}`);
      setShowRoleModal(null);
      return;
    }
    setMembers((current) => current.map((m) => (m.id === member.id ? { ...m, role: newRole } : m)));
    setShowRoleModal(null);
  };

  const handleRemove = async (member: Member) => {
    if (!confirm(`确定要移除成员 ${member.name} 吗？`)) return;
    setActionError('');
    try {
      await teamsApi.removeMember(selectedProjectId, String(member.user_id));
    } catch (error) {
      setActionError(`移除成员失败：${requestError(error)}`);
      return;
    }
    setMembers((current) => current.filter((m) => m.id !== member.id));
  };

  const roleCounts = members.reduce<Record<string, number>>((acc, m) => {
    acc[m.role] = (acc[m.role] || 0) + 1;
    return acc;
  }, {});

  return (
    <div>
      <div className="flex items-center justify-between mb-6">
        <div>
          <h1 className="text-xl font-bold text-gray-800">团队管理</h1>
          <p className="text-sm text-gray-500 mt-1">管理项目团队成员和权限</p>
        </div>
        <button
          onClick={() => { setAddError(''); setCandidatesError(''); setShowAddModal(true); }}
          disabled={!selectedProjectId}
          className="flex items-center gap-2 bg-indigo-600 text-white px-4 py-2.5 rounded-lg hover:bg-indigo-700 transition-colors text-sm font-medium disabled:opacity-50 disabled:cursor-not-allowed"
        >
          <UserPlus className="w-4 h-4" />
          添加成员
        </button>
      </div>

      {projectsError && <p role="alert" className="mb-4 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{projectsError}</p>}
      {membersError && <p role="alert" className="mb-4 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{membersError}</p>}
      {actionError && <p role="alert" className="mb-4 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{actionError}</p>}

      {/* Project Selector */}
      <div className="mb-6">
        <label className="block text-sm font-medium text-gray-700 mb-1">选择项目</label>
        <select
          value={selectedProjectId}
          onChange={(e) => setSelectedProjectId(e.target.value)}
          className="w-full max-w-xs px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none text-sm"
        >
          {projects.length === 0 && <option value="">暂无可管理项目</option>}
          {projects.map((p) => (
            <option key={p.id} value={p.id}>{p.name}</option>
          ))}
        </select>
      </div>

      {/* Stats Bar */}
      <div className="grid grid-cols-2 md:grid-cols-5 gap-3 mb-6">
        <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-4">
          <div className="flex items-center gap-2 mb-1">
            <Users className="w-4 h-4 text-indigo-600" />
            <span className="text-xs text-gray-500">总成员</span>
          </div>
          <p className="text-2xl font-bold text-gray-800">{members.length}</p>
        </div>
        {roleOptions.map((role) => {
          const config = roleConfig[role];
          const Icon = config.icon;
          return (
            <div key={role} className="bg-white rounded-xl shadow-sm border border-gray-100 p-4">
              <div className="flex items-center gap-2 mb-1">
                <Icon className="w-4 h-4 text-gray-500" />
                <span className="text-xs text-gray-500">{config.label}</span>
              </div>
              <p className="text-2xl font-bold text-gray-800">{roleCounts[role] || 0}</p>
            </div>
          );
        })}
      </div>

      {/* Member Table */}
      <div className="bg-white rounded-xl shadow-sm border border-gray-100 overflow-hidden">
        <table className="w-full">
          <thead>
            <tr className="bg-gray-50 border-b border-gray-100">
              <th className="text-left px-4 py-3 text-xs font-medium text-gray-500 uppercase tracking-wider">成员</th>
              <th className="text-left px-4 py-3 text-xs font-medium text-gray-500 uppercase tracking-wider">邮箱</th>
              <th className="text-left px-4 py-3 text-xs font-medium text-gray-500 uppercase tracking-wider">角色</th>
              <th className="text-left px-4 py-3 text-xs font-medium text-gray-500 uppercase tracking-wider">加入时间</th>
              <th className="text-right px-4 py-3 text-xs font-medium text-gray-500 uppercase tracking-wider">操作</th>
            </tr>
          </thead>
          <tbody>
            {members.length === 0 && (
              <tr>
                <td colSpan={5} className="px-4 py-8 text-center text-sm text-gray-400">
                  {selectedProjectId ? '该项目暂无成员' : '请先选择项目'}
                </td>
              </tr>
            )}
            {members.map((member) => {
              const config = roleConfig[member.role] || roleConfig.member;
              return (
                <tr key={member.id} className="border-b border-gray-50 last:border-0 hover:bg-gray-50 transition-colors">
                  <td className="px-4 py-3">
                    <div className="flex items-center gap-3">
                      <div className={`w-8 h-8 rounded-full ${member.avatar_color || 'bg-indigo-500'} flex items-center justify-center text-white text-sm font-medium`}>
                        {member.name.charAt(0)}
                      </div>
                      <span className="text-sm font-medium text-gray-800">{member.name}</span>
                    </div>
                  </td>
                  <td className="px-4 py-3 text-sm text-gray-500">{member.email}</td>
                  <td className="px-4 py-3">
                    <span className={`text-xs px-2 py-1 rounded-full font-medium ${config.color}`}>
                      {config.label}
                    </span>
                  </td>
                  <td className="px-4 py-3 text-sm text-gray-400">{member.joined_at}</td>
                  <td className="px-4 py-3">
                    <div className="flex items-center justify-end gap-2">
                      <div className="relative">
                        <button
                          onClick={() => setShowRoleModal(showRoleModal === member.id ? null : member.id)}
                          className="text-xs text-gray-500 hover:text-indigo-600 px-2 py-1 rounded hover:bg-indigo-50 transition-colors"
                        >
                          更改角色
                        </button>
                        {showRoleModal === member.id && (
                          <div className="absolute right-0 top-full mt-1 bg-white rounded-lg shadow-lg border border-gray-200 py-1 z-10 w-32">
                            {roleOptions.map((role) => (
                              <button
                                key={role}
                                onClick={() => handleChangeRole(member, role)}
                                className={`w-full text-left px-3 py-1.5 text-sm hover:bg-gray-50 ${member.role === role ? 'text-indigo-600 font-medium' : 'text-gray-700'}`}
                              >
                                {roleConfig[role].label}
                              </button>
                            ))}
                          </div>
                        )}
                      </div>
                      <button
                        onClick={() => handleRemove(member)}
                        className="text-gray-400 hover:text-red-600 p-1 rounded hover:bg-red-50 transition-colors"
                      >
                        <Trash2 className="w-4 h-4" />
                      </button>
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <TeamNormsPanel projectId={selectedProjectId} />

      {/* Add Member Modal */}
      {showAddModal && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
          <div className="bg-white rounded-xl shadow-xl w-full max-w-md mx-4 p-6">
            <div className="flex items-center justify-between mb-5">
              <h3 className="text-lg font-semibold text-gray-800">添加成员</h3>
              <button onClick={() => setShowAddModal(false)} className="text-gray-400 hover:text-gray-600">
                <X className="w-5 h-5" />
              </button>
            </div>
            {candidatesError && <p role="alert" className="mb-3 text-sm text-red-600">{candidatesError}</p>}
            <form onSubmit={handleAddMember} className="space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">搜索用户</label>
                <div className="relative">
                  <Search className="w-4 h-4 text-gray-400 absolute left-3 top-1/2 -translate-y-1/2" />
                  <input
                    type="search"
                    value={candidateQuery}
                    onChange={(e) => setCandidateQuery(e.target.value)}
                    placeholder="按用户名、姓名或邮箱搜索"
                    className="w-full pl-9 pr-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none text-sm"
                  />
                </div>
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">选择用户</label>
                <select
                  value={newMember.user_id}
                  onChange={(e) => setNewMember({ ...newMember, user_id: e.target.value })}
                  className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
                  required
                >
                  <option value="">{candidatesLoading ? '加载中...' : '请选择用户'}</option>
                  {availableUsers.map((u) => (
                    <option key={u.id} value={u.id}>{u.email ? `${u.name} (${u.email})` : u.name}</option>
                  ))}
                </select>
                {!candidatesLoading && availableUsers.length === 0 && !candidatesError && (
                  <p className="mt-1 text-xs text-gray-400">没有可添加的用户</p>
                )}
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">角色</label>
                <select
                  value={newMember.role}
                  onChange={(e) => setNewMember({ ...newMember, role: e.target.value })}
                  className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
                >
                  {roleOptions.map((role) => (
                    <option key={role} value={role}>{roleConfig[role].label}</option>
                  ))}
                </select>
              </div>
              <div className="flex justify-end gap-3 pt-2">
                {addError && (
                  <p role="alert" className="text-sm text-red-600 self-center mr-auto">{addError}</p>
                )}
                <button type="button" onClick={() => setShowAddModal(false)} className="px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 rounded-lg transition-colors">
                  取消
                </button>
                <button type="submit" className="px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 transition-colors">
                  添加
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
