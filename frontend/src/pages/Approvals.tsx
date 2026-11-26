import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { Bot, CheckCircle2, Clock3, FileCheck2, Plus, ShieldCheck, X, XCircle, type LucideIcon } from 'lucide-react';
import { approvalsApi, projectsApi } from '../api/client';
import { useSearchParams } from 'react-router-dom';

type Finding = { severity?: string; action?: string; file?: string; line?: number; description?: string };

type ApprovalPayload = {
  changed_files?: string[];
  diff?: string;
  thought?: string;
  tool?: string;
  findings?: Finding[];
  auto_approvable?: boolean;
  review_status?: string;
  coverage_status?: string;
  snapshot_id?: string | null;
  covered_files?: string[];
  omitted_files?: Array<{ path: string; reason: string }>;
  blocking?: boolean;
};

type ApprovalManifest = {
  policy_version?: string;
  input_version?: string | null;
  target?: {
    project_id?: string | null;
    repository_id?: string | null;
    branch?: string | null;
    remote_publish?: boolean;
  };
  artifact?: { id?: string; sha256?: string; target_tree?: string } | null;
  tree_digest?: string | null;
  review_id?: string | null;
  review_snapshot_id?: string | null;
  approved_by?: string | null;
  approved_at?: string | null;
};

type Approval = {
  id: string;
  project_id: string | null;
  entity_type: string;
  title: string;
  description?: string;
  status: string;
  decision_notes?: string;
  ai_review?: string;
  payload?: ApprovalPayload;
  approval_manifest?: ApprovalManifest | null;
  approval_manifest_hash?: string | null;
};

type Project = { id: string; name: string; key?: string };

// Render a unified diff with light per-line coloring.
function DiffBlock({ diff }: { diff?: string }) {
  if (!diff) return null;
  const lines = diff.split('\n');
  return (
    <pre className="mt-3 overflow-x-auto rounded-md bg-gray-900 text-xs leading-5 p-3 text-gray-100 font-mono">
      {lines.map((line, i) => {
        let cls = 'text-gray-300';
        if (line.startsWith('+++') || line.startsWith('---')) cls = 'text-yellow-300 font-semibold';
        else if (line.startsWith('@@')) cls = 'text-blue-300';
        else if (line.startsWith('+')) cls = 'text-green-300';
        else if (line.startsWith('-')) cls = 'text-red-300';
        return <div key={i} className={cls}>{line || ' '}</div>;
      })}
    </pre>
  );
}

// Structured rendering for agent-originated approvals: shows the changed
// files, the full diff, and the agent's reasoning so the reviewer is not
// approving blind. Falls back silently when payload is absent (non-agent
// approvals keep using the plain description path above).
const FINDING_META: Record<string, { label: string; cls: string }> = {
  error:   { label: '错误',   cls: 'text-red-700 bg-red-50 border-red-200' },
  warning: { label: '警告',   cls: 'text-amber-700 bg-amber-50 border-amber-200' },
  info:    { label: '提示',   cls: 'text-gray-600 bg-gray-50 border-gray-200' },
};
const ACTION_LABEL: Record<string, string> = { 'no-op': '无需动作', 'auto-fix': '可自动修复', 'ask-user': '需人工判断' };

