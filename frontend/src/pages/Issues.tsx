import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { AlertCircle, Bot, Bug, CheckCircle2, CircleDot, Clock3, Flame, Plus, X, type LucideIcon } from 'lucide-react';
import { issuesApi, projectsApi } from '../api/client';

type Project = { id: string; name: string; key?: string };

type Issue = {
  id: string;
  project_id: string | null;
  issue_key: string;
  issue_type: string;
  summary: string;
  description?: string;
  status: string;
  priority: string;
  severity: string | null;
  labels?: string;
  ai_triage?: string;
};

const mockProjects: Project[] = [{ id: 'demo-project', name: 'RDTools 平台', key: 'RDT' }];

const mockIssues: Issue[] = [
  {
    id: 'issue-1',
    project_id: 'demo-project',
    issue_key: 'RDT-1',
    issue_type: 'bug',
    summary: '发布说明生成后未自动保存',
    description: 'AI 草稿生成成功，但刷新页面后内容丢失。',
    status: 'triaged',
    priority: 'high',
    severity: 'major',
    labels: 'release,ai',
    ai_triage: '',
  },
  {
    id: 'issue-2',
    project_id: 'demo-project',
    issue_key: 'RDT-2',
    issue_type: 'story',
    summary: '作为项目经理，我希望按流程阶段查看需求交付状态',
    description: '需要把需求、Issue 和流程阶段打通。',
    status: 'in_progress',
    priority: 'medium',
    severity: null,
    labels: 'workflow',
    ai_triage: '',
  },
];

type TypeMeta = { label: string; className: string };
const typeMeta: Record<string, TypeMeta> = {
  epic: { label: 'Epic', className: 'bg-purple-100 text-purple-700' },
  story: { label: 'Story', className: 'bg-blue-100 text-blue-700' },
  task: { label: 'Task', className: 'bg-slate-100 text-slate-700' },
  bug: { label: 'Bug', className: 'bg-red-100 text-red-700' },
  incident: { label: 'Incident', className: 'bg-orange-100 text-orange-700' },
  improvement: { label: 'Improvement', className: 'bg-green-100 text-green-700' },
};

type StatusMeta = { label: string; icon: LucideIcon; className: string };
const statusMeta: Record<string, StatusMeta> = {
  open: { label: '待处理', icon: CircleDot, className: 'border-t-slate-400' },
  triaged: { label: '已分诊', icon: AlertCircle, className: 'border-t-amber-500' },
  in_progress: { label: '处理中', icon: Clock3, className: 'border-t-blue-500' },
  in_review: { label: '评审中', icon: CheckCircle2, className: 'border-t-indigo-500' },
  resolved: { label: '已解决', icon: CheckCircle2, className: 'border-t-green-500' },
  closed: { label: '已关闭', icon: CheckCircle2, className: 'border-t-gray-400' },
  reopened: { label: '重新打开', icon: AlertCircle, className: 'border-t-red-500' },
};

const priorityMeta: Record<string, TypeMeta> = {
  critical: { label: 'P0', className: 'bg-red-600 text-white' },
  high: { label: 'P1', className: 'bg-red-100 text-red-700' },
  medium: { label: 'P2', className: 'bg-amber-100 text-amber-700' },
  low: { label: 'P3', className: 'bg-green-100 text-green-700' },
};

function typeClass(type: string) { return typeMeta[type]?.className || typeMeta.task.className; }
function typeLabel(type: string) { return typeMeta[type]?.label || type; }
function priorityClass(priority: string) { return priorityMeta[priority]?.className || priorityMeta.medium.className; }
function priorityLabel(priority: string) { return priorityMeta[priority]?.label || priority; }
function statusLabel(status: string) { return statusMeta[status]?.label || status; }

type IssueForm = { issue_type: string; summary: string; description: string; priority: string; severity: string; labels: string };

