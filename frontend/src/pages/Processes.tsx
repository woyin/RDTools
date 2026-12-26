import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { CheckCircle2, KanbanSquare, Layers3, Plus, RefreshCw, Route, Workflow, X, type LucideIcon } from 'lucide-react';
import { processTemplatesApi, processesApi, projectsApi } from '../api/client';
import { normalizeProcess } from '../utils/normalize';
import { describeApiError } from '../lib/apiError';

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
  gate_role?: string | null;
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

type EnterpriseTemplate = { id: string; name: string; description?: string | null; methodology?: string };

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

const gateRoleLabels: Record<string, string> = {
  owner: '门禁：仅拥有者',
  admin: '门禁：管理员及以上',
  member: '门禁：成员及以上',
};

type TemplateForm = { mode: 'methodology' | 'template'; methodology: string; template_id: string; name: string };

/** 研发流程管理：真实项目/流程数据、从企业模板或内置方法论创建流程、展示阶段门禁角色。 */
export default function Processes() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [projectsError, setProjectsError] = useState('');
  const [projectsReload, setProjectsReload] = useState(0);
  const [selectedProjectId, setSelectedProjectId] = useState<string | null>(null);
  const [processes, setProcesses] = useState<ProcessDef[]>([]);
  const [processesLoading, setProcessesLoading] = useState(false);
  const [processesError, setProcessesError] = useState('');
  const [processesReload, setProcessesReload] = useState(0);
  const [selectedProcessId, setSelectedProcessId] = useState<string | null>(null);
  const [showTemplateModal, setShowTemplateModal] = useState(false);
  const [templateForm, setTemplateForm] = useState<TemplateForm>({ mode: 'methodology', methodology: 'scrum', template_id: '', name: '' });
  const [templates, setTemplates] = useState<EnterpriseTemplate[]>([]);
  const [templatesError, setTemplatesError] = useState('');
  const [modalError, setModalError] = useState('');
  const [creating, setCreating] = useState(false);

  useEffect(() => {
    let active = true;
    setProjectsError('');
    projectsApi.list()
      .then((res) => {
        if (!active) return;
        const rows = (res.data || []) as Project[];
        setProjects(rows);
        setSelectedProjectId((current) => (
          current && rows.some((project) => project.id === current) ? current : rows[0]?.id ?? null
        ));
      })
      .catch((error: unknown) => {
        if (!active) return;
        setProjects([]);
        setSelectedProjectId(null);
        setProjectsError('项目列表加载失败：' + describeApiError(error, '请检查网络后重试'));
      });
    return () => { active = false; };
  }, [projectsReload]);

  useEffect(() => {
    if (!selectedProjectId) {
      setProcesses([]);
      setSelectedProcessId(null);
      return;
    }
    let active = true;
    setProcessesLoading(true);
    setProcessesError('');
    const loadProcesses = async () => {
      try {
        const res = await processesApi.list(selectedProjectId);
        if (!active) return;
        const rows = (res.data || []) as ProcessDef[];
        if (!rows.length) {
          setProcesses([]);
          setSelectedProcessId(null);
          return;
        }
        const details = await Promise.all(rows.map(async (process) => {
          try {
            const detail = await processesApi.get(process.id);
            return normalizeProcess(detail.data) as ProcessDef;
          } catch {
            return normalizeProcess(process) as ProcessDef;
          }
        }));
        if (!active) return;
        setProcesses(details);
        setSelectedProcessId((current) => (
          current && details.some((process) => process.id === current) ? current : details[0]?.id ?? null
        ));
      } catch (error: unknown) {
        if (!active) return;
        setProcesses([]);
        setSelectedProcessId(null);
        setProcessesError('研发流程加载失败：' + describeApiError(error, '请检查权限后重试'));
      } finally {
        if (active) setProcessesLoading(false);
      }
    };
    void loadProcesses();
    return () => { active = false; };
  }, [selectedProjectId, processesReload]);

  const openTemplateModal = () => {
    setModalError('');
    setTemplatesError('');
    setShowTemplateModal(true);
    processTemplatesApi.list({ active_only: true })
      .then((res) => setTemplates((res.data || []) as EnterpriseTemplate[]))
      .catch((error: unknown) => {
        setTemplates([]);
        setTemplatesError('企业流程模板加载失败：' + describeApiError(error, '可改用内置方法论'));
      });
  };

  const selectedProcess = useMemo(
    () => processes.find((process) => process.id === selectedProcessId) || processes[0],
    [processes, selectedProcessId]
  );

  const handleCreateFromTemplate = async (e: FormEvent) => {
    e.preventDefault();
    if (!selectedProjectId) {
      setModalError('请先选择项目');
      return;
    }
    if (templateForm.mode === 'template' && !templateForm.template_id) {
      setModalError('请选择企业流程模板');
      return;
    }
    const payload: Record<string, unknown> = { project_id: selectedProjectId };
    if (templateForm.mode === 'template') {
      payload.template_id = templateForm.template_id;
    } else {
      payload.methodology = templateForm.methodology;
    }
    if (templateForm.name.trim()) payload.name = templateForm.name.trim();

    setCreating(true);
    setModalError('');
    try {
      const res = await processesApi.createFromTemplate(payload);
      const created = normalizeProcess(res.data) as ProcessDef;
      setProcesses((current) => [created, ...current]);
      setSelectedProcessId(created.id);
      setShowTemplateModal(false);
      setTemplateForm({ mode: 'methodology', methodology: 'scrum', template_id: '', name: '' });
    } catch (error: unknown) {
      setModalError('创建流程失败：' + describeApiError(error, '请检查权限或模板后重试'));
    } finally {
      setCreating(false);
    }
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
            aria-label="选择项目"
            value={selectedProjectId || ''}
            onChange={(e) => setSelectedProjectId(e.target.value)}
            className="px-3 py-2 border border-gray-300 rounded-lg bg-white text-sm outline-none focus:ring-2 focus:ring-indigo-500"
          >
            {projects.length === 0 && <option value="">暂无可选项目</option>}
            {projects.map((project) => (
              <option key={project.id} value={project.id}>{project.name}</option>
            ))}
          </select>
          <button
            type="button"
            onClick={openTemplateModal}
            disabled={!selectedProjectId}
            className="flex items-center gap-2 bg-indigo-600 text-white px-4 py-2.5 rounded-lg hover:bg-indigo-700 transition-colors text-sm font-medium disabled:opacity-50 disabled:cursor-not-allowed"
          >
            <Plus className="w-4 h-4" />
            使用模板
          </button>
        </div>
      </div>

      {projectsError && (
        <div role="alert" className="flex items-center justify-between gap-3 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">
          <span>{projectsError}</span>
          <button type="button" onClick={() => setProjectsReload((key) => key + 1)} className="shrink-0 underline">重试</button>
        </div>
      )}
      {processesError && (
        <div role="alert" className="flex items-center justify-between gap-3 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">
          <span>{processesError}</span>
          <button type="button" onClick={() => setProcessesReload((key) => key + 1)} className="shrink-0 underline">重试</button>
        </div>
      )}

      <div className="grid grid-cols-[340px_1fr] gap-6">
        <div className="space-y-3">
          {processesLoading && <p className="text-sm text-gray-500">流程加载中...</p>}
          {!processesLoading && processes.map((process) => (
            <ProcessListItem
              key={process.id}
              process={process}
              isActive={selectedProcess?.id === process.id}
              onSelect={() => setSelectedProcessId(process.id)}
            />
          ))}

          {!processesLoading && !processesError && !processes.length && (
            <div className="bg-white rounded-lg border border-dashed border-gray-300 p-6 text-center text-sm text-gray-500">
              {selectedProjectId ? '当前项目暂无研发流程' : '请先选择项目'}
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
          templates={templates}
          templatesError={templatesError}
          modalError={modalError}
          creating={creating}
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
      type="button"
      onClick={onSelect}
      className={'w-full text-left bg-white rounded-lg border p-4 shadow-sm hover:shadow-md transition-all ' + (
        isActive ? 'border-indigo-300 ring-2 ring-indigo-100' : 'border-gray-100'
      )}
    >
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-2 min-w-0">
          <Icon className="w-4 h-4 text-indigo-500 shrink-0" />
          <span className="font-semibold text-gray-800 truncate">{process.name}</span>
        </div>
        <span className={'text-xs px-2 py-0.5 rounded-full border ' + status.className}>{status.label}</span>
      </div>
      <div className="mt-3 flex items-center justify-between">
        <span className={'text-xs px-2 py-0.5 rounded-full border ' + methodology.className}>{methodology.label}</span>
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
          <span className={'text-xs px-2 py-1 rounded-full border ' + methodology.className}>{methodology.label}</span>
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
              <ProcessStageCard key={stage.id || index} stage={stage} index={index} />
            ))}
          </div>
          {(process.stages || []).length === 0 && (
            <p className="text-sm text-gray-400">该流程暂无阶段配置</p>
          )}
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
      {stage.gate_role && (
        <span className="mt-2 inline-block text-xs px-2 py-0.5 rounded-full border border-indigo-200 bg-indigo-50 text-indigo-700">
          {gateRoleLabels[stage.gate_role] || ('门禁：' + stage.gate_role)}
        </span>
      )}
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

