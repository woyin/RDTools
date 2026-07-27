import { useEffect, useState, useCallback } from 'react';
import {
  AlertTriangle, Bot, CheckCircle2, ChevronDown, ChevronRight,
  Clock, Edit3, Eye, Filter, HelpCircle, Lightbulb,
  Plus, RefreshCw, Search, Target, Trash2, Users, X, Save, Sparkles,
} from 'lucide-react';
import { projectsApi } from '../api/client';
import api from '../api/client';

const CATEGORY_LABELS = {
  human: '人为因素', process: '流程问题', technology: '技术问题',
  resource: '资源不足', communication: '沟通问题', environment: '环境问题', other: '其他',
};
const CATEGORY_COLORS = {
  human: 'bg-amber-100 text-amber-700', process: 'bg-blue-100 text-blue-700',
  technology: 'bg-purple-100 text-purple-700', resource: 'bg-orange-100 text-orange-700',
  communication: 'bg-pink-100 text-pink-700', environment: 'bg-teal-100 text-teal-700',
  other: 'bg-gray-100 text-gray-600',
};
const STATUS_LABELS = { draft: '草稿', in_progress: '进行中', completed: '已完成', verified: '已验证' };
const STATUS_COLORS = { draft: 'bg-gray-100 text-gray-700', in_progress: 'bg-blue-100 text-blue-700', completed: 'bg-emerald-100 text-emerald-700', verified: 'bg-indigo-100 text-indigo-700' };
const ACTION_STATUS = { pending: '待办', in_progress: '进行中', done: '已完成', cancelled: '已取消' };
const WHY_COLORS = ['#3b82f6', '#8b5cf6', '#ec4899', '#f59e0b', '#ef4444', '#6366f1'];

