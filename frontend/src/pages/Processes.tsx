import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { CheckCircle2, KanbanSquare, Layers3, Plus, Route, Workflow, X, type LucideIcon } from 'lucide-react';
import { processesApi, projectsApi } from '../api/client';
import { normalizeProcess } from '../utils/normalize';

type Project = { id: string; name: string; key?: string };

type ProcessStage = {
  id: string;
  name: string;
  stage_type?: string;
  sort_order?: number;
  description?: string;
  entry_criteria?: string;
  exit_criteria?: string;
  wip_limit?: number;
};

type ProcessDef = {
  id: string;
  project_id: string | null;
  name: string;
  methodology: string;
  status: string;
  description?: string;
  policy?: string;
  stages?: ProcessStage[];
};

type MethodologyMeta = { label: string; icon: LucideIcon; className: string };
const methodologyMeta: Record<string, MethodologyMeta> = {
  waterfall: { label: '瀑布', icon: Route, className: 'bg-blue-100 text-blue-700 border-blue-200' },
  scrum: { label: 'Scrum', icon: Layers3, className: 'bg-indigo-100 text-indigo-700 border-indigo-200' },
  kanban: { label: 'Kanban', icon: KanbanSquare, className: 'bg-green-100 text-green-700 border-green-200' },
  hybrid: { label: '混合', icon: Workflow, className: 'bg-amber-100 text-amber-700 border-amber-200' },
};

const statusMeta: Record<string, { label: string; className: string }> = {
  draft: { label: '草稿', className: 'bg-slate-100 text-slate-600 border-slate-200' },
  active: { label: '启用中', className: 'bg-green-100 text-green-700 border-green-200' },
  archived: { label: '已归档', className: 'bg-gray-100 text-gray-500 border-gray-200' },
};

const mockProjects: Project[] = [{ id: 'demo-project', name: 'RDTools 平台', key: 'RDT' }];

const mockProcesses: ProcessDef[] = [
  {
    id: 'process-1',
    project_id: 'demo-project',
    name: '平台 MVP 瀑布门禁',
    methodology: 'waterfall',
    status: 'active',
    description: '用于重大版本的阶段式交付与审批。',
    policy: '所有阶段必须满足出口准则后才能进入下一阶段。',
    stages: [
      { id: 'stage-1', name: '需求分析', stage_type: 'analysis', sort_order: 10, exit_criteria: '需求基线评审通过' },
      { id: 'stage-2', name: '概要设计', stage_type: 'design', sort_order: 20, exit_criteria: '架构、接口和风险评审通过' },
      { id: 'stage-3', name: '编码实现', stage_type: 'development', sort_order: 30, exit_criteria: '代码评审和单元测试通过' },
      { id: 'stage-4', name: '系统测试', stage_type: 'testing', sort_order: 40, exit_criteria: '严重缺陷清零' },
      { id: 'stage-5', name: '发布上线', stage_type: 'release', sort_order: 50, exit_criteria: '上线审批和回滚方案齐备' },
    ],
  },
];

type TemplateForm = { methodology: string; name: string };

