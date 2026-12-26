import { useCallback, useEffect, useRef, useState } from 'react';
import { CheckCircle2, Layers3, ListChecks, RefreshCw, Sparkles } from 'lucide-react';
import ActionDialog from '../../components/ActionDialog';
import { projectsApi } from '../../api/client';
import { describeApiError } from '../../lib/apiError';

export type StarterTemplate = {
  id: string;
  name: string;
  description: string;
  items: string[];
};

type StarterTemplatesData = { eligible: boolean; templates: StarterTemplate[] };
type StarterApplyResult = { template_id: string; applied: boolean };

function normalizeTemplates(data: unknown): StarterTemplatesData | null {
  if (!data || typeof data !== 'object') return null;
  const record = data as { eligible?: unknown; templates?: unknown };
  if (typeof record.eligible !== 'boolean' || !Array.isArray(record.templates)) return null;
  const templates = record.templates.flatMap((entry) => {
    if (!entry || typeof entry !== 'object') return [];
    const template = entry as { id?: unknown; name?: unknown; description?: unknown; items?: unknown };
    if (typeof template.id !== 'string') return [];
    return [{
      id: template.id,
      name: typeof template.name === 'string' ? template.name : template.id,
      description: typeof template.description === 'string' ? template.description : '',
      items: Array.isArray(template.items)
        ? template.items.filter((item): item is string => typeof item === 'string')
        : [],
    }];
  });
  return { eligible: record.eligible, templates };
}

function normalizeResult(data: unknown, fallback: StarterApplyResult): StarterApplyResult {
  if (!data || typeof data !== 'object') return fallback;
  const record = data as { template_id?: unknown; applied?: unknown };
  return {
    template_id: typeof record.template_id === 'string' ? record.template_id : fallback.template_id,
    applied: typeof record.applied === 'boolean' ? record.applied : fallback.applied,
  };
}

