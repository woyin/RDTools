import { useEffect, useState, useCallback } from 'react';
import {
  AlertTriangle, CheckCircle2, Clock, HelpCircle, Plus, RefreshCw, Search,
  type LucideIcon,
} from 'lucide-react';
import { projectsApi } from '../../api/client';
import api from '../../api/client';
import {
  EMPTY_ACTION_FORM, EMPTY_CREATE_FORM,
  type ActionForm, type CreateForm, type FiveWhysAnalysis, type FiveWhysSummary,
} from './constants';
import { AnalysisList } from './list';
import { AnalysisDetail } from './detail';
import { CreateAnalysisModal, AddActionModal } from './modals';

interface AiSuggestion {
  level: number;
  suggestion: string;
}

interface Project {
  id: string;
  name: string;
}

export default function FiveWhys() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState('');
  const [analyses, setAnalyses] = useState<FiveWhysAnalysis[]>([]);
  const [summary, setSummary] = useState<FiveWhysSummary | null>(null);
  const [loading, setLoading] = useState(false);
  const [selectedAnalysis, setSelectedAnalysis] = useState<string | number | null>(null);
  const [detailData, setDetailData] = useState<FiveWhysAnalysis | null>(null);

  const [showCreateForm, setShowCreateForm] = useState(false);
  const [createForm, setCreateForm] = useState<CreateForm>(EMPTY_CREATE_FORM);
  const [creating, setCreating] = useState(false);

  const [editingWhy, setEditingWhy] = useState<string | number | null>(null);
  const [whyAnswer, setWhyAnswer] = useState('');
  const [whyQuestion, setWhyQuestion] = useState('');

  const [aiSuggestion, setAiSuggestion] = useState<AiSuggestion | null>(null);
  const [aiLoading, setAiLoading] = useState(false);

  const [showActionForm, setShowActionForm] = useState(false);
  const [actionForm, setActionForm] = useState<ActionForm>(EMPTY_ACTION_FORM);

  const loadProjects = useCallback(async () => {
    try {
      const res = await projectsApi.list();
      setProjects(res.data || []);
      if (res.data?.length) setSelectedProjectId((current) => current || res.data[0].id);
    } catch { /* empty */ }
  }, []);

  const loadAnalyses = useCallback(async () => {
    if (!selectedProjectId) return;
    setLoading(true);
    try {
      const res = await api.get(`/five-whys/projects/${selectedProjectId}/analyses`);
      setAnalyses(res.data || []);
    } catch {
      setAnalyses([]);
    } finally {
      setLoading(false);
    }
  }, [selectedProjectId]);

  const loadSummary = useCallback(async () => {
    if (!selectedProjectId) return;
    try {
      const res = await api.get(`/five-whys/projects/${selectedProjectId}/summary`);
      setSummary(res.data);
    } catch { /* empty */ }
  }, [selectedProjectId]);

  useEffect(() => { loadProjects(); }, [loadProjects]);
  useEffect(() => { if (selectedProjectId) { loadAnalyses(); loadSummary(); } }, [selectedProjectId, loadAnalyses, loadSummary]);

  const handleCreate = async () => {
    if (!createForm.title || !createForm.problem_statement) return;
    setCreating(true);
    try {
      await api.post('/five-whys/analyses', { ...createForm, project_id: selectedProjectId });
      setShowCreateForm(false);
      setCreateForm(EMPTY_CREATE_FORM);
      loadAnalyses();
      loadSummary();
    } catch (err) { alert('创建失败: ' + (err as Error).message); }
    setCreating(false);
  };

  const handleViewDetail = async (id: string | number) => {
    try {
      const res = await api.get(`/five-whys/analyses/${id}`);
      setDetailData(res.data);
      setSelectedAnalysis(id);
    } catch { /* empty */ }
  };

  const handleAddWhyStep = async (analysisId: string | number) => {
    const level = (detailData?.why_chain?.length || 0) + 1;
    const question = `为什么会${detailData?.problem_statement?.substring(0, 30) || '发生此问题'}？`;
    try {
      await api.post(`/five-whys/analyses/${analysisId}/whys`, {
        level, question, answer: '', is_root_cause: false,
      });
      handleViewDetail(analysisId);
    } catch (err) { alert('添加失败: ' + (err as Error).message); }
  };

  const handleUpdateWhyStep = async (analysisId: string | number, stepId: string | number) => {
    try {
      await api.put(`/five-whys/analyses/${analysisId}/whys/${stepId}`, {
        question: whyQuestion, answer: whyAnswer,
      });
      setEditingWhy(null);
      handleViewDetail(analysisId);
    } catch { /* empty */ }
  };

  const handleMarkRootCause = async (analysisId: string | number, stepId: string | number, isRoot: boolean) => {
    try {
      await api.put(`/five-whys/analyses/${analysisId}/whys/${stepId}`, { is_root_cause: !isRoot });
      if (!isRoot) {
        const step = detailData?.why_chain?.find(s => s.id === stepId);
        await api.put(`/five-whys/analyses/${analysisId}`, {
          root_cause_summary: step?.answer || '',
          status: 'completed',
        });
      }
      handleViewDetail(analysisId);
      loadAnalyses();
    } catch { /* empty */ }
  };

  const handleAISuggest = async (analysisId: string | number) => {
    setAiLoading(true);
    try {
      const res = await api.post(`/five-whys/analyses/${analysisId}/ai-suggest`);
      setAiSuggestion(res.data);
    } catch { setAiSuggestion(null); }
    setAiLoading(false);
  };

  const handleAddAction = async (analysisId: string | number | undefined) => {
    if (!actionForm.title || analysisId === undefined) return;
    try {
      await api.post(`/five-whys/analyses/${analysisId}/actions`, actionForm);
      setShowActionForm(false);
      setActionForm(EMPTY_ACTION_FORM);
      handleViewDetail(analysisId);
    } catch { /* empty */ }
  };

  const handleUpdateAction = async (analysisId: string | number, actionId: string | number, status: string) => {
    try {
      await api.put(`/five-whys/analyses/${analysisId}/actions/${actionId}`, { status });
      handleViewDetail(analysisId);
    } catch { /* empty */ }
  };

  const handleDeleteAnalysis = async (id: string | number) => {
    if (!confirm('确定删除此分析？')) return;
    try { await api.delete(`/five-whys/analyses/${id}`); setSelectedAnalysis(null); setDetailData(null); loadAnalyses(); loadSummary(); } catch { /* empty */ }
  };

  return (
    <div className="space-y-4">
      <HeaderControls
        projects={projects}
        selectedProjectId={selectedProjectId}
        onSelectProject={setSelectedProjectId}
        onCreate={() => setShowCreateForm(true)}
        onRefresh={() => { loadAnalyses(); loadSummary(); }}
      />

      <SummaryCards summary={summary} />

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <AnalysisList
          analyses={analyses}
          loading={loading}
          selectedAnalysis={selectedAnalysis}
          onSelect={handleViewDetail}
        />
        <AnalysisDetail
          detailData={detailData}
          aiSuggestion={aiSuggestion}
          aiLoading={aiLoading}
          editingWhy={editingWhy}
          setEditingWhy={setEditingWhy}
          whyQuestion={whyQuestion}
          setWhyQuestion={setWhyQuestion}
          whyAnswer={whyAnswer}
          setWhyAnswer={setWhyAnswer}
          onDelete={handleDeleteAnalysis}
          onAISuggest={handleAISuggest}
          onAddWhyStep={handleAddWhyStep}
          onUpdateWhyStep={handleUpdateWhyStep}
          onMarkRootCause={handleMarkRootCause}
          onUpdateAction={handleUpdateAction}
          onOpenActionForm={() => setShowActionForm(true)}
          onCloseSuggestion={() => setAiSuggestion(null)}
        />
      </div>

      {showCreateForm && (
        <CreateAnalysisModal
          createForm={createForm}
          setCreateForm={setCreateForm}
          creating={creating}
          onClose={() => setShowCreateForm(false)}
          onCreate={handleCreate}
        />
      )}

      {showActionForm && (
        <AddActionModal
          actionForm={actionForm}
          setActionForm={setActionForm}
          onClose={() => setShowActionForm(false)}
          onAdd={() => handleAddAction(detailData?.id)}
        />
      )}
    </div>
  );
}