export default function Processes() {
  const [projects, setProjects] = useState<Project[]>(mockProjects);
  const [selectedProjectId, setSelectedProjectId] = useState<string | null>(mockProjects[0].id);
  const [processes, setProcesses] = useState<ProcessDef[]>(mockProcesses);
  const [selectedProcessId, setSelectedProcessId] = useState<string | null>(mockProcesses[0].id);
  const [showTemplateModal, setShowTemplateModal] = useState(false);
  const [templateForm, setTemplateForm] = useState<TemplateForm>({ methodology: 'scrum', name: '' });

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

    const loadProcesses = async () => {
      try {
        const res = await processesApi.list(selectedProjectId);
        if (res.data?.length) {
          const details = await Promise.all(res.data.map(async (process: ProcessDef) => {
            try {
              const detail = await processesApi.get(process.id);
              return normalizeProcess(detail.data);
            } catch {
              return normalizeProcess(process);
            }
          }));
          setProcesses(details);
          setSelectedProcessId(details[0].id);
        } else {
          setProcesses([]);
          setSelectedProcessId(null);
        }
      } catch {
        const filtered = mockProcesses.filter((process) => String(process.project_id) === String(selectedProjectId));
        setProcesses(filtered.length ? filtered : mockProcesses);
        setSelectedProcessId((filtered[0] || mockProcesses[0]).id);
      }
    };
    loadProcesses();
  }, [selectedProjectId]);

  const selectedProcess = useMemo(
    () => processes.find((process) => process.id === selectedProcessId) || processes[0],
    [processes, selectedProcessId]
  );

  const handleCreateFromTemplate = async (e: FormEvent) => {
    e.preventDefault();
    const payload = {
      project_id: selectedProjectId,
      methodology: templateForm.methodology,
      name: templateForm.name || `${methodologyMeta[templateForm.methodology].label} 研发流程`,
    };

    try {
      const res = await processesApi.createFromTemplate(payload);
      const created = normalizeProcess(res.data);
      setProcesses([created, ...processes]);
      setSelectedProcessId(created.id);
    } catch {
      const created: ProcessDef = {
        ...mockProcesses[0],
        ...payload,
        id: `process-${Date.now()}`,
        status: 'active',
        stages: (mockProcesses[0].stages || []).map((stage, index) => ({ ...stage, id: `stage-${Date.now()}-${index}` })),
      };
      setProcesses([created, ...processes]);
      setSelectedProcessId(created.id);
    }

    setShowTemplateModal(false);
    setTemplateForm({ methodology: 'scrum', name: '' });
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-gray-800">研发流程管理</h1>
          <p className="text-sm text-gray-500 mt-1">配置瀑布、Scrum、Kanban 和混合研发流程的阶段、门禁与 WIP 限制</p>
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
            onClick={() => setShowTemplateModal(true)}
            className="flex items-center gap-2 bg-indigo-600 text-white px-4 py-2.5 rounded-lg hover:bg-indigo-700 transition-colors text-sm font-medium"
          >
            <Plus className="w-4 h-4" />
            使用模板
          </button>
        </div>
      </div>

      <div className="grid grid-cols-[340px_1fr] gap-6">
        <div className="space-y-3">
          {processes.map((process) => (
            <ProcessListItem
              key={process.id}
              process={process}
              isActive={selectedProcess?.id === process.id}
              onSelect={() => setSelectedProcessId(process.id)}
            />
          ))}

          {!processes.length && (
            <div className="bg-white rounded-lg border border-dashed border-gray-300 p-6 text-center text-sm text-gray-500">
              当前项目暂无研发流程
            </div>
          )}
        </div>

        {selectedProcess ? (
          <ProcessDetail process={selectedProcess} />
        ) : (
          <div className="bg-white rounded-lg border border-dashed border-gray-300 p-10 text-center text-sm text-gray-500">
            选择或创建一个研发流程后查看详情
          </div>
        )}
      </div>

      {showTemplateModal && (
        <TemplateModal
          templateForm={templateForm}
          setTemplateForm={setTemplateForm}
          onClose={() => setShowTemplateModal(false)}
          onSubmit={handleCreateFromTemplate}
        />
      )}
    </div>
  );
}

function ProcessListItem({ process, isActive, onSelect }: { process: ProcessDef; isActive: boolean; onSelect: () => void }) {
  const methodology = methodologyMeta[process.methodology] || methodologyMeta.hybrid;
  const status = statusMeta[process.status] || statusMeta.draft;
  const Icon = methodology.icon;
  return (
    <button
      onClick={onSelect}
      className={`w-full text-left bg-white rounded-lg border p-4 shadow-sm hover:shadow-md transition-all ${
        isActive ? 'border-indigo-300 ring-2 ring-indigo-100' : 'border-gray-100'
      }`}
    >
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-2 min-w-0">
          <Icon className="w-4 h-4 text-indigo-500 shrink-0" />
          <span className="font-semibold text-gray-800 truncate">{process.name}</span>
        </div>
        <span className={`text-xs px-2 py-0.5 rounded-full border ${status.className}`}>{status.label}</span>
      </div>
      <div className="mt-3 flex items-center justify-between">
        <span className={`text-xs px-2 py-0.5 rounded-full border ${methodology.className}`}>{methodology.label}</span>
        <span className="text-xs text-gray-400">{process.stages?.length || 0} 个阶段</span>
      </div>
      <p className="mt-3 text-sm text-gray-500 line-clamp-2">{process.description || '暂无流程说明'}</p>
    </button>
  );
}