/** UX02 项目内研发流程模板初始化：仅空白项目可见，先预览再明确确认，一次写入。 */
export default function StarterTemplatesCard({ projectId }: { projectId: string }) {
  const [data, setData] = useState<StarterTemplatesData | null>(null);
  const [loading, setLoading] = useState(false);
  const [selectedId, setSelectedId] = useState('');
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [applying, setApplying] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState<StarterApplyResult | null>(null);
  const mounted = useRef(true);
  const request = useRef(0);

  const load = useCallback(async () => {
    if (!projectId) return;
    const current = ++request.current;
    setLoading(true);
    try {
      const res = await projectsApi.starterTemplates(projectId);
      if (!mounted.current || current !== request.current) return;
      const next = normalizeTemplates(res?.data);
      setData(next);
      setSelectedId((selected) => (
        next?.templates.some((template) => template.id === selected) ? selected : ''
      ));
      setError('');
    } catch {
      if (!mounted.current || current !== request.current) return;
      // Existing projects and users without access keep the overview untouched.
      setData(null);
    } finally {
      if (mounted.current && current === request.current) setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    mounted.current = true;
    setData(null);
    setSelectedId('');
    setResult(null);
    setError('');
    setConfirmOpen(false);
    void load();
    return () => {
      mounted.current = false;
    };
  }, [load]);

  const selected = data?.templates.find((template) => template.id === selectedId) ?? null;

  const apply = async () => {
    if (!selected || applying) return;
    setApplying(true);
    setError('');
    let outcome: StarterApplyResult = { template_id: selected.id, applied: true };
    try {
      const res = await projectsApi.applyStarterTemplate(projectId, { template_id: selected.id });
      if (!mounted.current) return;
      outcome = normalizeResult(res?.data, outcome);
    } catch (err) {
      if (!mounted.current) return;
      setConfirmOpen(false);
      setApplying(false);
      // Keep the chosen template and preview so the admin can retry or adjust.
      setError('初始化失败：' + describeApiError(err, '请稍后重试'));
      return;
    }
    if (!mounted.current) return;
    setConfirmOpen(false);
    setResult(outcome);
    try {
      const refreshed = await projectsApi.starterTemplates(projectId);
      if (!mounted.current) return;
      const next = normalizeTemplates(refreshed?.data);
      setData(next && next.eligible && next.templates.length > 0 ? next : null);
    } catch {
      if (mounted.current) setData(null);
    } finally {
      if (mounted.current) setApplying(false);
    }
  };

  if (result) {
    return (
      <section
        data-testid="starter-result"
        role="status"
        className="rounded-xl border border-emerald-100 bg-emerald-50 p-5 shadow-sm"
      >
        <div className="flex items-start gap-3">
          <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0 text-emerald-600" />
          <div>
            <h2 className="font-semibold text-gray-800">
              {result.applied ? '研发流程初始化完成' : '研发流程已初始化'}
            </h2>
            <p className="mt-1 text-sm text-gray-600">
              {result.applied
                ? '已按所选模板写入工作流状态、看板列、流程阶段与角色权限。'
                : '该模板此前已应用，本次未重复写入。'}
            </p>
          </div>
        </div>
      </section>
    );
  }

  if (!data || !data.eligible || data.templates.length === 0) return null;

  return (
    <section
      data-testid="starter-templates"
      aria-labelledby="starter-templates-title"
      className="rounded-xl border border-gray-100 bg-white p-5 shadow-sm"
    >
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <div className="flex items-center gap-2">
            <Layers3 className="h-4 w-4 text-indigo-500" />
            <h2 id="starter-templates-title" className="font-semibold text-gray-800">研发流程模板</h2>
          </div>
          <p className="mt-1 text-sm text-gray-500">
            选择一个研发流程模板，一次完成状态、看板列、流程阶段与权限初始化
          </p>
        </div>
        <button
          type="button"
          onClick={() => void load()}
          disabled={loading || applying}
          data-testid="starter-refresh"
          className="inline-flex shrink-0 items-center justify-center gap-1.5 self-start rounded-lg border border-gray-200 px-3 py-1.5 text-sm text-gray-600 hover:bg-gray-50 disabled:opacity-50"
        >
          <RefreshCw className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`} />
          {loading ? '加载中…' : '刷新'}
        </button>
      </div>
      {error ? (
        <div role="alert" data-testid="starter-error" className="mt-4 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">
          {error}
        </div>
      ) : null}
      <div role="radiogroup" aria-label="选择研发流程模板" className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2">
        {data.templates.map((template) => {
          const selectedTemplate = template.id === selectedId;
          return (
            <button
              key={template.id}
              type="button"
              role="radio"
              aria-checked={selectedTemplate}
              data-testid={`starter-template-${template.id}`}
              onClick={() => {
                setSelectedId(template.id);
                setError('');
              }}
              className={`rounded-lg border p-4 text-left transition-colors ${selectedTemplate ? 'border-indigo-500 bg-indigo-50 ring-1 ring-indigo-500' : 'border-gray-200 hover:border-indigo-300 hover:bg-gray-50'}`}
            >
              <div className="flex items-start justify-between gap-2">
                <span className="font-medium text-gray-800">{template.name}</span>
                {selectedTemplate ? <CheckCircle2 className="h-4 w-4 shrink-0 text-indigo-600" /> : null}
              </div>
              {template.description ? <p className="mt-1 text-xs text-gray-500">{template.description}</p> : null}
              {template.items.length > 0 ? (
                <p className="mt-2 text-xs text-gray-400">包含 {template.items.length} 项初始化内容</p>
              ) : null}
            </button>
          );
        })}
      </div>
      {selected ? (
        <div data-testid="starter-preview" className="mt-4 rounded-lg border border-gray-100 bg-gray-50 p-4">
          <div className="flex items-center gap-2">
            <ListChecks className="h-4 w-4 text-indigo-500" />
            <h3 className="text-sm font-semibold text-gray-800">预览：{selected.name}</h3>
          </div>
          {selected.items.length > 0 ? (
            <ul className="mt-2 space-y-1 text-sm text-gray-700">
              {selected.items.map((item, index) => (
                <li key={item + index} className="flex items-start gap-2">
                  <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-indigo-400" aria-hidden="true" />
                  <span>{item}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-2 text-sm text-gray-400">模板未提供预览条目，确认后将按模板初始化项目</p>
          )}
          <div className="mt-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <p className="text-xs text-gray-500">仅空白项目可初始化，确认后一次写入且不可更换模板</p>
            <button
              type="button"
              onClick={() => setConfirmOpen(true)}
              disabled={applying}
              data-testid="starter-apply"
              className="inline-flex items-center justify-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              <Sparkles className="h-4 w-4" />
              初始化研发流程
            </button>
          </div>
        </div>
      ) : (
        <p className="mt-4 text-sm text-gray-400">请选择模板查看初始化内容预览</p>
      )}
      <ActionDialog
        open={confirmOpen}
        title="确认初始化研发流程？"
        description={selected
          ? `将使用模板「${selected.name}」初始化当前项目，操作完成后不可更换或重复初始化。`
          : ''}
        confirmLabel="确认初始化"
        busyLabel="初始化中…"
        busy={applying}
        tone="primary"
        onConfirm={() => void apply()}
        onCancel={() => { if (!applying) setConfirmOpen(false); }}
      >
        {selected && selected.items.length > 0 ? (
          <ul className="list-disc space-y-1 pl-5 text-sm">
            {selected.items.map((item, index) => <li key={item + index}>{item}</li>)}
          </ul>
        ) : null}
      </ActionDialog>
    </section>
  );
}
