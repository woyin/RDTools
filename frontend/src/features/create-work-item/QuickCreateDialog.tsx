import { useEffect, useRef, useState, type FormEvent } from 'react';
import { X } from 'lucide-react';
import { componentsApi, intakeDraftsApi, projectsApi, sprintsApi, teamsApi, workItemsApi } from '../../api/client';
import DuplicateWarning from '../../components/DuplicateWarning';
import RequirementProvenance, { editedProvenance, type Provenance } from '../../components/RequirementProvenance';
import { describeApiError } from '../../lib/apiError';

type Project = { id: string; key: string; name: string };
type UserOption = { id: string; username: string; full_name?: string | null; is_active?: boolean };
type ParentOption = { id: string; key?: string | null; title: string; type: string };
type SprintOption = { id: string; name: string; status: string };
type ComponentOption = { id: string; name: string };
type IntakeDraft = {
  id: string;
  revision: number;
  payload: Record<string, unknown>;
};
type DraftCard = IntakeDraft & {
  selected: boolean;
  title: string;
  description: string;
  type: string;
  priority: string;
  labels: string[];
  componentIds: string[];
};

export type CreatedWorkItem = { id: string; key?: string | null; title: string };

type Props = {
  isOpen: boolean;
  initialProjectId: string;
  onClose: () => void;
  onCreated: (item: CreatedWorkItem, keepOpen: boolean, warning?: string) => void;
};

const workItemTypes = [
  ['epic', '史诗'], ['story', '故事'], ['task', '任务'], ['subtask', '子任务'],
  ['bug', '缺陷'], ['requirement', '需求'], ['change', '变更'],
];
const priorities = [['critical', '紧急'], ['high', '高'], ['medium', '中'], ['low', '低']];

function apiError(error: unknown, fallback: string): string {
  // R6-F01: AI failures arrive as a top-level {code, message} body, so the
  // shared helper surfaces the explicit code instead of a generic message.
  return describeApiError(error, fallback);
}