function ProcessDetail({ process }: { process: ProcessDef }) {
  const methodology = methodologyMeta[process.methodology] || methodologyMeta.hybrid;
  return (
    <div className="space-y-6">
      <div className="bg-white rounded-lg border border-gray-100 p-5 shadow-sm">
        <div className="flex items-start justify-between gap-4">
          <div>
            <div className="flex items-center gap-2">
              <Workflow className="w-5 h-5 text-indigo-500" />
              <h2 className="text-lg font-semibold text-gray-800">{process.name}</h2>
            </div>
            <p className="mt-2 text-sm text-gray-500">{process.description || '暂无流程说明'}</p>
          </div>
          <span className={`text-xs px-2 py-1 rounded-full border ${methodology.className}`}>{methodology.label}</span>
        </div>
        {process.policy && (
          <div className="mt-4 rounded-lg bg-gray-50 border border-gray-100 p-3 text-sm text-gray-600">
            {process.policy}
          </div>
        )}
      </div>

      <div className="bg-white rounded-lg border border-gray-100 shadow-sm">
        <div className="p-4 border-b border-gray-100">
          <h2 className="font-semibold text-gray-800">阶段流转</h2>
          <p className="text-sm text-gray-500 mt-1">每个阶段可以配置入口条件、出口准则和 WIP 限制</p>
        </div>
        <div className="p-4 overflow-x-auto">
          <div className="flex gap-3 min-w-max">
            {(process.stages || []).map((stage, index) => (
              <ProcessStageCard key={stage.id} stage={stage} index={index} />
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

function ProcessStageCard({ stage, index }: { stage: ProcessStage; index: number }) {
  return (
    <div className="w-56 rounded-lg border border-gray-200 bg-gray-50 p-4">
      <div className="flex items-center justify-between">
        <span className="text-xs text-gray-400">阶段 {index + 1}</span>
        {stage.wip_limit ? <span className="text-xs px-2 py-0.5 rounded-full bg-white text-gray-500">WIP {stage.wip_limit}</span> : null}
      </div>
      <h3 className="mt-3 font-semibold text-gray-800">{stage.name}</h3>
      {stage.description && <p className="mt-2 text-sm text-gray-500">{stage.description}</p>}
      <div className="mt-4 space-y-2">
        {stage.entry_criteria && (
          <div className="text-xs text-gray-500">
            <span className="font-medium text-gray-700">入口：</span>{stage.entry_criteria}
          </div>
        )}
        {stage.exit_criteria && (
          <div className="flex gap-2 text-xs text-gray-500">
            <CheckCircle2 className="w-3.5 h-3.5 text-green-500 mt-0.5 shrink-0" />
            <span>{stage.exit_criteria}</span>
          </div>
        )}
      </div>
    </div>
  );
}

function TemplateModal({ templateForm, setTemplateForm, onClose, onSubmit }: {
  templateForm: TemplateForm;
  setTemplateForm: React.Dispatch<React.SetStateAction<TemplateForm>>;
  onClose: () => void;
  onSubmit: (e: FormEvent) => void;
}) {
  return (
    <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
      <div className="bg-white rounded-lg shadow-xl w-full max-w-lg mx-4 p-6">
        <div className="flex items-center justify-between mb-5">
          <h3 className="text-lg font-semibold text-gray-800">使用流程模板</h3>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600"><X className="w-5 h-5" /></button>
        </div>
        <form onSubmit={onSubmit} className="space-y-4">
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">方法论</label>
            <select
              value={templateForm.methodology}
              onChange={(e) => setTemplateForm({ ...templateForm, methodology: e.target.value })}
              className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm bg-white"
            >
              {Object.entries(methodologyMeta).map(([value, meta]) => (
                <option key={value} value={value}>{meta.label}</option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">流程名称</label>
            <input
              value={templateForm.name}
              onChange={(e) => setTemplateForm({ ...templateForm, name: e.target.value })}
              className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm"
              placeholder={`${methodologyMeta[templateForm.methodology].label} 研发流程`}
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            {Object.entries(methodologyMeta).map(([value, meta]) => {
              const Icon = meta.icon;
              return (
                <button
                  key={value}
                  type="button"
                  onClick={() => setTemplateForm({ ...templateForm, methodology: value })}
                  className={`flex items-center gap-2 rounded-lg border px-3 py-3 text-sm ${
                    templateForm.methodology === value ? 'border-indigo-400 bg-indigo-50 text-indigo-700' : 'border-gray-200 text-gray-600'
                  }`}
                >
                  <Icon className="w-4 h-4" />
                  {meta.label}
                </button>
              );
            })}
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
