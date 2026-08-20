import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { Bot, CheckCircle2, Clock3, FileCheck2, Plus, ShieldCheck, X, XCircle, type LucideIcon } from 'lucide-react';
import { approvalsApi, projectsApi } from '../api/client';

type Finding = { severity?: string; action?: string; file?: string; line?: number; description?: string };

type ApprovalPayload = {
  changed_files?: string[];
  diff?: string;
  thought?: string;
  tool?: string;
  findings?: Finding[];
  auto_approvable?: boolean;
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
          ? <span className="text-[10px] px-2 py-0.5 rounded-full bg-green-50 text-green-700 border border-green-200">review 建议可自动通过</span>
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
  return { changed, diff, thought, tool, findings, autoApprovable };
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
  const { changed, diff, thought, tool, findings, autoApprovable } = p;
  const empty = !changed.length && !diff && !thought && !tool && !findings.length;
  if (empty) return null;
  return (
    <div className="rounded-lg border border-indigo-100 bg-indigo-50/40 p-4 space-y-3">
      <div className="flex items-center gap-2 text-sm font-medium text-indigo-700">
        <ShieldCheck className="w-4 h-4" />
        Agent 变更预览
        {tool && <span className="ml-1 text-xs text-indigo-400">({tool})</span>}
      </div>
      <AgentThought thought={thought} />
      <FindingsPanel findings={findings} autoApprovable={autoApprovable} />
      <ChangedFiles changed={changed} />
      <AgentDiff diff={diff} />
    </div>
  );
}

const mockProjects: Project[] = [{ id: 'demo-project', name: 'RDTools 平台', key: 'RDT' }];

const mockApprovals: Approval[] = [
  {
    id: 'approval-1',
    project_id: 'demo-project',
    entity_type: 'release',
    title: 'v1.0.0 发布上线审批',
    description: '发布需求、Issue、测试执行与发布说明主流程。',
    status: 'pending',
    decision_notes: '',
    ai_review: '',
  },
  {
    id: 'approval-2',
    project_id: 'demo-project',
    entity_type: 'test_run',
    title: 'v1.0 回归测试通过确认',
    description: '确认失败用例清零后进入发布。',
    status: 'approved',
    decision_notes: '测试门禁通过。',
    ai_review: '',
  },
];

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