function TemplateModal({ templateForm, setTemplateForm, templates, templatesError, modalError, creating, onClose, onSubmit }: {
  templateForm: TemplateForm;
  setTemplateForm: React.Dispatch<React.SetStateAction<TemplateForm>>;
  templates: EnterpriseTemplate[];
  templatesError: string;
  modalError: string;
  creating: boolean;
  onClose: () => void;
  onSubmit: (e: FormEvent) => void;
}) {
  return (
    <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
      <div className="bg-white rounded-lg shadow-xl w-full max-w-lg mx-4 p-6">
        <div className="flex items-center justify-between mb-5">
          <h3 className="text-lg font-semibold text-gray-800">使用流程模板</h3>
          <button type="button" onClick={onClose} className="text-gray-400 hover:text-gray-600"><X className="w-5 h-5" /></button>
        </div>
        <form onSubmit={onSubmit} className="space-y-4">
          <div className="grid grid-cols-2 gap-3">
            <button
              type="button"
              onClick={() => setTemplateForm({ ...templateForm, mode: 'methodology' })}
              className={'rounded-lg border px-3 py-2 text-sm ' + (templateForm.mode === 'methodology' ? 'border-indigo-400 bg-indigo-50 text-indigo-700' : 'border-gray-200 text-gray-600')}
            >
              内置方法论
            </button>
            <button
              type="button"
              onClick={() => setTemplateForm({ ...templateForm, mode: 'template' })}
              className={'rounded-lg border px-3 py-2 text-sm ' + (templateForm.mode === 'template' ? 'border-indigo-400 bg-indigo-50 text-indigo-700' : 'border-gray-200 text-gray-600')}
            >
              企业流程模板
            </button>
          </div>

          {templateForm.mode === 'template' ? (
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1" htmlFor="process-template-select">企业流程模板</label>
              <select
                id="process-template-select"
                value={templateForm.template_id}
                onChange={(e) => setTemplateForm({ ...templateForm, template_id: e.target.value })}
                className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm bg-white"
              >
                <option value="">{templates.length ? '请选择模板' : '暂无可用的企业流程模板'}</option>
                {templates.map((template) => (
                  <option key={template.id} value={template.id}>{template.name}</option>
                ))}
              </select>
              {templatesError && <p role="alert" className="mt-1 text-xs text-red-600">{templatesError}</p>}
              {!templatesError && templates.length === 0 && (
                <p className="mt-1 text-xs text-gray-400">可由管理员在「企业流程模板」中创建，或改用内置方法论</p>
              )}
            </div>
          ) : (
            <>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1" htmlFor="process-methodology">方法论</label>
                <select
                  id="process-methodology"
                  value={templateForm.methodology}
                  onChange={(e) => setTemplateForm({ ...templateForm, methodology: e.target.value })}
                  className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm bg-white"
                >
                  {Object.entries(methodologyMeta).map(([value, meta]) => (
                    <option key={value} value={value}>{meta.label}</option>
                  ))}
                </select>
              </div>
              <div className="grid grid-cols-2 gap-3">
                {Object.entries(methodologyMeta).map(([value, meta]) => {
                  const Icon = meta.icon;
                  return (
                    <button
                      key={value}
                      type="button"
                      onClick={() => setTemplateForm({ ...templateForm, methodology: value })}
                      className={'flex items-center gap-2 rounded-lg border px-3 py-3 text-sm ' + (
                        templateForm.methodology === value ? 'border-indigo-400 bg-indigo-50 text-indigo-700' : 'border-gray-200 text-gray-600'
                      )}
                    >
                      <Icon className="w-4 h-4" />
                      {meta.label}
                    </button>
                  );
                })}
              </div>
            </>
          )}

          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1" htmlFor="process-name">流程名称（可选）</label>
            <input
              id="process-name"
              value={templateForm.name}
              onChange={(e) => setTemplateForm({ ...templateForm, name: e.target.value })}
              className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm"
              placeholder={templateForm.mode === 'template' ? '默认使用模板名称' : methodologyMeta[templateForm.methodology].label + ' 研发流程'}
            />
          </div>
          {modalError && <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{modalError}</p>}
          <div className="flex justify-end gap-3 pt-2">
            <button type="button" onClick={onClose} className="px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 rounded-lg">取消</button>
            <button type="submit" disabled={creating} className="px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 disabled:opacity-50">
              {creating ? '创建中...' : '创建'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