/** Create an item directly or adopt a user-reviewed batch of drafts. */
export default function QuickCreateDialog({ isOpen, initialProjectId, onClose, onCreated }: Props) {
  const [projects, setProjects] = useState<Project[]>([]);
  const [projectId, setProjectId] = useState(initialProjectId);
  const [projectLoading, setProjectLoading] = useState(false);
  const [projectError, setProjectError] = useState('');
  const [owners, setOwners] = useState<UserOption[]>([]);
  const [parents, setParents] = useState<ParentOption[]>([]);
  const [sprints, setSprints] = useState<SprintOption[]>([]);
  const [components, setComponents] = useState<ComponentOption[]>([]);
  const [optionWarning, setOptionWarning] = useState('');
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [type, setType] = useState('task');
  const [priority, setPriority] = useState('medium');
  const [ownerId, setOwnerId] = useState('');
  const [parentId, setParentId] = useState('');
  const [sprintId, setSprintId] = useState('');
  const [labels, setLabels] = useState('');
  const [continueCreating, setContinueCreating] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');
  const [aiEnabled, setAiEnabled] = useState(false);
  const [aiMode, setAiMode] = useState(false);
  const [aiSource, setAiSource] = useState('');
  const [aiGenerating, setAiGenerating] = useState(false);
  const [aiDrafts, setAiDrafts] = useState<DraftCard[]>([]);
  const titleRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (!isOpen) return;
    let active = true;
    setProjectLoading(true);
    setProjectError('');
    projectsApi.list().then((response) => {
      if (!active) return;
      const available = (response.data || []) as Project[];
      setProjects(available);
      const preferred = initialProjectId || localStorage.getItem('selectedProjectId') || '';
      const selected = available.find((project) => project.id === preferred) || available[0];
      setProjectId(selected?.id || '');
      setAiMode(false);
      setAiDrafts([]);
      setAiSource('');
      if (!selected) setProjectError('当前账号没有可用项目');
    }).catch((reason: unknown) => {
      if (active) setProjectError(apiError(reason, '项目列表加载失败'));
    }).finally(() => { if (active) setProjectLoading(false); });
    return () => { active = false; };
  }, [isOpen, initialProjectId]);

  useEffect(() => {
    if (!isOpen || !projectId || typeof projectsApi.aiFeatures !== 'function') {
      setAiEnabled(false);
      return;
    }
    let active = true;
    projectsApi.aiFeatures(projectId).then((response) => {
      if (!active) return;
      const features = (response.data as { features?: { id: string; enabled: boolean }[] }).features || [];
      setAiEnabled(features.some((feature) => feature.id === 'requirement.create' && feature.enabled));
    }).catch(() => { if (active) setAiEnabled(false); });
    return () => { active = false; };
  }, [isOpen, projectId]);

  useEffect(() => {
    if (!isOpen || !projectId) return;
    let active = true;
    setOwners([]);
    setParents([]);
    setSprints([]);
    setComponents([]);
    setOptionWarning('');
    setOwnerId('');
    setParentId('');
    setSprintId('');
    Promise.allSettled([
      teamsApi.listUsers(projectId),
      workItemsApi.list({ project_id: projectId, limit: 200 }),
      sprintsApi.list(projectId),
      componentsApi.list(projectId),
    ]).then(([usersResult, itemsResult, sprintsResult, componentsResult]) => {
      if (!active) return;
      const warnings: string[] = [];
      if (usersResult.status === 'fulfilled') {
        setOwners((usersResult.value.data || []) as UserOption[]);
      } else warnings.push('负责人');
      if (itemsResult.status === 'fulfilled') {
        setParents((itemsResult.value.data || []) as ParentOption[]);
      } else warnings.push('父级事项');
      if (sprintsResult.status === 'fulfilled') {
        setSprints(((sprintsResult.value.data || []) as SprintOption[]).filter((sprint) =>
          sprint.status === 'planning' || sprint.status === 'active'));
      } else warnings.push('迭代');
      if (componentsResult.status === 'fulfilled') {
        setComponents((componentsResult.value.data || []) as ComponentOption[]);
      } else {
        setComponents([]);
        warnings.push('组件');
      }
      if (warnings.length) setOptionWarning(`${warnings.join('、')}选项加载失败；可以先创建事项，再重试关联。`);
    });
    return () => { active = false; };
  }, [isOpen, projectId]);

  useEffect(() => {
    if (!isOpen) return;
    const timer = window.setTimeout(() => titleRef.current?.focus(), 0);
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !submitting) onClose();
    };
    document.addEventListener('keydown', onKeyDown);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [isOpen, onClose, submitting]);

  /** Save each selected review, then adopt the reviewed revisions in one batch. */
  const submitAIDrafts = async () => {
    const selected = aiDrafts.filter((draft) => draft.selected);
    if (!selected.length) {
      setError('请先勾选至少一条草稿。');
      return;
    }
    setSubmitting(true);
    setError('');
    try {
      const adoptedDrafts = [];
      for (const draft of selected) {
        const reviewed = await intakeDraftsApi.review(draft.id, {
          expected_revision: draft.revision,
          title: draft.title.trim(),
          description: draft.description,
          type: draft.type,
          priority: draft.priority,
          intent_summary: String(draft.payload.intent_summary || draft.description),
          acceptance_criteria: String(draft.payload.acceptance_criteria || ''),
          clarification_questions: Array.isArray(draft.payload.clarification_questions) ? draft.payload.clarification_questions : [],
          scope: Array.isArray(draft.payload.scope) ? draft.payload.scope : [],
          non_goals: Array.isArray(draft.payload.non_goals) ? draft.payload.non_goals : [],
          edge_cases: Array.isArray(draft.payload.edge_cases) ? draft.payload.edge_cases : [],
          executable_specs: Array.isArray(draft.payload.executable_specs) ? draft.payload.executable_specs : [],
          labels: draft.labels,
          parent_id: parentId || null,
          owner_id: ownerId || null,
          component_ids: draft.componentIds,
        });
        adoptedDrafts.push({
          draft_id: draft.id,
          expected_revision: (reviewed.data as IntakeDraft).revision,
          operation_id: crypto.randomUUID(),
        });
      }
      const result = await intakeDraftsApi.adoptBatch({ items: adoptedDrafts });
      const created = (result.data || []) as CreatedWorkItem[];
      const keepOpen = continueCreating;
      onCreated(
        { id: created[0]?.id || '', key: undefined, title: `已原子创建 ${created.length} 条事项` },
        keepOpen,
      );
      if (keepOpen) {
        setAiDrafts([]);
        setAiSource('');
        setParentId('');
        setOwnerId('');
      }
    } catch (reason) {
      setError(apiError(reason, '批量创建失败；没有创建部分事项，草稿内容仍可重试。'));
    } finally {
      setSubmitting(false);
    }
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (submitting || !projectId) return;
    if (aiMode) {
      return submitAIDrafts();
    }
    if (!title.trim()) return;
    if (type === 'subtask' && !parentId) {
      setError('创建子任务前，请先选择父级事项');
      return;
    }
    setSubmitting(true);
    setError('');
    try {
      const response = await workItemsApi.create({
        project_id: projectId,
        title: title.trim(),
        description: description.trim() || null,
        type,
        priority,
        owner_id: ownerId || null,
        parent_id: parentId || null,
        labels: labels.split(',').map((label) => label.trim()).filter(Boolean),
      });
      const created = response.data as CreatedWorkItem;
      let warning: string | undefined;
      if (sprintId) {
        try {
          await sprintsApi.addItem(sprintId, { work_item_id: created.id });
        } catch (reason) {
          warning = `事项 ${created.key || created.title} 已创建，但加入迭代失败：${apiError(reason, '请在 Backlog 中重试')}`;
        }
      }
      const keepOpen = continueCreating;
      onCreated(created, keepOpen, warning);
      if (keepOpen) {
        setTitle('');
        setDescription('');
        setParentId('');
        setSprintId('');
        setLabels('');
      }
    } catch (reason) {
      setError(apiError(reason, '创建失败，内容已保留，请检查后重试'));
    } finally {
      setSubmitting(false);
    }
  };

  const generateAIDrafts = async () => {
    if (!projectId || !aiSource.trim() || aiGenerating) return;
    setAiGenerating(true);
    setError('');
    try {
      const response = await intakeDraftsApi.generateBatch({ project_id: projectId, raw_text: aiSource.trim() });
      const drafts = (response.data || []) as IntakeDraft[];
      const componentOptions = components;
      setAiDrafts(drafts.map((draft) => ({
        ...draft,
        selected: true,
        title: String(draft.payload.title || ''),
        description: String(draft.payload.description || ''),
        type: String(draft.payload.type || 'task'),
        priority: String(draft.payload.priority || 'medium'),
        labels: Array.isArray(draft.payload.labels) ? draft.payload.labels.map(String) : [],
        componentIds: componentOptions
          .filter((component) => Array.isArray(draft.payload.component_suggestions)
            && draft.payload.component_suggestions.some((suggestion) =>
              String(suggestion).toLocaleLowerCase() === component.name.toLocaleLowerCase()
              || String(suggestion) === component.id))
          .map((component) => component.id),
      })));
    } catch (reason) {
      setError(apiError(reason, 'AI 草稿生成失败；原始文本已保留，请重试。'));
    } finally {
      setAiGenerating(false);
    }
  };

  if (!isOpen) return null;

  return (
    <div className="fixed inset-0 z-[60] flex items-start justify-center overflow-y-auto bg-black/40 px-4 py-12" onMouseDown={(event) => {
      if (event.target === event.currentTarget && !submitting) onClose();
    }}>
      <section role="dialog" aria-modal="true" aria-labelledby="quick-create-title" className="w-full max-w-2xl rounded-xl bg-white dark:bg-gray-800 shadow-2xl dark:bg-gray-850">
        <header className="flex items-center justify-between border-b border-gray-200 px-6 py-4 dark:border-gray-700">
          <div>
            <h2 id="quick-create-title" className="text-lg font-semibold text-gray-900 dark:text-gray-100">快速创建事项</h2>
            <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">创建后可在详情、Backlog 和时间线中继续管理。</p>
          </div>
          <button type="button" aria-label="关闭创建对话框" onClick={onClose} disabled={submitting} className="rounded p-2 text-gray-500 dark:text-gray-400 hover:bg-gray-100 disabled:opacity-50">
            <X className="h-4 w-4" />
          </button>
        </header>
        <form onSubmit={submit} className="space-y-4 px-6 py-5">
          {projectError && <p role="alert" className="rounded border border-red-200 bg-red-50 p-3 text-sm text-red-700">{projectError}</p>}
          {error && <p role="alert" className="rounded border border-red-200 bg-red-50 p-3 text-sm text-red-700">{error}</p>}
          {optionWarning && <p role="status" className="rounded border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800">{optionWarning}</p>}
          <label className="block text-sm font-medium text-gray-700 dark:text-gray-200">
            项目
            <select aria-label="项目" value={projectId} onChange={(event) => setProjectId(event.target.value)} disabled={projectLoading || !projects.length} className="mt-1 w-full rounded-lg border border-gray-300 dark:border-gray-600 bg-white px-3 py-2 dark:bg-gray-800">
              <option value="">选择项目</option>
              {projects.map((project) => <option key={project.id} value={project.id}>{project.key} · {project.name}</option>)}
            </select>
          </label>
          {aiEnabled && <button type="button" onClick={() => { setAiMode((value) => !value); setError(''); }} className="rounded-lg border border-indigo-200 px-3 py-2 text-sm font-medium text-indigo-700 dark:text-indigo-300 hover:bg-indigo-50 dark:hover:bg-indigo-950">{aiMode ? '返回普通创建' : 'AI 填写'}</button>}
          {aiMode ? (
            <div className="space-y-4">
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-200">
                需求文本或会议记录
                <textarea aria-label="AI 需求文本" value={aiSource} onChange={(event) => setAiSource(event.target.value)} rows={5} maxLength={50000} placeholder="粘贴原始需求或会议记录。AI 只会生成草稿，确认后才会创建事项。" className="mt-1 w-full resize-y rounded-lg border border-gray-300 dark:border-gray-600 px-3 py-2 dark:bg-gray-800" />
              </label>
              <button type="button" disabled={aiGenerating || !aiSource.trim()} onClick={() => void generateAIDrafts()} className="rounded-lg border border-indigo-300 px-4 py-2 text-sm font-medium text-indigo-700 dark:text-indigo-300 disabled:opacity-50">{aiGenerating ? '正在生成草稿…' : '生成可审阅草稿'}</button>
              {aiDrafts.length > 0 && <div className="space-y-3" aria-label="AI 事项草稿预览">
                <p className="text-sm text-gray-600 dark:text-gray-300">已生成 {aiDrafts.length} 条草稿。编辑并勾选要创建的事项；确认前不会写入正式事项。</p>
                {aiDrafts.map((draft, index) => (
                  <article key={draft.id} className="rounded-lg border border-gray-200 dark:border-gray-700 p-4">
                    <label className="flex items-center gap-2 text-sm font-medium text-gray-800 dark:text-gray-100">
                      <input aria-label={`选择草稿 ${index + 1}`} type="checkbox" checked={draft.selected} onChange={(event) => setAiDrafts((current) => current.map((item) => item.id === draft.id ? { ...item, selected: event.target.checked } : item))} />
                      创建此事项
                    </label>
                    <label className="mt-3 block text-sm text-gray-700 dark:text-gray-200">标题<input aria-label={`草稿 ${index + 1} 标题`} value={draft.title} onChange={(event) => setAiDrafts((current) => current.map((item) => item.id === draft.id ? { ...item, title: event.target.value } : item))} className="mt-1 w-full rounded border border-gray-300 dark:border-gray-600 px-3 py-2" /></label>
                    <div className="mt-3 grid grid-cols-2 gap-3">
                      <label className="text-sm text-gray-700 dark:text-gray-200">类型<select aria-label={`草稿 ${index + 1} 类型`} value={draft.type} onChange={(event) => setAiDrafts((current) => current.map((item) => item.id === draft.id ? { ...item, type: event.target.value } : item))} className="mt-1 w-full rounded border border-gray-300 dark:border-gray-600 p-2">{workItemTypes.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
                      <label className="text-sm text-gray-700 dark:text-gray-200">优先级<select aria-label={`草稿 ${index + 1} 优先级`} value={draft.priority} onChange={(event) => setAiDrafts((current) => current.map((item) => item.id === draft.id ? { ...item, priority: event.target.value } : item))} className="mt-1 w-full rounded border border-gray-300 dark:border-gray-600 p-2">{priorities.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
                    </div>
                    <label className="mt-3 block text-sm text-gray-700 dark:text-gray-200">描述<textarea aria-label={`草稿 ${index + 1} 描述`} value={draft.description} onChange={(event) => setAiDrafts((current) => current.map((item) => item.id === draft.id ? { ...item, description: event.target.value } : item))} rows={3} className="mt-1 w-full rounded border border-gray-300 dark:border-gray-600 px-3 py-2" /></label>
                    <label className="mt-3 block text-sm text-gray-700 dark:text-gray-200">标签<input aria-label={`草稿 ${index + 1} 标签`} value={draft.labels.join(', ')} onChange={(event) => setAiDrafts((current) => current.map((item) => item.id === draft.id ? { ...item, labels: event.target.value.split(',').map((label) => label.trim()).filter(Boolean) } : item))} className="mt-1 w-full rounded border border-gray-300 dark:border-gray-600 px-3 py-2" /></label>
                    <RequirementProvenance value={(draft.title !== draft.payload.title || draft.description !== draft.payload.description) ? editedProvenance(draft.payload.provenance as Provenance | undefined) : draft.payload.provenance} />
                    {typeof draft.payload.acceptance_criteria === 'string' && draft.payload.acceptance_criteria && <p className="mt-2 text-sm text-gray-600 dark:text-gray-300">验收标准：{draft.payload.acceptance_criteria}</p>}
                    {typeof draft.payload.reason === 'string' && draft.payload.reason && <p className="mt-2 text-xs text-gray-500 dark:text-gray-400">建议理由：{draft.payload.reason}</p>}
                    {typeof draft.payload.parent_suggestion === 'string' && draft.payload.parent_suggestion && <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">建议父级：{draft.payload.parent_suggestion}</p>}
                    {Array.isArray(draft.payload.component_suggestions) && draft.payload.component_suggestions.length > 0 && <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">建议组件：{draft.payload.component_suggestions.map(String).join('、')}</p>}
                    {components.length > 0 && <fieldset className="mt-3">
                      <legend className="text-sm text-gray-700 dark:text-gray-200">关联组件</legend>
                      <div className="mt-1 flex flex-wrap gap-3">
                        {components.map((component) => <label key={component.id} className="flex items-center gap-1 text-sm text-gray-600 dark:text-gray-300">
                          <input
                            type="checkbox"
                            aria-label={`草稿 ${index + 1} 组件 ${component.name}`}
                            checked={draft.componentIds.includes(component.id)}
                            onChange={(event) => setAiDrafts((current) => current.map((item) => item.id === draft.id
                              ? { ...item, componentIds: event.target.checked
                                ? [...item.componentIds, component.id]
                                : item.componentIds.filter((id) => id !== component.id) }
                              : item))}
                          />
                          {component.name}
                        </label>)}
                      </div>
                    </fieldset>}
                  </article>
                ))}
              </div>}
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200">负责人<select aria-label="AI 事项负责人" value={ownerId} onChange={(event) => setOwnerId(event.target.value)} className="mt-1 w-full rounded-lg border border-gray-300 dark:border-gray-600 bg-white px-3 py-2 dark:bg-gray-800"><option value="">未分配</option>{owners.map((owner) => <option key={owner.id} value={owner.id}>{owner.full_name || owner.username}</option>)}</select></label>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-200">父级事项<select aria-label="AI 事项父级" value={parentId} onChange={(event) => setParentId(event.target.value)} className="mt-1 w-full rounded-lg border border-gray-300 dark:border-gray-600 bg-white px-3 py-2 dark:bg-gray-800"><option value="">无</option>{parents.map((parent) => <option key={parent.id} value={parent.id}>{parent.key ? `${parent.key} · ` : ''}{parent.title}（{parent.type}）</option>)}</select></label>
              </div>
            </div>
          ) : (
            <>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-200">
              类型
              <select aria-label="类型" value={type} onChange={(event) => setType(event.target.value)} className="mt-1 w-full rounded-lg border border-gray-300 dark:border-gray-600 bg-white px-3 py-2 dark:bg-gray-800">
                {workItemTypes.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
            </label>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-200">
              优先级
              <select aria-label="优先级" value={priority} onChange={(event) => setPriority(event.target.value)} className="mt-1 w-full rounded-lg border border-gray-300 dark:border-gray-600 bg-white px-3 py-2 dark:bg-gray-800">
                {priorities.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
            </label>
          </div>
          <label className="block text-sm font-medium text-gray-700 dark:text-gray-200">
            标题
            <input ref={titleRef} aria-label="标题" value={title} onChange={(event) => setTitle(event.target.value)} maxLength={500} required className="mt-1 w-full rounded-lg border border-gray-300 dark:border-gray-600 px-3 py-2 dark:bg-gray-800" />
          </label>
          <label className="block text-sm font-medium text-gray-700 dark:text-gray-200">
            描述
            <textarea aria-label="描述" value={description} onChange={(event) => setDescription(event.target.value)} rows={4} className="mt-1 w-full resize-y rounded-lg border border-gray-300 dark:border-gray-600 px-3 py-2 dark:bg-gray-800" />
          </label>
          <DuplicateWarning title={title} description={description} projectId={projectId} />
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-200">
              负责人
              <select aria-label="负责人" value={ownerId} onChange={(event) => setOwnerId(event.target.value)} className="mt-1 w-full rounded-lg border border-gray-300 dark:border-gray-600 bg-white px-3 py-2 dark:bg-gray-800">
                <option value="">未分配</option>
                {owners.map((owner) => <option key={owner.id} value={owner.id}>{owner.full_name || owner.username}</option>)}
              </select>
            </label>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-200">
              父级事项
              <select aria-label="父级事项" value={parentId} onChange={(event) => setParentId(event.target.value)} className="mt-1 w-full rounded-lg border border-gray-300 dark:border-gray-600 bg-white px-3 py-2 dark:bg-gray-800">
                <option value="">无</option>
                {parents.map((parent) => <option key={parent.id} value={parent.id}>{parent.key ? `${parent.key} · ` : ''}{parent.title}（{parent.type}）</option>)}
              </select>
            </label>
          </div>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-200">
              迭代
              <select aria-label="迭代" value={sprintId} onChange={(event) => setSprintId(event.target.value)} className="mt-1 w-full rounded-lg border border-gray-300 dark:border-gray-600 bg-white px-3 py-2 dark:bg-gray-800">
                <option value="">暂不加入</option>
                {sprints.map((sprint) => <option key={sprint.id} value={sprint.id}>{sprint.name}{sprint.status === 'active' ? '（进行中）' : ''}</option>)}
              </select>
            </label>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-200">
              标签
              <input aria-label="标签" value={labels} onChange={(event) => setLabels(event.target.value)} placeholder="用逗号分隔" className="mt-1 w-full rounded-lg border border-gray-300 dark:border-gray-600 px-3 py-2 dark:bg-gray-800" />
            </label>
          </div>
            </>
          )}
          <label className="flex items-center gap-2 text-sm text-gray-600 dark:text-gray-300">
            <input type="checkbox" checked={continueCreating} onChange={(event) => setContinueCreating(event.target.checked)} />
            继续创建
          </label>
          <footer className="flex justify-end gap-3 border-t border-gray-100 pt-4 dark:border-gray-700">
            <button type="button" onClick={onClose} disabled={submitting} className="rounded-lg px-4 py-2 text-sm text-gray-600 dark:text-gray-300 hover:bg-gray-100 disabled:opacity-50">取消</button>
            <button type="submit" disabled={submitting || projectLoading || !projectId || (aiMode ? !aiDrafts.some((draft) => draft.selected) : !title.trim())} className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50">
              {submitting ? '创建中…' : aiMode ? `确认创建 ${aiDrafts.filter((draft) => draft.selected).length} 条事项` : '创建事项'}
            </button>
          </footer>
        </form>
      </section>
    </div>
  );
}