export default function Issues() {
  const [projects, setProjects] = useState<Project[]>(mockProjects);
  const [selectedProjectId, setSelectedProjectId] = useState<string | null>(mockProjects[0].id);
  const [issues, setIssues] = useState<Issue[]>(mockIssues);
  const [selectedIssueId, setSelectedIssueId] = useState<string | null>(mockIssues[0].id);
  const [showModal, setShowModal] = useState(false);
  const [triaging, setTriaging] = useState(false);
  const [form, setForm] = useState<IssueForm>({
    issue_type: 'bug',
    summary: '',
    description: '',
    priority: 'medium',
    severity: 'minor',
    labels: '',
  });

  useEffect(() => {
    const loadProjects = async () => {
      try {
        const res = await projectsApi.list();
        if (res.data?.length) {
          setProjects(res.data);
          setSelectedProjectId((current) => current || res.data[0].id);
        }
      } catch {
        setProjects(mockProjects);
      }
    };
    loadProjects();
  }, []);

  useEffect(() => {
    if (!selectedProjectId) return;

    const loadIssues = async () => {
      try {
        const res = await issuesApi.list({ project_id: selectedProjectId });
        if (res.data?.length) {
          setIssues(res.data);
          setSelectedIssueId(res.data[0].id);
        } else {
          setIssues([]);
          setSelectedIssueId(null);
        }
      } catch {
        const filtered = mockIssues.filter((issue) => String(issue.project_id) === String(selectedProjectId));
        setIssues(filtered.length ? filtered : mockIssues);
        setSelectedIssueId((filtered[0] || mockIssues[0]).id);
      }
    };
    loadIssues();
  }, [selectedProjectId]);

  const selectedIssue = useMemo(
    () => issues.find((issue) => issue.id === selectedIssueId) || issues[0],
    [issues, selectedIssueId]
  );

  const grouped = useMemo(() => {
    const initial = Object.keys(statusMeta).reduce<Record<string, Issue[]>>((acc, key) => ({ ...acc, [key]: [] }), {});
    issues.forEach((issue) => {
      const key = statusMeta[issue.status] ? issue.status : 'open';
      initial[key].push(issue);
    });
    return initial;
  }, [issues]);

  const { criticalCount, bugCount, unresolvedCount } = useMemo(() => {
    let critical = 0, bug = 0, unresolved = 0;
    for (const issue of issues) {
      if (issue.priority === 'critical' || issue.priority === 'high') critical += 1;
      if (issue.issue_type === 'bug') bug += 1;
      if (issue.status !== 'resolved' && issue.status !== 'closed') unresolved += 1;
    }
    return { criticalCount: critical, bugCount: bug, unresolvedCount: unresolved };
  }, [issues]);

  const handleCreate = async (e: FormEvent) => {
    e.preventDefault();
    const payload = {
      ...form,
      project_id: selectedProjectId,
      severity: form.issue_type === 'bug' || form.issue_type === 'incident' ? form.severity : null,
    };

    try {
      const res = await issuesApi.create(payload);
      setIssues([res.data, ...issues]);
      setSelectedIssueId(res.data.id);
    } catch {
      const created: Issue = {
        ...payload,
        id: `issue-${Date.now()}`,
        issue_key: `RDT-${issues.length + 1}`,
        status: 'open',
        ai_triage: '',
      };
      setIssues([created, ...issues]);
      setSelectedIssueId(created.id);
    }

    setShowModal(false);
    setForm({ issue_type: 'bug', summary: '', description: '', priority: 'medium', severity: 'minor', labels: '' });
  };

  const handleTriage = async () => {
    if (!selectedIssue) return;
    setTriaging(true);
    try {
      const res = await issuesApi.triage(selectedIssue.id, {
        include_fix_plan: true,
        include_test_plan: true,
      });
      const triage = res.data?.triage || '';
      setIssues((current) => current.map((issue) => (
        issue.id === selectedIssue.id
          ? { ...issue, status: 'triaged', ai_triage: triage }
          : issue
      )));
    } catch {
      const triage = `建议先确认影响范围和复现路径。\n\n处理优先级：${priorityLabel(selectedIssue.priority)}\n可能根因：需要结合最近发布、关联需求和测试失败记录排查。\n修复计划：明确负责人，补充回归用例，完成代码评审后进入验证。\n测试计划：覆盖复现步骤、边界输入和相关发布项。`;
      setIssues((current) => current.map((issue) => (
        issue.id === selectedIssue.id
          ? { ...issue, status: 'triaged', ai_triage: triage }
          : issue
      )));
    } finally {
      setTriaging(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-gray-800">Issue 管理</h1>
          <p className="text-sm text-gray-500 mt-1">统一跟踪缺陷、任务、用户故事和事故，并用 AI 辅助分诊</p>
        </div>
        <div className="flex items-center gap-3">
          <select
            value={selectedProjectId || ''}
            onChange={(e) => setSelectedProjectId(e.target.value)}
            className="px-3 py-2 border border-gray-300 rounded-lg bg-white text-sm outline-none focus:ring-2 focus:ring-indigo-500"
          >
            {projects.map((project) => (
              <option key={project.id} value={project.id}>{project.name}</option>
            ))}
          </select>
          <button
            onClick={() => setShowModal(true)}
            className="flex items-center gap-2 bg-indigo-600 text-white px-4 py-2.5 rounded-lg hover:bg-indigo-700 transition-colors text-sm font-medium"
          >
            <Plus className="w-4 h-4" />
            新建 Issue
          </button>
        </div>
      </div>

      <IssueStats bugCount={bugCount} criticalCount={criticalCount} unresolvedCount={unresolvedCount} />

      <div className="grid grid-cols-[1fr_360px] gap-6">
        <IssueBoard grouped={grouped} selectedIssueId={selectedIssue?.id} onSelect={setSelectedIssueId} />

        {selectedIssue ? (
          <IssueDetail issue={selectedIssue} triaging={triaging} onTriage={handleTriage} />
        ) : (
          <div className="p-8 text-center text-sm text-gray-500">选择一个 Issue 查看详情</div>
        )}
      </div>

      {showModal && (
        <CreateIssueModal form={form} setForm={setForm} onClose={() => setShowModal(false)} onSubmit={handleCreate} />
      )}
    </div>
  );
}

function IssueStats({ bugCount, criticalCount, unresolvedCount }: { bugCount: number; criticalCount: number; unresolvedCount: number }) {
  return (
    <div className="grid grid-cols-3 gap-4">
      <div className="bg-white rounded-lg border border-gray-100 p-4 shadow-sm">
        <div className="flex items-center gap-2 text-sm text-gray-500"><Bug className="w-4 h-4 text-red-500" />缺陷数</div>
        <div className="mt-3 text-2xl font-bold text-gray-800">{bugCount}</div>
      </div>
      <div className="bg-white rounded-lg border border-gray-100 p-4 shadow-sm">
        <div className="flex items-center gap-2 text-sm text-gray-500"><Flame className="w-4 h-4 text-orange-500" />高优先级</div>
        <div className="mt-3 text-2xl font-bold text-gray-800">{criticalCount}</div>
      </div>
      <div className="bg-white rounded-lg border border-gray-100 p-4 shadow-sm">
        <div className="flex items-center gap-2 text-sm text-gray-500"><Clock3 className="w-4 h-4 text-blue-500" />未关闭</div>
        <div className="mt-3 text-2xl font-bold text-gray-800">{unresolvedCount}</div>
      </div>
    </div>
  );
}

function IssueBoard({ grouped, selectedIssueId, onSelect }: {
  grouped: Record<string, Issue[]>;
  selectedIssueId: string | undefined;
  onSelect: (id: string) => void;
}) {
  return (
    <div className="grid grid-cols-4 gap-4">
      {Object.entries(statusMeta).slice(0, 4).map(([status, meta]) => {
        const Icon = meta.icon;
        const items = grouped[status] || [];
        return (
          <div key={status} className={`bg-gray-50 rounded-lg border-t-4 ${meta.className} p-3`}>
            <div className="flex items-center justify-between mb-3">
              <div className="flex items-center gap-2 text-sm font-semibold text-gray-700">
                <Icon className="w-4 h-4" />
                {meta.label}
              </div>
              <span className="text-xs bg-white text-gray-400 px-2 py-0.5 rounded-full">{items.length}</span>
            </div>
            <div className="space-y-2 min-h-[320px]">
              {items.map((issue) => (
                <IssueCard
                  key={issue.id}
                  issue={issue}
                  isActive={selectedIssueId === issue.id}
                  onSelect={() => onSelect(issue.id)}
                />
              ))}
            </div>
          </div>
        );
      })}
    </div>
  );
}

function IssueCard({ issue, isActive, onSelect }: { issue: Issue; isActive: boolean; onSelect: () => void }) {
  return (
    <button
      onClick={onSelect}
      className={`w-full text-left bg-white rounded-lg border p-3 shadow-sm hover:shadow-md transition-all ${
        isActive ? 'border-indigo-300 ring-2 ring-indigo-100' : 'border-gray-100'
      }`}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-medium text-gray-500">{issue.issue_key}</span>
        <span className={`text-xs px-1.5 py-0.5 rounded ${priorityClass(issue.priority)}`}>
          {priorityLabel(issue.priority)}
        </span>
      </div>
      <p className="mt-2 text-sm font-medium text-gray-800 line-clamp-2">{issue.summary}</p>
      <div className="mt-3 flex items-center justify-between gap-2">
        <span className={`text-xs px-1.5 py-0.5 rounded ${typeClass(issue.issue_type)}`}>
          {typeLabel(issue.issue_type)}
        </span>
        <span className="text-xs text-gray-400 truncate">{issue.labels || '无标签'}</span>
      </div>
    </button>
  );
}

function IssueDetail({ issue, triaging, onTriage }: { issue: Issue; triaging: boolean; onTriage: () => void }) {
  return (
    <div className="bg-white rounded-lg border border-gray-100 shadow-sm">
      <div className="p-4 border-b border-gray-100">
        <div className="flex items-center justify-between gap-3">
          <span className="text-sm font-semibold text-indigo-600">{issue.issue_key}</span>
          <span className={`text-xs px-2 py-0.5 rounded ${typeClass(issue.issue_type)}`}>
            {typeLabel(issue.issue_type)}
          </span>
        </div>
        <h2 className="mt-3 font-semibold text-gray-800">{issue.summary}</h2>
        <p className="mt-2 text-sm text-gray-500">{issue.description || '暂无描述'}</p>
      </div>
      <div className="p-4 space-y-4">
        <div className="grid grid-cols-2 gap-3 text-sm">
          <div className="rounded-lg bg-gray-50 p-3">
            <div className="text-gray-400">状态</div>
            <div className="mt-1 font-medium text-gray-700">{statusLabel(issue.status)}</div>
          </div>
          <div className="rounded-lg bg-gray-50 p-3">
            <div className="text-gray-400">优先级</div>
            <div className="mt-1 font-medium text-gray-700">{priorityLabel(issue.priority)}</div>
          </div>
        </div>
        <button
          onClick={onTriage}
          disabled={triaging}
          className="w-full flex items-center justify-center gap-2 px-3 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 disabled:opacity-60"
        >
          <Bot className="w-4 h-4" />
          {triaging ? '分诊中...' : 'AI 分诊'}
        </button>
        <div className="rounded-lg border border-gray-100 bg-gray-50 p-3">
          <div className="flex items-center gap-2 text-sm font-medium text-gray-700">
            <Bot className="w-4 h-4 text-indigo-500" />
            分诊建议
          </div>
          <pre className="mt-3 whitespace-pre-wrap text-sm text-gray-600 leading-6">{issue.ai_triage || '尚未生成 AI 分诊建议'}</pre>
        </div>
      </div>
    </div>
  );
}

function CreateIssueModal({ form, setForm, onClose, onSubmit }: {
  form: IssueForm;
  setForm: React.Dispatch<React.SetStateAction<IssueForm>>;
  onClose: () => void;
  onSubmit: (e: FormEvent) => void;
}) {
  return (
    <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
      <div className="bg-white rounded-lg shadow-xl w-full max-w-xl mx-4 p-6">
        <div className="flex items-center justify-between mb-5">
          <h3 className="text-lg font-semibold text-gray-800">新建 Issue</h3>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600"><X className="w-5 h-5" /></button>
        </div>
        <form onSubmit={onSubmit} className="space-y-4">
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">摘要</label>
            <input value={form.summary} onChange={(e) => setForm({ ...form, summary: e.target.value })} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm" required />
          </div>
          <div className="grid grid-cols-3 gap-4">
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">类型</label>
              <select value={form.issue_type} onChange={(e) => setForm({ ...form, issue_type: e.target.value })} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm bg-white">
                {Object.entries(typeMeta).map(([value, meta]) => <option key={value} value={value}>{meta.label}</option>)}
              </select>
            </div>
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">优先级</label>
              <select value={form.priority} onChange={(e) => setForm({ ...form, priority: e.target.value })} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm bg-white">
                {Object.entries(priorityMeta).map(([value, meta]) => <option key={value} value={value}>{meta.label}</option>)}
              </select>
            </div>
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">严重级别</label>
              <select value={form.severity} onChange={(e) => setForm({ ...form, severity: e.target.value })} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm bg-white">
                <option value="blocker">Blocker</option>
                <option value="major">Major</option>
                <option value="minor">Minor</option>
                <option value="trivial">Trivial</option>
              </select>
            </div>
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">描述</label>
            <textarea value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} rows={4} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm resize-none" />
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">标签</label>
            <input value={form.labels} onChange={(e) => setForm({ ...form, labels: e.target.value })} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm" placeholder="release,ai,workflow" />
          </div>
          <div className="flex justify-end gap-3 pt-2">
            <button type="button" onClick={onClose} className="px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 rounded-lg">取消</button>
            <button type="submit" className="px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700">创建</button>
          </div>
        </form>
      </div>
    </div>
  );
}