export default function FiveWhys() {
  const [projects, setProjects] = useState([]);
  const [selectedProjectId, setSelectedProjectId] = useState('');
  const [analyses, setAnalyses] = useState([]);
  const [summary, setSummary] = useState(null);
  const [loading, setLoading] = useState(false);
  const [selectedAnalysis, setSelectedAnalysis] = useState(null);
  const [detailData, setDetailData] = useState(null);

  // Create form
  const [showCreateForm, setShowCreateForm] = useState(false);
  const [createForm, setCreateForm] = useState({
    title: '', problem_statement: '', description: '', occurrence_context: '',
  });
  const [creating, setCreating] = useState(false);

  // Why step editing
  const [editingWhy, setEditingWhy] = useState(null);
  const [whyAnswer, setWhyAnswer] = useState('');
  const [whyQuestion, setWhyQuestion] = useState('');

  // AI suggestion
  const [aiSuggestion, setAiSuggestion] = useState(null);
  const [aiLoading, setAiLoading] = useState(false);

  // Action form
  const [showActionForm, setShowActionForm] = useState(false);
  const [actionForm, setActionForm] = useState({ title: '', description: '', priority: 'medium', due_date: '' });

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
      setCreateForm({ title: '', problem_statement: '', description: '', occurrence_context: '' });
      loadAnalyses();
      loadSummary();
    } catch (err) { alert('创建失败: ' + err.message); }
    setCreating(false);
  };

  const handleViewDetail = async (id) => {
    try {
      const res = await api.get(`/five-whys/analyses/${id}`);
      setDetailData(res.data);
      setSelectedAnalysis(id);
    } catch { /* empty */ }
  };

  const handleAddWhyStep = async (analysisId) => {
    const level = (detailData?.why_chain?.length || 0) + 1;
    const question = `为什么会${detailData?.problem_statement?.substring(0, 30) || '发生此问题'}？`;
    try {
      await api.post(`/five-whys/analyses/${analysisId}/whys`, {
        level, question, answer: '', is_root_cause: false,
      });
      handleViewDetail(analysisId);
    } catch (err) { alert('添加失败: ' + err.message); }
  };

  const handleUpdateWhyStep = async (analysisId, stepId) => {
    try {
      await api.put(`/five-whys/analyses/${analysisId}/whys/${stepId}`, {
        question: whyQuestion, answer: whyAnswer,
      });
      setEditingWhy(null);
      handleViewDetail(analysisId);
    } catch { /* empty */ }
  };

  const handleMarkRootCause = async (analysisId, stepId, isRoot) => {
    try {
      await api.put(`/five-whys/analyses/${analysisId}/whys/${stepId}`, { is_root_cause: !isRoot });
      // Also update analysis root cause summary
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

  const handleAISuggest = async (analysisId) => {
    setAiLoading(true);
    try {
      const res = await api.post(`/five-whys/analyses/${analysisId}/ai-suggest`);
      setAiSuggestion(res.data);
    } catch { setAiSuggestion(null); }
    setAiLoading(false);
  };

  const handleAddAction = async (analysisId) => {
    if (!actionForm.title) return;
    try {
      await api.post(`/five-whys/analyses/${analysisId}/actions`, actionForm);
      setShowActionForm(false);
      setActionForm({ title: '', description: '', priority: 'medium', due_date: '' });
      handleViewDetail(analysisId);
    } catch { /* empty */ }
  };

  const handleUpdateAction = async (analysisId, actionId, status) => {
    try {
      await api.put(`/five-whys/analyses/${analysisId}/actions/${actionId}`, { status });
      handleViewDetail(analysisId);
    } catch { /* empty */ }
  };

  const handleDeleteAnalysis = async (id) => {
    if (!confirm('确定删除此分析？')) return;
    try { await api.delete(`/five-whys/analyses/${id}`); setSelectedAnalysis(null); setDetailData(null); loadAnalyses(); loadSummary(); } catch { /* empty */ }
  };

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <HelpCircle className="w-6 h-6 text-indigo-600" />
          <h1 className="text-xl font-semibold text-gray-800 dark:text-gray-100">五问法</h1>
          <span className="text-xs text-gray-500 dark:text-gray-400">根因分析工具</span>
        </div>
        <div className="flex items-center gap-2">
          <select value={selectedProjectId} onChange={e => setSelectedProjectId(e.target.value)} className="border border-gray-300 dark:border-gray-600 rounded-lg px-3 py-1.5 text-sm bg-white dark:bg-gray-800 dark:text-gray-200">
            <option value="">选择项目</option>
            {projects.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
          <button onClick={() => setShowCreateForm(true)} className="flex items-center gap-1.5 px-3 py-1.5 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700">
            <Plus className="w-4 h-4" /> 新建分析
          </button>
          <button onClick={() => { loadAnalyses(); loadSummary(); }} className="p-1.5 text-gray-500 hover:bg-gray-100 dark:hover:bg-gray-700 rounded"><RefreshCw className="w-4 h-4" /></button>
        </div>
      </div>

      {/* Summary cards */}
      {summary && (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
          {[
            { label: '总分析数', value: summary.total_analyses, icon: Search, color: 'text-blue-600 bg-blue-50' },
            { label: '进行中', value: summary.by_status?.in_progress || 0, icon: Clock, color: 'text-amber-600 bg-amber-50' },
            { label: '已完成', value: summary.by_status?.completed || 0, icon: CheckCircle2, color: 'text-emerald-600 bg-emerald-50' },
            { label: '待办措施', value: summary.open_actions || 0, icon: AlertTriangle, color: 'text-red-600 bg-red-50' },
          ].map(m => (
            <div key={m.label} className="bg-white dark:bg-gray-800 rounded-xl border border-gray-200 dark:border-gray-700 p-3">
              <div className={`inline-flex p-1.5 rounded-lg ${m.color} mb-1`}><m.icon className="w-4 h-4" /></div>
              <div className="text-xl font-bold text-gray-800 dark:text-gray-100">{m.value}</div>
              <div className="text-xs text-gray-500 dark:text-gray-400">{m.label}</div>
            </div>
          ))}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        {/* Analysis list */}
        <div className="lg:col-span-1 space-y-2">
          <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-200">分析列表</h3>
          {loading ? <div className="text-center py-8 text-gray-500">加载中...</div> : analyses.length === 0 ? (
            <div className="text-center py-8 text-gray-500 text-sm">暂无分析记录</div>
          ) : analyses.map(a => (
            <div key={a.id} onClick={() => handleViewDetail(a.id)} className={`p-3 rounded-lg border cursor-pointer transition-all ${selectedAnalysis === a.id ? 'border-indigo-300 bg-indigo-50 dark:bg-indigo-900/20 ring-2 ring-indigo-100' : 'border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 hover:border-gray-300'}`}>
              <div className="flex items-start justify-between">
                <div className="flex-1 min-w-0">
                  <h4 className="text-sm font-medium text-gray-800 dark:text-gray-200 truncate">{a.title}</h4>
                  <p className="text-xs text-gray-500 dark:text-gray-400 mt-0.5 line-clamp-1">{a.problem_statement}</p>
                </div>
                <span className={`ml-2 text-xs px-2 py-0.5 rounded-full shrink-0 ${STATUS_COLORS[a.status] || 'bg-gray-100 text-gray-600'}`}>{STATUS_LABELS[a.status] || a.status}</span>
              </div>
              <div className="flex items-center gap-2 mt-2 text-xs text-gray-400">
                <span>{a.why_chain?.length || 0} 层</span>
                <span>·</span>
                <span>{a.actions?.length || 0} 措施</span>
                {a.root_cause_category && <><span>·</span><span className={`px-1.5 py-0.5 rounded ${CATEGORY_COLORS[a.root_cause_category] || ''}`}>{CATEGORY_LABELS[a.root_cause_category]}</span></>}
              </div>
            </div>
          ))}
        </div>

        {/* Detail view */}
        <div className="lg:col-span-2">
          {!detailData ? (
            <div className="text-center py-12 text-gray-500 bg-white dark:bg-gray-800 rounded-xl border border-gray-200 dark:border-gray-700">
              <HelpCircle className="w-12 h-12 mx-auto mb-3 opacity-40" />
              <p>选择一个分析查看详情</p>
            </div>
          ) : (
            <div className="bg-white dark:bg-gray-800 rounded-xl border border-gray-200 dark:border-gray-700 p-5 space-y-6">
              {/* Header */}
              <div className="flex items-start justify-between">
                <div>
                  <h2 className="text-lg font-semibold text-gray-800 dark:text-gray-100">{detailData.title}</h2>
                  <span className={`inline-flex items-center px-2 py-0.5 rounded-full text-xs mt-1 ${STATUS_COLORS[detailData.status] || ''}`}>{STATUS_LABELS[detailData.status] || detailData.status}</span>
                </div>
                <button onClick={() => handleDeleteAnalysis(detailData.id)} className="p-1.5 text-gray-400 hover:text-red-600 rounded"><Trash2 className="w-4 h-4" /></button>
              </div>

              {/* Problem statement */}
              <div className="bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg p-4">
                <h3 className="text-sm font-semibold text-red-800 dark:text-red-300 mb-1 flex items-center gap-1.5"><AlertTriangle className="w-4 h-4" />问题描述</h3>
                <p className="text-sm text-red-700 dark:text-red-200">{detailData.problem_statement}</p>
                {detailData.occurrence_context && <p className="text-xs text-red-600 dark:text-red-300 mt-2">情境: {detailData.occurrence_context}</p>}
              </div>

              {/* Why Chain */}
              <div>
                <div className="flex items-center justify-between mb-3">
                  <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-200">为什么链</h3>
                  <div className="flex gap-2">
                    <button onClick={() => handleAISuggest(detailData.id)} disabled={aiLoading} className="flex items-center gap-1 px-2.5 py-1 text-xs bg-purple-100 text-purple-700 rounded-lg hover:bg-purple-200 disabled:opacity-50">
                      <Sparkles className="w-3.5 h-3.5" /> {aiLoading ? '思考中...' : 'AI建议'}
                    </button>
                    <button onClick={() => handleAddWhyStep(detailData.id)} className="flex items-center gap-1 px-2.5 py-1 text-xs bg-indigo-600 text-white rounded-lg hover:bg-indigo-700">
                      <Plus className="w-3.5 h-3.5" /> 添加层级
                    </button>
                  </div>
                </div>

                {aiSuggestion && (
                  <div className="mb-3 bg-purple-50 dark:bg-purple-900/20 border border-purple-200 dark:border-purple-800 rounded-lg p-3 flex items-start gap-2">
                    <Bot className="w-5 h-5 text-purple-600 shrink-0 mt-0.5" />
                    <div>
                      <p className="text-sm text-purple-800 dark:text-purple-200 font-medium">AI建议第{aiSuggestion.level}问:</p>
                      <p className="text-sm text-purple-700 dark:text-purple-300">{aiSuggestion.suggestion}</p>
                    </div>
                    <button onClick={() => setAiSuggestion(null)} className="text-purple-400 hover:text-purple-600 shrink-0"><X className="w-4 h-4" /></button>
                  </div>
                )}

                <div className="space-y-2">
                  {detailData.why_chain?.map((step, idx) => (
                    <div key={step.id} className={`relative flex gap-3 ${step.is_root_cause ? '' : ''}`}>
                      {/* Connector line */}
                      <div className="flex flex-col items-center">
                        <div className={`w-8 h-8 rounded-full flex items-center justify-center text-white font-bold text-sm shrink-0 ${step.is_root_cause ? 'bg-red-500 ring-2 ring-red-300' : ''}`} style={{ backgroundColor: step.is_root_cause ? undefined : WHY_COLORS[idx % WHY_COLORS.length] }}>
                          {step.level}
                        </div>
                        {idx < detailData.why_chain.length - 1 && <div className="w-0.5 flex-1 bg-gray-300 dark:bg-gray-600 my-1" />}
                      </div>
                      {/* Content */}
                      <div className={`flex-1 pb-3 ${step.is_root_cause ? 'bg-red-50 dark:bg-red-900/10 border border-red-200 dark:border-red-800' : 'bg-gray-50 dark:bg-gray-900 border border-gray-200 dark:border-gray-700'} rounded-lg p-3`}>
                        {editingWhy === step.id ? (
                          <div className="space-y-2">
                            <input value={whyQuestion} onChange={e => setWhyQuestion(e.target.value)} className="w-full border border-gray-300 dark:border-gray-600 rounded px-2 py-1 text-sm bg-white dark:bg-gray-800 dark:text-gray-200" placeholder="为什么...？" />
                            <textarea value={whyAnswer} onChange={e => setWhyAnswer(e.target.value)} rows={2} className="w-full border border-gray-300 dark:border-gray-600 rounded px-2 py-1 text-sm bg-white dark:bg-gray-800 dark:text-gray-200" placeholder="因为..." />
                            <div className="flex gap-2">
                              <button onClick={() => handleUpdateWhyStep(detailData.id, step.id)} className="flex items-center gap-1 px-2 py-1 text-xs bg-indigo-600 text-white rounded"><Save className="w-3 h-3" /> 保存</button>
                              <button onClick={() => setEditingWhy(null)} className="px-2 py-1 text-xs text-gray-600 dark:text-gray-300 rounded">取消</button>
                            </div>
                          </div>
                        ) : (
                          <>
                            <div className="flex items-start justify-between">
                              <div>
                                <p className="text-sm font-medium text-gray-800 dark:text-gray-200">{step.question}</p>
                                {step.answer ? (
                                  <p className="text-sm text-gray-600 dark:text-gray-400 mt-1">{step.answer}</p>
                                ) : (
                                  <p className="text-sm text-gray-400 mt-1 italic">尚未回答</p>
                                )}
                              </div>
                              <div className="flex gap-1">
                                <button onClick={() => { setEditingWhy(step.id); setWhyQuestion(step.question); setWhyAnswer(step.answer || ''); }} className="p-1 text-gray-400 hover:text-indigo-600"><Edit3 className="w-3.5 h-3.5" /></button>
                                <button onClick={() => handleMarkRootCause(detailData.id, step.id, step.is_root_cause)} className={`p-1 rounded ${step.is_root_cause ? 'text-red-600 bg-red-100' : 'text-gray-400 hover:text-red-600'}`} title="标记为根因">
                                  <Target className="w-3.5 h-3.5" />
                                </button>
                              </div>
                            </div>
                            {step.evidence && <p className="text-xs text-gray-500 mt-1">证据: {step.evidence}</p>}
                            {step.ai_suggested && <span className="text-xs text-purple-500 mt-1 inline-block">🤖 AI建议</span>}
                            {step.is_root_cause && <div className="mt-2 flex items-center gap-1 text-xs text-red-700 dark:text-red-400 font-medium"><Target className="w-3.5 h-3.5" /> 根本原因</div>}
                          </>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              </div>

              {/* Root Cause Summary */}
              {detailData.root_cause_summary && (
                <div className="bg-amber-50 dark:bg-amber-900/20 border border-amber-200 dark:border-amber-800 rounded-lg p-4">
                  <h3 className="text-sm font-semibold text-amber-800 dark:text-amber-300 mb-1 flex items-center gap-1.5"><Lightbulb className="w-4 h-4" />根本原因</h3>
                  <p className="text-sm text-amber-700 dark:text-amber-200">{detailData.root_cause_summary}</p>
                  {detailData.root_cause_category && (
                    <span className={`inline-flex items-center mt-2 px-2 py-0.5 rounded text-xs ${CATEGORY_COLORS[detailData.root_cause_category] || ''}`}>{CATEGORY_LABELS[detailData.root_cause_category]}</span>
                  )}
                </div>
              )}

              {/* Corrective Actions */}
              <div>
                <div className="flex items-center justify-between mb-3">
                  <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-200">纠正措施</h3>
                  <button onClick={() => setShowActionForm(true)} className="flex items-center gap-1 px-2.5 py-1 text-xs bg-emerald-600 text-white rounded-lg hover:bg-emerald-700">
                    <Plus className="w-3.5 h-3.5" /> 添加措施
                  </button>
                </div>
                {detailData.actions?.length > 0 ? (
                  <div className="space-y-2">
                    {detailData.actions.map(action => (
                      <div key={action.id} className="flex items-center gap-3 bg-gray-50 dark:bg-gray-900 rounded-lg p-3 border border-gray-200 dark:border-gray-700">
                        <button onClick={() => handleUpdateAction(detailData.id, action.id, action.status === 'done' ? 'pending' : 'done')} className={`shrink-0 ${action.status === 'done' ? 'text-emerald-600' : 'text-gray-400 hover:text-emerald-500'}`}>
                          <CheckCircle2 className="w-5 h-5" />
                        </button>
                        <div className="flex-1 min-w-0">
                          <p className={`text-sm ${action.status === 'done' ? 'line-through text-gray-400' : 'text-gray-800 dark:text-gray-200'}`}>{action.title}</p>
                          {action.description && <p className="text-xs text-gray-500 dark:text-gray-400 mt-0.5">{action.description}</p>}
                        </div>
                        <div className="flex items-center gap-2">
                          <span className={`text-xs px-1.5 py-0.5 rounded ${action.priority === 'high' ? 'bg-red-100 text-red-700' : action.priority === 'medium' ? 'bg-amber-100 text-amber-700' : 'bg-gray-100 text-gray-600'}`}>{action.priority}</span>
                          {action.due_date && <span className="text-xs text-gray-400">{action.due_date}</span>}
                          {action.target_why_level && <span className="text-xs text-indigo-500">→第{action.target_why_level}问</span>}
                        </div>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="text-sm text-gray-400 text-center py-4">暂无纠正措施</p>
                )}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Create Analysis Modal */}
      {showCreateForm && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" onClick={() => setShowCreateForm(false)}>
          <div className="bg-white dark:bg-gray-800 rounded-2xl max-w-lg w-full shadow-xl p-6" onClick={e => e.stopPropagation()}>
            <h2 className="text-lg font-semibold text-gray-800 dark:text-gray-100 mb-4">新建五问法分析</h2>
            <div className="space-y-3">
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">标题 *</label>
                <input value={createForm.title} onChange={e => setCreateForm({...createForm, title: e.target.value})} className="w-full border border-gray-300 dark:border-gray-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-gray-800 dark:text-gray-200" placeholder="例如: Sprint交付延迟分析" />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">问题描述 *</label>
                <textarea value={createForm.problem_statement} onChange={e => setCreateForm({...createForm, problem_statement: e.target.value})} rows={3} className="w-full border border-gray-300 dark:border-gray-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-gray-800 dark:text-gray-200" placeholder="发生了什么问题？要具体、客观地描述" />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">发生情境</label>
                <textarea value={createForm.occurrence_context} onChange={e => setCreateForm({...createForm, occurrence_context: e.target.value})} rows={2} className="w-full border border-gray-300 dark:border-gray-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-gray-800 dark:text-gray-200" placeholder="何时、何地、何种情况下发生？" />
              </div>
            </div>
            <div className="flex justify-end gap-3 mt-5">
              <button onClick={() => setShowCreateForm(false)} className="px-4 py-2 text-sm text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-700 rounded-lg">取消</button>
              <button onClick={handleCreate} disabled={creating} className="px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 disabled:opacity-50">{creating ? '创建中...' : '创建'}</button>
            </div>
          </div>
        </div>
      )}

      {/* Add Action Modal */}
      {showActionForm && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" onClick={() => setShowActionForm(false)}>
          <div className="bg-white dark:bg-gray-800 rounded-2xl max-w-md w-full shadow-xl p-6" onClick={e => e.stopPropagation()}>
            <h2 className="text-lg font-semibold text-gray-800 dark:text-gray-100 mb-4">添加纠正措施</h2>
            <div className="space-y-3">
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">措施名称 *</label>
                <input value={actionForm.title} onChange={e => setActionForm({...actionForm, title: e.target.value})} className="w-full border border-gray-300 dark:border-gray-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-gray-800 dark:text-gray-200" />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">描述</label>
                <textarea value={actionForm.description} onChange={e => setActionForm({...actionForm, description: e.target.value})} rows={2} className="w-full border border-gray-300 dark:border-gray-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-gray-800 dark:text-gray-200" />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">优先级</label>
                  <select value={actionForm.priority} onChange={e => setActionForm({...actionForm, priority: e.target.value})} className="w-full border border-gray-300 dark:border-gray-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-gray-800 dark:text-gray-200">
                    <option value="high">高</option><option value="medium">中</option><option value="low">低</option>
                  </select>
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">截止日期</label>
                  <input type="date" value={actionForm.due_date} onChange={e => setActionForm({...actionForm, due_date: e.target.value})} className="w-full border border-gray-300 dark:border-gray-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-gray-800 dark:text-gray-200" />
                </div>
              </div>
            </div>
            <div className="flex justify-end gap-3 mt-5">
              <button onClick={() => setShowActionForm(false)} className="px-4 py-2 text-sm text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-700 rounded-lg">取消</button>
              <button onClick={() => handleAddAction(detailData.id)} className="px-4 py-2 text-sm bg-emerald-600 text-white rounded-lg hover:bg-emerald-700">添加</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
