import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { Play, Plus, ToggleLeft, ToggleRight, WandSparkles, X } from 'lucide-react';
import { automationsApi, projectsApi } from '../api/client';

type Project = { id: string; name: string; key?: string };

type AutomationRule = {
  id: string;
  project_id: string | null;
  name: string;
  description?: string;
  trigger: string;
  action: string;
  condition?: string;
  action_config?: string;
  is_active: boolean;
};

const mockProjects: Project[] = [{ id: 'demo-project', name: 'RDTools 平台', key: 'RDT' }];

const triggerLabels: Record<string, string> = {
  status_changed: '状态变更',
  test_failed: '测试失败',
  approval_decided: '审批决策',
  release_ready: '发布就绪',
  manual: '手动触发',
};

const actionLabels: Record<string, string> = {
  create_issue: '创建 Issue',
  create_approval: '创建审批',
  notify_owner: '通知负责人',
  generate_ai_summary: '生成 AI 摘要',
  update_status: '更新状态',
};

const mockRules: AutomationRule[] = [
  {
    id: 'auto-1',
    project_id: 'demo-project',
    name: '测试失败自动创建 Issue',
    description: '当测试运行出现失败结果时，提醒测试负责人创建缺陷。',
    trigger: 'test_failed',
    action: 'create_issue',
    condition: 'failed_or_blocked_results > 0',
    action_config: 'issue_type=bug; priority=high',
    is_active: true,
  },
  {
    id: 'auto-2',
    project_id: 'demo-project',
    name: '发布就绪生成摘要',
    description: '发布进入 ready 时生成 AI 发布摘要。',
    trigger: 'release_ready',
    action: 'generate_ai_summary',
    condition: 'release.status == ready',
    action_config: 'audience=stakeholders',
    is_active: true,
  },
];

type RuleForm = { name: string; description: string; trigger: string; action: string; condition: string; action_config: string };

type RunResult = { status: string; result: string };