function HeaderControls({ projects, selectedProjectId, onSelectProject, onCreate, onRefresh }: {
  projects: Project[];
  selectedProjectId: string;
  onSelectProject: (id: string) => void;
  onCreate: () => void;
  onRefresh: () => void;
}) {
  return (
    <div className="flex items-center justify-between">
      <div className="flex items-center gap-2">
        <HelpCircle className="w-6 h-6 text-indigo-600" />
        <h1 className="text-xl font-semibold text-gray-800 dark:text-gray-100">五问法</h1>
        <span className="text-xs text-gray-500 dark:text-gray-400">根因分析工具</span>
      </div>
      <div className="flex items-center gap-2">
        <select value={selectedProjectId} onChange={e => onSelectProject(e.target.value)} className="border border-gray-300 dark:border-gray-600 rounded-lg px-3 py-1.5 text-sm bg-white dark:bg-gray-800 dark:text-gray-200">
          <option value="">选择项目</option>
          {projects.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
        <button onClick={onCreate} className="flex items-center gap-1.5 px-3 py-1.5 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700">
          <Plus className="w-4 h-4" /> 新建分析
        </button>
        <button onClick={onRefresh} className="p-1.5 text-gray-500 hover:bg-gray-100 dark:hover:bg-gray-700 rounded"><RefreshCw className="w-4 h-4" /></button>
      </div>
    </div>
  );
}

function SummaryCards({ summary }: { summary: FiveWhysSummary | null }) {
  if (!summary) return null;

  const cards: { label: string; value: number; icon: LucideIcon; color: string }[] = [
    { label: '总分析数', value: summary.total_analyses, icon: Search, color: 'text-blue-600 bg-blue-50' },
    { label: '进行中', value: summary.by_status?.in_progress || 0, icon: Clock, color: 'text-amber-600 bg-amber-50' },
    { label: '已完成', value: summary.by_status?.completed || 0, icon: CheckCircle2, color: 'text-emerald-600 bg-emerald-50' },
    { label: '待办措施', value: summary.open_actions || 0, icon: AlertTriangle, color: 'text-red-600 bg-red-50' },
  ];

  return (
    <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
      {cards.map(m => (
        <div key={m.label} className="bg-white dark:bg-gray-800 rounded-xl border border-gray-200 dark:border-gray-700 p-3">
          <div className={`inline-flex p-1.5 rounded-lg ${m.color} mb-1`}><m.icon className="w-4 h-4" /></div>
          <div className="text-xl font-bold text-gray-800 dark:text-gray-100">{m.value}</div>
          <div className="text-xs text-gray-500 dark:text-gray-400">{m.label}</div>
        </div>
      ))}
    </div>
  );
}