function FindingsPanel({ findings, autoApprovable }: { findings: Finding[]; autoApprovable: boolean }) {
  if (!Array.isArray(findings) || !findings.length) return null;
  const blocking = findings.filter((f) => f.action !== 'no-op').length;
  return (
    <div className="rounded-md bg-white/70 p-3 border border-indigo-100 space-y-2">
      <div className="flex items-center justify-between">
        <div className="text-xs text-indigo-400">审查发现 ({findings.length})</div>
        {autoApprovable
          ? <span className="text-[10px] px-2 py-0.5 rounded-full bg-green-50 text-green-700 border border-green-200">审查建议通过，仍需人工审批</span>
          : blocking > 0
            ? <span className="text-[10px] px-2 py-0.5 rounded-full bg-amber-50 text-amber-700 border border-amber-200">{blocking} 项需人工判断</span>
            : null}
      </div>
      <ul className="space-y-1.5">
        {findings.map((f, i) => {
          const meta = FINDING_META[f.severity || 'info'] || FINDING_META.info;
          return (
            <li key={i} className={`text-xs rounded-md border px-2 py-1.5 ${meta.cls}`}>
              <div className="flex items-center gap-2 flex-wrap">
                <span className="font-semibold">{meta.label}</span>
                {f.file && <span className="font-mono opacity-80">{f.file}{f.line && f.line > 0 ? `:${f.line}` : ''}</span>}
                <span className="opacity-60">{ACTION_LABEL[f.action || ''] || f.action}</span>
              </div>
              {f.description && <p className="mt-0.5 whitespace-pre-wrap">{f.description}</p>}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

type NormalizedPayload = {
  changed: string[];
  diff: string | null;
  thought: string | null;
  tool: string | null;
  findings: Finding[];
  autoApprovable: boolean;
  reviewStatus: string | null;
  coverageStatus: string | null;
  snapshotId: string | null;
  coveredFiles: string[];
  omittedFiles: Array<{ path: string; reason: string }>;
  blocking: boolean;
};

function normalizePayload(payload: unknown): NormalizedPayload | null {
  if (!payload || typeof payload !== 'object') return null;
  const p = payload as Record<string, unknown>;
  const changed = Array.isArray(p.changed_files) ? p.changed_files as string[] : [];
  const diff = typeof p.diff === 'string' ? p.diff : null;
  const thought = typeof p.thought === 'string' && p.thought ? p.thought : null;
  const tool = typeof p.tool === 'string' ? p.tool : null;
  const findings = Array.isArray(p.findings) ? p.findings as Finding[] : [];
  const autoApprovable = p.auto_approvable === true;
  const reviewStatus = typeof p.review_status === 'string' ? p.review_status : null;
  const coverageStatus = typeof p.coverage_status === 'string' ? p.coverage_status : null;
  const snapshotId = typeof p.snapshot_id === 'string' ? p.snapshot_id : null;
  const coveredFiles = Array.isArray(p.covered_files) ? p.covered_files as string[] : [];
  const omittedFiles = Array.isArray(p.omitted_files)
    ? p.omitted_files as Array<{ path: string; reason: string }> : [];
  const blocking = p.blocking === true;
  return {
    changed, diff, thought, tool, findings, autoApprovable,
    reviewStatus, coverageStatus, snapshotId, coveredFiles, omittedFiles, blocking,
  };
}

function AgentThought({ thought }: { thought: string | null }) {
  if (!thought) return null;
  return (
    <div className="rounded-md bg-white/70 p-3 border border-indigo-100">
      <div className="text-xs text-indigo-400 mb-1">Agent 推理</div>
      <p className="text-sm text-gray-700 whitespace-pre-wrap">{thought}</p>
    </div>
  );
}

function ChangedFiles({ changed }: { changed: string[] }) {
  if (!changed.length) return null;
  return (
    <div>
      <div className="text-xs text-indigo-400 mb-1">变更文件 ({changed.length})</div>
      <ul className="text-xs text-gray-600 font-mono space-y-0.5">
        {changed.map((f, i) => <li key={i}>{f}</li>)}
      </ul>
    </div>
  );
}

function AgentDiff({ diff }: { diff: string | null }) {
  if (!diff) return null;
  return (
    <div>
      <div className="text-xs text-indigo-400 mb-1">Diff</div>
      <DiffBlock diff={diff} />
    </div>
  );
}

function AgentPayloadPanel({ payload }: { payload: unknown }) {
  const p = normalizePayload(payload);
  if (!p) return null;
  const {
    changed, diff, thought, tool, findings, autoApprovable,
    reviewStatus, coverageStatus, snapshotId, coveredFiles, omittedFiles, blocking,
  } = p;
  const empty = !changed.length && !diff && !thought && !tool && !findings.length && !reviewStatus;
  if (empty) return null;
  return (
    <div className="rounded-lg border border-indigo-100 bg-indigo-50/40 p-4 space-y-3">
      <div className="flex items-center gap-2 text-sm font-medium text-indigo-700">
        <ShieldCheck className="w-4 h-4" />
        Agent 变更预览
        {tool && <span className="ml-1 text-xs text-indigo-400">({tool})</span>}
      </div>
      <AgentThought thought={thought} />
      {reviewStatus && (
        <div className={`rounded-md border p-3 text-xs ${
          reviewStatus === 'completed' && coverageStatus === 'complete' && !blocking
            ? 'border-green-200 bg-green-50 text-green-800'
            : 'border-amber-200 bg-amber-50 text-amber-800'
        }`}>
          <div className="font-semibold">审查状态：{reviewStatus}；覆盖：{coverageStatus || '未知'}</div>
          <div className="mt-1">已覆盖 {coveredFiles.length} 个文件；未覆盖 {omittedFiles.length} 项。{blocking ? '发现阻塞风险。' : ''}</div>
          {omittedFiles.length > 0 && (
            <ul className="mt-1 list-disc pl-5">
              {omittedFiles.map((item, index) => <li key={`${item.path}-${index}`}>{item.path}：{item.reason}</li>)}
            </ul>
          )}
          {snapshotId && <div className="mt-1 break-all font-mono">快照 {snapshotId}</div>}
          {autoApprovable && <div className="mt-1">审查未发现需处理项，但仍需要人工审批。</div>}
        </div>
      )}
      <FindingsPanel findings={findings} autoApprovable={autoApprovable} />
      <ChangedFiles changed={changed} />
      <AgentDiff diff={diff} />
    </div>
  );
}

function ApprovalManifestPanel({ manifest, digest }: {
  manifest?: ApprovalManifest | null;
  digest?: string | null;
}) {
  if (!manifest) return null;
  return (
    <section aria-label="批准绑定" className="rounded-lg border border-blue-100 bg-blue-50/50 p-4 space-y-2 text-xs text-gray-700">
      <div className="font-semibold text-blue-800">本次批准绑定的执行范围</div>
      <div>目标项目：{manifest.target?.project_id || '未指定'}</div>
      {manifest.target?.repository_id && <div>目标仓库：{manifest.target.repository_id}</div>}
      <div>目标分支：{manifest.target?.branch || '由本地沙箱动作生成'}</div>
      <div>输入版本：<code className="break-all">{manifest.input_version || '未记录'}</code></div>
      <div>文件树摘要：<code className="break-all">{manifest.tree_digest || '无工作区文件树'}</code></div>
      {manifest.artifact?.sha256 && (
        <div>交付产物摘要：<code className="break-all">{manifest.artifact.sha256}</code></div>
      )}
      {(manifest.review_id || manifest.review_snapshot_id) && (
        <div>审查记录：<code className="break-all">{manifest.review_id || manifest.review_snapshot_id}</code></div>
      )}
      <div>远端发布权限：{manifest.target?.remote_publish ? '已包含' : '未授权'}</div>
      {manifest.approved_by && <div>批准者：{manifest.approved_by}</div>}
      {digest && <div>清单摘要：<code className="break-all">{digest}</code></div>}
    </section>
  );
}

type StatusMeta = { label: string; icon: LucideIcon; className: string };
const statusMeta: Record<string, StatusMeta> = {
  pending: { label: '待审批', icon: Clock3, className: 'bg-amber-100 text-amber-700 border-amber-200' },
  approved: { label: '已通过', icon: CheckCircle2, className: 'bg-green-100 text-green-700 border-green-200' },
  rejected: { label: '已拒绝', icon: XCircle, className: 'bg-red-100 text-red-700 border-red-200' },
  cancelled: { label: '已取消', icon: XCircle, className: 'bg-gray-100 text-gray-500 border-gray-200' },
};

const entityLabels: Record<string, string> = {
  requirement: '需求',
  process: '流程',
  issue: 'Issue',
  test_run: '测试运行',
  release: '发布',
  custom: '自定义',
};

type ApprovalForm = { entity_type: string; title: string; description: string };

function failureMessage(error: unknown, fallback: string): string {
  const detail = (error as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
  return typeof detail === 'string' ? `${fallback}：${detail}` : fallback;
}

/** 按项目展示审批，并根据当前审批状态提交决定。 */
export default function Approvals() {
  const [searchParams, setSearchParams] = useSearchParams();
  const linkedId = searchParams.get('approval_id');
  const [linkedApproval, setLinkedApproval] = useState<Approval | null>(null);
  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState<string | null>(null);
  const [approvals, setApprovals] = useState<Approval[]>([]);
  const [selectedApprovalId, setSelectedApprovalId] = useState<string | null>(null);
  const [showModal, setShowModal] = useState(false);
  const [reviewing, setReviewing] = useState(false);
  const [actionError, setActionError] = useState('');
  const [creating, setCreating] = useState(false);
  const [deciding, setDeciding] = useState(false);
  const [projectLoading, setProjectLoading] = useState(true);
  const [listLoading, setListLoading] = useState(false);
  const [loadedProjectId, setLoadedProjectId] = useState<string | null>(null);
  const listPending = !!selectedProjectId && (listLoading || loadedProjectId !== selectedProjectId);
  const [projectError, setProjectError] = useState('');
  const [listError, setListError] = useState('');
  const [projectReload, setProjectReload] = useState(0);
  const [listReload, setListReload] = useState(0);
  const busy = creating || deciding || reviewing;

  const [form, setForm] = useState<ApprovalForm>({
    entity_type: 'release',
    title: '',
    description: '',
  });

  useEffect(() => {
    let active = true;
    setProjectLoading(true);
    setProjectError('');
    setLinkedApproval(null);
    if (linkedId) {
      setLoadedProjectId(null);
      setApprovals([]);
      setSelectedApprovalId(null);
      setSelectedProjectId(null);
    }
    const load = async () => {
      try {
        const res = await projectsApi.list();
        const linked = linkedId ? (await approvalsApi.get(linkedId)).data as Approval : null;
        if (!active) return;
        setProjects(res.data || []);
        if (linked) {
          setLinkedApproval(linked);
          setSelectedProjectId(linked.project_id);
          setApprovals([linked]);
          setSelectedApprovalId(linked.id);
        } else {
          setSelectedProjectId((current) => res.data?.some((p: Project) => p.id === current)
            ? current : res.data?.[0]?.id ?? null);
        }
      } catch (error) {
        if (active) setProjectError(failureMessage(error, linkedId ? '关联审批加载失败，请重试' : '项目加载失败，请重试'));
      } finally {
        if (active) setProjectLoading(false);
      }
    };
    void load();
    return () => { active = false; };
  }, [projectReload, linkedId]);

  useEffect(() => {
    if (!selectedProjectId) return;
    let active = true;
    setListLoading(true);
    setListError('');
    const load = async () => {
      try {
        const res = await approvalsApi.list({ project_id: selectedProjectId });
        const linked = linkedApproval ? (await approvalsApi.get(linkedApproval.id)).data as Approval : null;
        if (!active) return;
        const rows: Approval[] = res.data || [];
        const items = linked && linked.project_id === selectedProjectId
          ? [linked, ...rows.filter((a) => a.id !== linked.id)] : rows;
        setApprovals(items);
        setSelectedApprovalId((current) => items.some((a) => a.id === current)
          ? current : items[0]?.id ?? null);
      } catch (error) {
        if (active) setListError(failureMessage(error, '审批加载失败，请刷新重试'));
      } finally {
        if (active) {
          setLoadedProjectId(selectedProjectId);
          setListLoading(false);
        }
      }
    };
    void load();
    return () => { active = false; };
  }, [selectedProjectId, listReload, linkedApproval]);

  const changeProject = (id: string) => {
    setLoadedProjectId(null);
    if (linkedId) {
      const next = new URLSearchParams(searchParams);
      next.delete('approval_id');
      setSearchParams(next, { replace: true });
    }
    setLinkedApproval(null);
    setApprovals([]);
    setSelectedApprovalId(null);
    setActionError('');
    setListError('');
    setSelectedProjectId(id);
  };

  const selectedApproval = useMemo(
    () => approvals.find((approval) => approval.id === selectedApprovalId) || approvals[0],
    [approvals, selectedApprovalId]
  );

  const counts = useMemo(() => {
    const initial = Object.keys(statusMeta).reduce<Record<string, number>>((acc, key) => ({ ...acc, [key]: 0 }), {});
    approvals.forEach((approval) => {
      initial[approval.status] = (initial[approval.status] || 0) + 1;
    });
    return initial;
  }, [approvals]);

  const handleCreate = async (e: FormEvent) => {
    e.preventDefault();
    if (busy || projectLoading || listPending || projectError || !selectedProjectId) return;
    setCreating(true);
    setActionError('');
    const payload = { ...form, project_id: selectedProjectId };
    try {
      const res = await approvalsApi.create(payload);
      setApprovals((current) => [res.data, ...current]);
      setSelectedApprovalId(res.data.id);
      setShowModal(false);
      setForm({ entity_type: 'release', title: '', description: '' });
    } catch (error) {
      setActionError(failureMessage(error, '创建审批未确认，请保留内容并刷新核对后重试'));
    } finally {
      setCreating(false);
    }
  };

  const decideLocal = async (status: string, riskOverrideReason?: string) => {
    if (!selectedApproval || busy || listPending || listError) return;
    setDeciding(true);
    setActionError('');
    const decision_notes = status === 'approved' ? '审批通过。' : '审批拒绝，需要补充材料。';
    try {
      const res = await approvalsApi.decide(selectedApproval.id, {
        status,
        decision_notes,
        ...(riskOverrideReason?.trim() ? { risk_override_reason: riskOverrideReason.trim() } : {}),
      });
      setApprovals((current) => current.map((approval) => (
        approval.id === selectedApproval.id ? res.data : approval
      )));
    } catch (error) {
      setActionError(failureMessage(error, '审批决定未确认，请刷新后重试'));
    } finally {
      setDeciding(false);
    }
  };

  const handleAIReview = async () => {
    if (!selectedApproval || busy || listPending || listError) return;
    setReviewing(true);
    setActionError('');
    try {
      const res = await approvalsApi.aiReview(selectedApproval.id, {
        include_risks: true,
        include_checklist: true,
      });
      const ai_review = res.data?.review || '';
      setApprovals((current) => current.map((approval) => (
        approval.id === selectedApproval.id ? { ...approval, ai_review } : approval
      )));
    } catch (error) {
      setActionError(failureMessage(error, 'AI 审查失败，请重试'));
    } finally {
      setReviewing(false);
    }
  };

  const renderApprovalHeader = () => (
    <div className="flex items-center justify-between">
      <div>
        <h1 className="text-xl font-bold text-gray-800">审批中心</h1>
        <p className="text-sm text-gray-500 mt-1">管理需求基线、测试门禁、发布上线等研发审批，并用 AI 辅助审查</p>
      </div>
      <div className="flex items-center gap-3">
        <select
          value={selectedProjectId || ''}
          aria-label="项目"
          disabled={busy || projectLoading}
          onChange={(e) => changeProject(e.target.value)}
          className="px-3 py-2 border border-gray-300 rounded-lg bg-white text-sm outline-none focus:ring-2 focus:ring-indigo-500"
        >
          {projects.map((project) => (
            <option key={project.id} value={project.id}>{project.name}</option>
          ))}
        </select>
        <button type="button" disabled={busy || projectLoading || listPending} onClick={() => {
          setActionError('');
          if (projectError || (linkedApproval && !selectedProjectId)) setProjectReload((v) => v + 1);
          else {
            setListLoading(true);
            setListReload((v) => v + 1);
          }
        }} className="rounded-lg border px-3 py-2 text-sm">刷新</button>
        <button
          disabled={!selectedProjectId || busy || projectLoading || listPending || !!projectError}
          onClick={() => { setActionError(''); setShowModal(true); }}
          className="flex items-center gap-2 bg-indigo-600 text-white px-4 py-2.5 rounded-lg hover:bg-indigo-700 transition-colors text-sm font-medium"
        >
          <Plus className="w-4 h-4" />
          发起审批
        </button>
      </div>
    </div>
  );

  const renderApprovalListStatus = () => (
    <>
      {(projectLoading || listPending) && <p role="status">加载中…</p>}
      {projectError && <p role="alert">{projectError}</p>}
      {listError && <p role="alert">{approvals.length > 0 ? '数据已过期，' : ''}{listError}</p>}
      {!projectLoading && !projectError && projects.length === 0 && <p>暂无可用项目</p>}
      {!projectLoading && !listPending && !listError && selectedProjectId && approvals.length === 0 && <p>暂无审批</p>}
    </>
  );

  return (
    <div className="space-y-6">
      {actionError && !showModal && <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{actionError}</p>}
      {renderApprovalHeader()}

      {renderApprovalListStatus()}

      <div className="grid grid-cols-4 gap-4">
        {Object.entries(statusMeta).map(([status, meta]) => {
          const Icon = meta.icon;
          return (
            <div key={status} className="bg-white rounded-lg border border-gray-100 p-4 shadow-sm">
              <div className="flex items-center gap-2 text-sm text-gray-500">
                <Icon className="w-4 h-4" />
                {meta.label}
              </div>
              <div className="mt-3 text-2xl font-bold text-gray-800">{listPending || (listError && !approvals.length) || !selectedProjectId ? '—' : counts[status] || 0}</div>
            </div>
          );
        })}
      </div>

      <div className="grid grid-cols-[360px_1fr] gap-6">
        <div className="space-y-3">
          {approvals.map((approval) => {
            const meta = statusMeta[approval.status] || statusMeta.pending;
            const isActive = selectedApproval?.id === approval.id;
            return (
              <button
                key={approval.id}
                disabled={busy}
                onClick={() => { setActionError(''); setSelectedApprovalId(approval.id); }}
                className={`w-full text-left bg-white rounded-lg border p-4 shadow-sm hover:shadow-md transition-all ${
                  isActive ? 'border-indigo-300 ring-2 ring-indigo-100' : 'border-gray-100'
                }`}
              >
                <div className="flex items-center justify-between gap-3">
                  <div className="flex items-center gap-2 min-w-0">
                    <ShieldCheck className="w-4 h-4 text-indigo-500 shrink-0" />
                    <span className="font-semibold text-gray-800 truncate">{approval.title}</span>
                  </div>
                  <span className={`text-xs px-2 py-0.5 rounded-full border ${meta.className}`}>{meta.label}</span>
                </div>
                <div className="mt-3 text-xs text-gray-400">{entityLabels[approval.entity_type] || approval.entity_type}</div>
                <p className="mt-2 text-sm text-gray-500 line-clamp-2">{approval.description || '暂无说明'}</p>
              </button>
            );
          })}
        </div>

        <ApprovalDetail selectedApproval={selectedApproval} onDecide={decideLocal} onAIReview={handleAIReview} reviewing={reviewing} disabled={busy || projectLoading || listPending || Boolean(projectError || listError)} />
      </div>

      {showModal && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
          <div className="bg-white rounded-lg shadow-xl w-full max-w-lg mx-4 p-6">
            <div className="flex items-center justify-between mb-5">
              <h3 className="text-lg font-semibold text-gray-800">发起审批</h3>
              <button disabled={creating} aria-label="关闭审批表单" onClick={() => setShowModal(false)} className="text-gray-400 hover:text-gray-600"><X className="w-5 h-5" /></button>
            </div>
            {actionError && <p role="alert" className="mb-3 text-sm text-red-700">{actionError}</p>}
            <form onSubmit={handleCreate} className="space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">审批类型</label>
                <select value={form.entity_type} onChange={(e) => setForm({ ...form, entity_type: e.target.value })} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm bg-white">
                  {Object.entries(entityLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                </select>
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">标题</label>
                <input value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm" required />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">说明</label>
                <textarea value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} rows={4} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm resize-none" />
              </div>
              <div className="flex justify-end gap-3 pt-2">
                <button type="button" disabled={creating} onClick={() => setShowModal(false)} className="px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 rounded-lg">取消</button>
                <button type="submit" disabled={creating} className="px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700">{creating ? '提交中…' : '提交'}</button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}

function ApprovalStatusBadge({ status }: { status: string }) {
  const meta = statusMeta[status] || statusMeta.pending;
  const label = statusMeta[status]?.label || status;
  return (
    <span className={`text-xs px-2 py-1 rounded-full border ${meta.className}`}>{label}</span>
  );
}

/** Require an explicit reason when a pending PR approval has incomplete or blocking review. */
function needsRiskOverride({ status, payload }: Approval) {
  const hasBlockingFinding = payload?.blocking === true
    || payload?.findings?.some((finding) => finding.severity === 'error') === true;
  return status === 'pending'
    && payload?.tool === 'open_pr'
    && (
      hasBlockingFinding
      || payload.review_status !== 'completed'
      || payload.coverage_status !== 'complete'
    );
}

function ApprovalDetail({ selectedApproval, onDecide, onAIReview, reviewing, disabled }: {
  selectedApproval: Approval | undefined;
  onDecide: (status: string, riskOverrideReason?: string) => void;
  onAIReview: () => void;
  reviewing: boolean;
  disabled: boolean;
}) {
  const [riskOverrideReason, setRiskOverrideReason] = useState('');
  useEffect(() => setRiskOverrideReason(''), [selectedApproval?.id]);
  if (!selectedApproval) {
    return (
      <div className="bg-white rounded-lg border border-gray-100 shadow-sm">
        <div className="p-10 text-center text-sm text-gray-500">选择或发起一个审批后查看详情</div>
      </div>
    );
  }
  const requiresRiskOverride = needsRiskOverride(selectedApproval);
  return (
    <div className="bg-white rounded-lg border border-gray-100 shadow-sm">
      <div className="p-5 border-b border-gray-100">
        <div className="flex items-center justify-between gap-4">
          <div>
            <div className="flex items-center gap-2">
              <FileCheck2 className="w-5 h-5 text-indigo-500" />
              <h2 className="text-lg font-semibold text-gray-800">{selectedApproval.title}</h2>
            </div>
            <p className="mt-2 text-sm text-gray-500">{selectedApproval.description || '暂无说明'}</p>
          </div>
          <ApprovalStatusBadge status={selectedApproval.status} />
        </div>
      </div>

      <div className="p-5 space-y-5">
        <div className="grid grid-cols-2 gap-4 text-sm">
          <div className="rounded-lg bg-gray-50 p-3">
            <div className="text-gray-400">审批对象</div>
            <div className="mt-1 font-medium text-gray-700">{entityLabels[selectedApproval.entity_type] || selectedApproval.entity_type}</div>
          </div>
          <div className="rounded-lg bg-gray-50 p-3">
            <div className="text-gray-400">决策说明</div>
            <div className="mt-1 font-medium text-gray-700">{selectedApproval.decision_notes || '暂无'}</div>
          </div>
        </div>

        <AgentPayloadPanel payload={selectedApproval.payload} />
        <ApprovalManifestPanel
          manifest={selectedApproval.approval_manifest}
          digest={selectedApproval.approval_manifest_hash}
        />

        {requiresRiskOverride && (
          <div className="space-y-1">
            <label htmlFor="risk-override-reason" className="text-sm font-medium text-amber-800">
              风险例外原因（批准不完整审查或阻塞发现时必填）
            </label>
            <textarea
              id="risk-override-reason"
              aria-label="风险例外原因"
              value={riskOverrideReason}
              onChange={(event) => setRiskOverrideReason(event.target.value)}
              rows={3}
              maxLength={2000}
              className="w-full rounded-md border border-amber-300 px-3 py-2 text-sm"
            />
          </div>
        )}

        <div className="flex gap-3">
          <button disabled={disabled || selectedApproval.status !== 'pending' || (requiresRiskOverride && !riskOverrideReason.trim())} onClick={() => onDecide('approved', riskOverrideReason)} className="flex items-center gap-2 px-4 py-2 text-sm bg-green-600 text-white rounded-lg hover:bg-green-700">
            <CheckCircle2 className="w-4 h-4" />
            通过
          </button>
          <button disabled={disabled || selectedApproval.status !== 'pending'} onClick={() => onDecide('rejected')} className="flex items-center gap-2 px-4 py-2 text-sm bg-red-600 text-white rounded-lg hover:bg-red-700">
            <XCircle className="w-4 h-4" />
            拒绝
          </button>
          <button onClick={onAIReview} disabled={disabled} className="ml-auto flex items-center gap-2 px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 disabled:opacity-60">
            <Bot className="w-4 h-4" />
            {reviewing ? '审查中...' : 'AI 审查'}
          </button>
        </div>

        <div className="rounded-lg border border-gray-100 bg-gray-50 p-4">
          <div className="flex items-center gap-2 text-sm font-medium text-gray-700">
            <Bot className="w-4 h-4 text-indigo-500" />
            AI 审查建议
          </div>
          <pre className="mt-3 whitespace-pre-wrap text-sm text-gray-600 leading-6">{selectedApproval.ai_review || '尚未生成 AI 审查建议'}</pre>
        </div>
      </div>
    </div>
  );
}