export default function Automations() {
  const [projects, setProjects] = useState<Project[]>(mockProjects);
  const [selectedProjectId, setSelectedProjectId] = useState<string | null>(mockProjects[0].id);
  const [rules, setRules] = useState<AutomationRule[]>(mockRules);
  const [selectedRuleId, setSelectedRuleId] = useState<string | null>(mockRules[0].id);
  const [showModal, setShowModal] = useState(false);
  const [simulating, setSimulating] = useState(false);
  const [lastRun, setLastRun] = useState<RunResult | null>(null);
  const [form, setForm] = useState<RuleForm>({
    name: '',
    description: '',
    trigger: 'status_changed',
    action: 'notify_owner',
    condition: '',
    action_config: '',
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

    const loadRules = async () => {
      try {
        const res = await automationsApi.list(selectedProjectId);
        if (res.data?.length) {
          setRules(res.data);
          setSelectedRuleId(res.data[0].id);
        } else {
          setRules([]);
          setSelectedRuleId(null);
        }
      } catch {
        setRules(mockRules);
        setSelectedRuleId(mockRules[0].id);
      }
    };
    loadRules();
  }, [selectedProjectId]);

  const selectedRule = useMemo(
    () => rules.find((rule) => rule.id === selectedRuleId) || rules[0],
    [rules, selectedRuleId]
  );

  const counts = useMemo(() => ({
    total: rules.length,
    active: rules.filter((rule) => rule.is_active).length,
    manual: rules.filter((rule) => rule.trigger === 'manual').length,
  }), [rules]);

  const handleCreate = async (e: FormEvent) => {
    e.preventDefault();
    const payload = { ...form, project_id: selectedProjectId, is_active: true };
    try {
      const res = await automationsApi.create(payload);
      setRules([res.data, ...rules]);
      setSelectedRuleId(res.data.id);
    } catch {
      const created: AutomationRule = { ...payload, id: `auto-${Date.now()}` };
      setRules([created, ...rules]);
      setSelectedRuleId(created.id);
    }
    setShowModal(false);
    setForm({ name: '', description: '', trigger: 'status_changed', action: 'notify_owner', condition: '', action_config: '' });
  };

  const toggleActive = async (rule: AutomationRule) => {
    const is_active = !rule.is_active;
    setRules((current) => current.map((item) => (
      item.id === rule.id ? { ...item, is_active } : item
    )));
    try {
      await automationsApi.update(rule.id, { is_active });
    } catch {
      setRules((current) => current.map((item) => (
        item.id === rule.id ? { ...item, is_active: rule.is_active } : item
      )));
    }
  };

  const simulate = async () => {
    if (!selectedRule) return;
    setSimulating(true);
    setLastRun(null);
    try {
      const res = await automationsApi.simulate(selectedRule.id, {
        event_payload: '{"source":"manual-ui"}',
      });
      setLastRun(res.data);
    } catch {
      setLastRun({
        status: selectedRule.is_active ? 'success' : 'skipped',
        result: `模拟执行：当 ${triggerLabels[selectedRule.trigger]} 时执行 ${actionLabels[selectedRule.action]}`,
      });
    } finally {
      setSimulating(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-gray-800">自动化规则</h1>
          <p className="text-sm text-gray-500 mt-1">配置研发流程中的触发器和动作，减少重复操作</p>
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
            新建规则
          </button>
        </div>
      </div>

      <div className="grid grid-cols-3 gap-4">
        <div className="bg-white rounded-lg border border-gray-100 p-4 shadow-sm">
          <div className="flex items-center gap-2 text-sm text-gray-500"><WandSparkles className="w-4 h-4 text-indigo-500" />规则数</div>
          <div className="mt-3 text-2xl font-bold text-gray-800">{counts.total}</div>
        </div>
        <div className="bg-white rounded-lg border border-gray-100 p-4 shadow-sm">
          <div className="flex items-center gap-2 text-sm text-gray-500"><ToggleRight className="w-4 h-4 text-green-500" />启用中</div>
          <div className="mt-3 text-2xl font-bold text-gray-800">{counts.active}</div>
        </div>
        <div className="bg-white rounded-lg border border-gray-100 p-4 shadow-sm">
          <div className="flex items-center gap-2 text-sm text-gray-500"><Play className="w-4 h-4 text-amber-500" />手动触发</div>
          <div className="mt-3 text-2xl font-bold text-gray-800">{counts.manual}</div>
        </div>
      </div>

      <div className="grid grid-cols-[380px_1fr] gap-6">
        <div className="space-y-3">
          {rules.map((rule) => (
            <RuleListItem
              key={rule.id}
              rule={rule}
              isActive={selectedRule?.id === rule.id}
              onSelect={() => { setSelectedRuleId(rule.id); setLastRun(null); }}
            />
          ))}
        </div>

        {selectedRule ? (
          <RuleDetail
            rule={selectedRule}
            simulating={simulating}
            lastRun={lastRun}
            onToggle={() => toggleActive(selectedRule)}
            onSimulate={simulate}
          />
        ) : (
          <div className="p-10 text-center text-sm text-gray-500">选择或创建一个自动化规则</div>
        )}
      </div>

      {showModal && (
        <CreateRuleModal form={form} setForm={setForm} onClose={() => setShowModal(false)} onSubmit={handleCreate} />
      )}
    </div>
  );
}

function RuleListItem({ rule, isActive, onSelect }: { rule: AutomationRule; isActive: boolean; onSelect: () => void }) {
  return (
    <button
      onClick={onSelect}
      className={`w-full text-left bg-white rounded-lg border p-4 shadow-sm hover:shadow-md transition-all ${
        isActive ? 'border-indigo-300 ring-2 ring-indigo-100' : 'border-gray-100'
      }`}
    >
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-2 min-w-0">
          <WandSparkles className="w-4 h-4 text-indigo-500 shrink-0" />
          <span className="font-semibold text-gray-800 truncate">{rule.name}</span>
        </div>
        <span className={`text-xs px-2 py-0.5 rounded-full ${rule.is_active ? 'bg-green-100 text-green-700' : 'bg-gray-100 text-gray-500'}`}>
          {rule.is_active ? '启用' : '停用'}
        </span>
      </div>
      <p className="mt-3 text-sm text-gray-500 line-clamp-2">{rule.description || '暂无说明'}</p>
      <div className="mt-3 text-xs text-gray-400">{triggerLabels[rule.trigger]} → {actionLabels[rule.action]}</div>
    </button>
  );
}

function RuleDetail({ rule, simulating, lastRun, onToggle, onSimulate }: {
  rule: AutomationRule;
  simulating: boolean;
  lastRun: RunResult | null;
  onToggle: () => void;
  onSimulate: () => void;
}) {
  const active = rule.is_active;
  return (
    <div className="bg-white rounded-lg border border-gray-100 shadow-sm">
      <div className="p-5 border-b border-gray-100">
        <div className="flex items-center justify-between gap-4">
          <div>
            <h2 className="text-lg font-semibold text-gray-800">{rule.name}</h2>
            <p className="mt-2 text-sm text-gray-500">{rule.description || '暂无说明'}</p>
          </div>
          <button
            onClick={onToggle}
            className={`inline-flex items-center gap-2 px-3 py-2 rounded-lg text-sm ${
              active ? 'bg-green-50 text-green-700' : 'bg-gray-100 text-gray-500'
            }`}
          >
            {active ? <ToggleRight className="w-4 h-4" /> : <ToggleLeft className="w-4 h-4" />}
            {active ? '启用' : '停用'}
          </button>
        </div>
      </div>
      <div className="p-5 space-y-4">
        <div className="grid grid-cols-2 gap-4 text-sm">
          <div className="rounded-lg bg-gray-50 p-3">
            <div className="text-gray-400">触发器</div>
            <div className="mt-1 font-medium text-gray-700">{triggerLabels[rule.trigger]}</div>
          </div>
          <div className="rounded-lg bg-gray-50 p-3">
            <div className="text-gray-400">动作</div>
            <div className="mt-1 font-medium text-gray-700">{actionLabels[rule.action]}</div>
          </div>
          <div className="rounded-lg bg-gray-50 p-3">
            <div className="text-gray-400">条件</div>
            <div className="mt-1 font-medium text-gray-700">{rule.condition || '无'}</div>
          </div>
          <div className="rounded-lg bg-gray-50 p-3">
            <div className="text-gray-400">动作配置</div>
            <div className="mt-1 font-medium text-gray-700">{rule.action_config || '无'}</div>
          </div>
        </div>
        <button
          onClick={onSimulate}
          disabled={simulating}
          className="flex items-center gap-2 px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 disabled:opacity-60"
        >
          <Play className="w-4 h-4" />
          {simulating ? '模拟中...' : '模拟运行'}
        </button>
        {lastRun && (
          <div className="rounded-lg border border-gray-100 bg-gray-50 p-4 text-sm text-gray-700">
            <div className="font-medium">运行状态：{lastRun.status}</div>
            <div className="mt-2">{lastRun.result}</div>
          </div>
        )}
      </div>
    </div>
  );
}

function CreateRuleModal({ form, setForm, onClose, onSubmit }: {
  form: RuleForm;
  setForm: React.Dispatch<React.SetStateAction<RuleForm>>;
  onClose: () => void;
  onSubmit: (e: FormEvent) => void;
}) {
  return (
    <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
      <div className="bg-white rounded-lg shadow-xl w-full max-w-xl mx-4 p-6">
        <div className="flex items-center justify-between mb-5">
          <h3 className="text-lg font-semibold text-gray-800">新建自动化规则</h3>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600"><X className="w-5 h-5" /></button>
        </div>
        <form onSubmit={onSubmit} className="space-y-4">
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">名称</label>
            <input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm" required />
          </div>
          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">触发器</label>
              <select value={form.trigger} onChange={(e) => setForm({ ...form, trigger: e.target.value })} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm bg-white">
                {Object.entries(triggerLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
            </div>
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">动作</label>
              <select value={form.action} onChange={(e) => setForm({ ...form, action: e.target.value })} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm bg-white">
                {Object.entries(actionLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
            </div>
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">说明</label>
            <textarea value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} rows={2} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm resize-none" />
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">条件</label>
            <input value={form.condition} onChange={(e) => setForm({ ...form, condition: e.target.value })} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm" placeholder="如: priority == high" />
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">动作配置</label>
            <input value={form.action_config} onChange={(e) => setForm({ ...form, action_config: e.target.value })} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm" placeholder="如: assignee=owner" />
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