export default function Approvals() {
  const [projects, setProjects] = useState<Project[]>(mockProjects);
  const [selectedProjectId, setSelectedProjectId] = useState<string | null>(mockProjects[0].id);
  const [approvals, setApprovals] = useState<Approval[]>(mockApprovals);
  const [selectedApprovalId, setSelectedApprovalId] = useState<string | null>(mockApprovals[0].id);
  const [showModal, setShowModal] = useState(false);
  const [reviewing, setReviewing] = useState(false);
  const [form, setForm] = useState<ApprovalForm>({
    entity_type: 'release',
    title: '',
    description: '',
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

    const loadApprovals = async () => {
      try {
        const res = await approvalsApi.list({ project_id: selectedProjectId });
        if (res.data?.length) {
          setApprovals(res.data);
          setSelectedApprovalId(res.data[0].id);
        } else {
          setApprovals([]);
          setSelectedApprovalId(null);
        }
      } catch {
        const filtered = mockApprovals.filter((approval) => String(approval.project_id) === String(selectedProjectId));
        setApprovals(filtered.length ? filtered : mockApprovals);
        setSelectedApprovalId((filtered[0] || mockApprovals[0]).id);
      }
    };
    loadApprovals();
  }, [selectedProjectId]);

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
    const payload = { ...form, project_id: selectedProjectId };
    try {
      const res = await approvalsApi.create(payload);
      setApprovals([res.data, ...approvals]);
      setSelectedApprovalId(res.data.id);
    } catch {
      const created: Approval = {
        ...payload,
        id: `approval-${Date.now()}`,
        status: 'pending',
        decision_notes: '',
        ai_review: '',
      };
      setApprovals([created, ...approvals]);
      setSelectedApprovalId(created.id);
    }
    setShowModal(false);
    setForm({ entity_type: 'release', title: '', description: '' });
  };

  const decideLocal = async (status: string) => {
    if (!selectedApproval) return;
    const decision_notes = status === 'approved' ? '审批通过。' : '审批拒绝，需要补充材料。';
    try {
      const res = await approvalsApi.decide(selectedApproval.id, { status, decision_notes });
      setApprovals((current) => current.map((approval) => (
        approval.id === selectedApproval.id ? res.data : approval
      )));
    } catch {
      setApprovals((current) => current.map((approval) => (
        approval.id === selectedApproval.id ? { ...approval, status, decision_notes } : approval
      )));
    }
  };

  const handleAIReview = async () => {
    if (!selectedApproval) return;
    setReviewing(true);
    try {
      const res = await approvalsApi.aiReview(selectedApproval.id, {
        include_risks: true,
        include_checklist: true,
      });
      const ai_review = res.data?.review || '';
      setApprovals((current) => current.map((approval) => (
        approval.id === selectedApproval.id ? { ...approval, ai_review } : approval
      )));
    } catch {
      const ai_review = `建议审批人重点确认：\n- ${entityLabels[selectedApproval.entity_type] || selectedApproval.entity_type} 范围是否清晰\n- 关联测试和风险是否完成闭环\n- 回滚、责任人和时间窗口是否明确\n\n当前建议：材料满足基础审查条件，但发布前仍需确认阻塞项清零。`;
      setApprovals((current) => current.map((approval) => (
        approval.id === selectedApproval.id ? { ...approval, ai_review } : approval
      )));
    } finally {
      setReviewing(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-gray-800">审批中心</h1>
          <p className="text-sm text-gray-500 mt-1">管理需求基线、测试门禁、发布上线等研发审批，并用 AI 辅助审查</p>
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
            发起审批
          </button>
        </div>
      </div>

      <div className="grid grid-cols-4 gap-4">
        {Object.entries(statusMeta).map(([status, meta]) => {
          const Icon = meta.icon;
          return (
            <div key={status} className="bg-white rounded-lg border border-gray-100 p-4 shadow-sm">
              <div className="flex items-center gap-2 text-sm text-gray-500">
                <Icon className="w-4 h-4" />
                {meta.label}
              </div>
              <div className="mt-3 text-2xl font-bold text-gray-800">{counts[status] || 0}</div>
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
                onClick={() => setSelectedApprovalId(approval.id)}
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

        <ApprovalDetail selectedApproval={selectedApproval} onDecide={decideLocal} onAIReview={handleAIReview} reviewing={reviewing} />
      </div>

      {showModal && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
          <div className="bg-white rounded-lg shadow-xl w-full max-w-lg mx-4 p-6">
            <div className="flex items-center justify-between mb-5">
              <h3 className="text-lg font-semibold text-gray-800">发起审批</h3>
              <button onClick={() => setShowModal(false)} className="text-gray-400 hover:text-gray-600"><X className="w-5 h-5" /></button>
            </div>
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
                <button type="button" onClick={() => setShowModal(false)} className="px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 rounded-lg">取消</button>
                <button type="submit" className="px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700">提交</button>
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

function ApprovalDetail({ selectedApproval, onDecide, onAIReview, reviewing }: {
  selectedApproval: Approval | undefined;
  onDecide: (status: string) => void;
  onAIReview: () => void;
  reviewing: boolean;
}) {
  if (!selectedApproval) {
    return (
      <div className="bg-white rounded-lg border border-gray-100 shadow-sm">
        <div className="p-10 text-center text-sm text-gray-500">选择或发起一个审批后查看详情</div>
      </div>
    );
  }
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

        <div className="flex gap-3">
          <button onClick={() => onDecide('approved')} className="flex items-center gap-2 px-4 py-2 text-sm bg-green-600 text-white rounded-lg hover:bg-green-700">
            <CheckCircle2 className="w-4 h-4" />
            通过
          </button>
          <button onClick={() => onDecide('rejected')} className="flex items-center gap-2 px-4 py-2 text-sm bg-red-600 text-white rounded-lg hover:bg-red-700">
            <XCircle className="w-4 h-4" />
            拒绝
          </button>
          <button onClick={onAIReview} disabled={reviewing} className="ml-auto flex items-center gap-2 px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 disabled:opacity-60">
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
