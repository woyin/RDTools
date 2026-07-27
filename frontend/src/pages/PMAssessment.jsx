import { useEffect, useState, useCallback } from 'react';
import {
  Award, BarChart3, CheckCircle2, ChevronRight, Clock, Edit3,
  FileText, Filter, Plus, RefreshCw, Search, Star, Target,
  TrendingUp, Trophy, Users, X, Zap, ShieldCheck, Eye,
} from 'lucide-react';
import { pmAssessmentApi, projectsApi, teamsApi } from '../api/client';

const CATEGORY_LABELS = {
  delivery: '交付能力',
  quality: '质量管控',
  process: '流程规范',
  team: '团队管理',
  innovation: '创新改进',
  risk_control: '风险管控',
};

const CATEGORY_COLORS = {
  delivery: 'bg-blue-100 text-blue-700',
  quality: 'bg-emerald-100 text-emerald-700',
  process: 'bg-purple-100 text-purple-700',
  team: 'bg-amber-100 text-amber-700',
  innovation: 'bg-pink-100 text-pink-700',
  risk_control: 'bg-red-100 text-red-700',
};

const LEVEL_COLORS = {
  '卓越 (S)': 'bg-amber-100 text-amber-800 border-amber-300',
  '优秀 (A)': 'bg-emerald-100 text-emerald-800 border-emerald-300',
  '良好 (B)': 'bg-blue-100 text-blue-800 border-blue-300',
  '合格 (C)': 'bg-gray-100 text-gray-700 border-gray-300',
  '待改进 (D)': 'bg-red-100 text-red-800 border-red-300',
};

const STATUS_LABELS = {
  draft: '草稿',
  in_progress: '进行中',
  completed: '已完成',
  cancelled: '已取消',
};

const STATUS_COLORS = {
  draft: 'bg-gray-100 text-gray-700',
  in_progress: 'bg-blue-100 text-blue-700',
  completed: 'bg-emerald-100 text-emerald-700',
  cancelled: 'bg-red-100 text-red-700',
};

function ScoreBar({ score, maxScore = 100, showLabel = true }) {
  const pct = Math.min(100, (score / maxScore) * 100);
  let color = 'bg-emerald-500';
  if (pct < 60) color = 'bg-red-500';
  else if (pct < 70) color = 'bg-orange-500';
  else if (pct < 80) color = 'bg-blue-500';
  else if (pct < 90) color = 'bg-indigo-500';

  return (
    <div className="flex items-center gap-2 w-full">
      <div className="flex-1 h-2.5 bg-gray-200 dark:bg-gray-700 rounded-full overflow-hidden">
        <div className={`h-full rounded-full transition-all duration-500 ${color}`} style={{ width: `${pct}%` }} />
      </div>
      {showLabel && <span className="text-sm font-medium text-gray-700 dark:text-gray-300 w-12 text-right">{score.toFixed(1)}</span>}
    </div>
  );
}

function LevelBadge({ level }) {
  const cls = LEVEL_COLORS[level] || 'bg-gray-100 text-gray-600 border-gray-200';
  return (
    <span className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-semibold border ${cls}`}>
      {level || '未评定'}
    </span>
  );
}

export default function PMAssessment() {
  const [activeTab, setActiveTab] = useState('records');
  const [projects, setProjects] = useState([]);
  const [users, setUsers] = useState([]);
  const [filterProject, setFilterProject] = useState('');
  const [filterPm, setFilterPm] = useState('');

  // Records state
  const [records, setRecords] = useState([]);
  const [loadingRecords, setLoadingRecords] = useState(false);

  // Templates state
  const [templates, setTemplates] = useState([]);
  const [loadingTemplates, setLoadingTemplates] = useState(false);

  // Ranking state
  const [ranking, setRanking] = useState([]);
  const [loadingRanking, setLoadingRanking] = useState(false);

  // Dashboard state
  const [dashboard, setDashboard] = useState(null);

  // Detail modal
  const [selectedRecord, setSelectedRecord] = useState(null);
  const [, setDetailLoading] = useState(false);

  // Create record modal
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [creating, setCreating] = useState(false);
  const [newRecord, setNewRecord] = useState({ template_id: '', project_id: '', pm_user_id: '', period_start: '', period_end: '' });

  // Manual score modal
  const [manualScoreModal, setManualScoreModal] = useState(null);
  const [manualScoreValue, setManualScoreValue] = useState(0);
  const [manualComment, setManualComment] = useState('');
  const [savingManual, setSavingManual] = useState(false);

  const loadProjects = useCallback(async () => {
    try {
      const res = await projectsApi.list();
      setProjects(res.data || []);
    } catch { /* empty */ }
  }, []);

  const loadUsers = useCallback(async (projectId) => {
    if (!projectId) { setUsers([]); return; }
    try {
      const res = await teamsApi.listUsers(projectId);
      setUsers(res.data || []);
    } catch { /* empty */ }
  }, []);

  const loadRecords = useCallback(async () => {
    setLoadingRecords(true);
    try {
      const params = {};
      if (filterProject) params.project_id = filterProject;
      if (filterPm) params.pm_user_id = filterPm;
      const res = await pmAssessmentApi.listRecords(params);
      setRecords(res.data || []);
    } catch {
      setRecords([]);
    } finally {
      setLoadingRecords(false);
    }
  }, [filterProject, filterPm]);

  const loadTemplates = useCallback(async () => {
    setLoadingTemplates(true);
    try {
      const res = await pmAssessmentApi.listTemplates();
      setTemplates(res.data || []);
    } catch {
      setTemplates([]);
    } finally {
      setLoadingTemplates(false);
    }
  }, []);

  const loadRanking = useCallback(async () => {
    setLoadingRanking(true);
    try {
      const res = await pmAssessmentApi.getRanking();
      setRanking(res.data?.rankings || []);
    } catch {
      setRanking([]);
    } finally {
      setLoadingRanking(false);
    }
  }, []);

  const loadDashboard = useCallback(async () => {
    try {
      const res = await pmAssessmentApi.getDashboard(filterProject || undefined);
      setDashboard(res.data || null);
    } catch { /* empty */ }
  }, [filterProject]);

  useEffect(() => {
    loadProjects();
  }, [loadProjects]);

  useEffect(() => {
    if (projects.length) loadUsers(filterProject || projects[0]?.id);
  }, [projects, filterProject, loadUsers]);

  useEffect(() => {
    if (activeTab === 'records') loadRecords();
    else if (activeTab === 'templates') loadTemplates();
    else if (activeTab === 'ranking') loadRanking();
    else if (activeTab === 'dashboard') loadDashboard();
  }, [activeTab, loadRecords, loadTemplates, loadRanking, loadDashboard]);

  const handleAutoScore = async (recordId) => {
    try {
      await pmAssessmentApi.autoScore(recordId, 30);
      loadRecords();
    } catch (err) {
      alert('自动评分失败: ' + (err.response?.data?.detail || err.message));
    }
  };

  const handleCreateRecord = async () => {
    if (!newRecord.template_id || !newRecord.project_id || !newRecord.pm_user_id) {
      alert('请填写必填字段');
      return;
    }
    setCreating(true);
    try {
      await pmAssessmentApi.createRecord(newRecord);
      setShowCreateModal(false);
      setNewRecord({ template_id: '', project_id: '', pm_user_id: '', period_start: '', period_end: '' });
      loadRecords();
    } catch (err) {
      alert('创建失败: ' + (err.response?.data?.detail || err.message));
    }
    setCreating(false);
  };

  const handleCreateDefaultTemplate = async () => {
    try {
      await pmAssessmentApi.createDefaultTemplate();
      loadTemplates();
    } catch (err) {
      alert('创建模板失败: ' + (err.response?.data?.detail || err.message));
    }
  };

  const handleViewDetail = async (recordId) => {
    setDetailLoading(true);
    try {
      const res = await pmAssessmentApi.getRecord(recordId);
      setSelectedRecord(res.data);
    } catch { /* empty */ }
    setDetailLoading(false);
  };

  const handleManualScore = async () => {
    if (!manualScoreModal) return;
    setSavingManual(true);
    try {
      await pmAssessmentApi.setManualScore(
        manualScoreModal.recordId,
        manualScoreModal.dimensionId,
        { manual_score: manualScoreValue, comment: manualComment },
      );
      setManualScoreModal(null);
      if (selectedRecord) handleViewDetail(selectedRecord.id);
      loadRecords();
    } catch (err) {
      alert('设置手动评分失败: ' + (err.response?.data?.detail || err.message));
    }
    setSavingManual(false);
  };

  const openManualScoreModal = (recordId, dimScore) => {
    setManualScoreModal({
      recordId,
      dimensionId: dimScore.dimension_id,
      dimensionName: dimScore.dimension_name,
      currentAutoScore: dimScore.auto_score,
    });
    setManualScoreValue(dimScore.manual_score || dimScore.auto_score || 0);
    setManualComment(dimScore.comment || '');
  };

  // ---------- Tab: Records ----------
  const renderRecords = () => (
    <div className="space-y-4">
      {/* Filters */}
      <div className="flex flex-wrap gap-3 items-center">
        <div className="flex items-center gap-2">
          <Filter className="w-4 h-4 text-gray-400" />
          <select
            value={filterProject}
            onChange={(e) => setFilterProject(e.target.value)}
            className="border border-gray-300 dark:border-gray-600 rounded-lg px-3 py-1.5 text-sm bg-white dark:bg-gray-800 dark:text-gray-200"
          >
            <option value="">全部项目</option>
            {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
        </div>
        <select
          value={filterPm}
          onChange={(e) => setFilterPm(e.target.value)}
          className="border border-gray-300 dark:border-gray-600 rounded-lg px-3 py-1.5 text-sm bg-white dark:bg-gray-800 dark:text-gray-200"
        >
          <option value="">全部项目经理</option>
          {users.map((u) => <option key={u.id} value={u.id}>{u.full_name || u.username}</option>)}
        </select>
        <button onClick={loadRecords} className="flex items-center gap-1.5 px-3 py-1.5 text-sm text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-700 rounded-lg transition-colors">
          <RefreshCw className="w-4 h-4" /> 刷新
        </button>
        <button
          onClick={() => setShowCreateModal(true)}
          className="ml-auto flex items-center gap-1.5 px-4 py-1.5 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 transition-colors"
        >
          <Plus className="w-4 h-4" /> 新建考核
        </button>
      </div>

      {loadingRecords ? (
        <div className="text-center py-12 text-gray-500 dark:text-gray-400">加载中...</div>
      ) : records.length === 0 ? (
        <div className="text-center py-12 text-gray-500 dark:text-gray-400">
          <Award className="w-12 h-12 mx-auto mb-3 opacity-40" />
          <p>暂无考核记录</p>
          <p className="text-sm mt-1">点击"新建考核"开始评估项目经理绩效</p>
        </div>
      ) : (
        <div className="bg-white dark:bg-gray-800 rounded-xl border border-gray-200 dark:border-gray-700 overflow-hidden">
          <table className="w-full text-sm">
            <thead className="bg-gray-50 dark:bg-gray-900">
              <tr>
                <th className="text-left px-4 py-3 font-medium text-gray-600 dark:text-gray-300">项目经理</th>
                <th className="text-left px-4 py-3 font-medium text-gray-600 dark:text-gray-300">项目</th>
                <th className="text-left px-4 py-3 font-medium text-gray-600 dark:text-gray-300">考核周期</th>
                <th className="text-center px-4 py-3 font-medium text-gray-600 dark:text-gray-300">综合得分</th>
                <th className="text-center px-4 py-3 font-medium text-gray-600 dark:text-gray-300">等级</th>
                <th className="text-center px-4 py-3 font-medium text-gray-600 dark:text-gray-300">状态</th>
                <th className="text-center px-4 py-3 font-medium text-gray-600 dark:text-gray-300">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
              {records.map((r) => (
                <tr key={r.id} className="hover:bg-gray-50 dark:hover:bg-gray-750 transition-colors">
                  <td className="px-4 py-3">
                    <div className="flex items-center gap-2">
                      <div className="w-8 h-8 rounded-full bg-indigo-100 dark:bg-indigo-900 flex items-center justify-center">
                        <span className="text-xs font-medium text-indigo-600 dark:text-indigo-300">
                          {(r.pm_user_name || '?').charAt(0)}
                        </span>
                      </div>
                      <span className="font-medium text-gray-800 dark:text-gray-200">{r.pm_user_name || '-'}</span>
                    </div>
                  </td>
                  <td className="px-4 py-3 text-gray-700 dark:text-gray-300">{r.project_name || '-'}</td>
                  <td className="px-4 py-3 text-gray-500 dark:text-gray-400 text-xs">
                    {r.period_start && r.period_end ? `${r.period_start} ~ ${r.period_end}` : '-'}
                  </td>
                  <td className="px-4 py-3 text-center">
                    {r.total_score != null ? (
                      <span className="text-lg font-bold text-gray-800 dark:text-gray-100">{r.total_score.toFixed(1)}</span>
                    ) : '-'}
                  </td>
                  <td className="px-4 py-3 text-center">
                    <LevelBadge level={r.level} />
                  </td>
                  <td className="px-4 py-3 text-center">
                    <span className={`inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium ${STATUS_COLORS[r.status] || 'bg-gray-100 text-gray-600'}`}>
                      {STATUS_LABELS[r.status] || r.status}
                    </span>
                  </td>
                  <td className="px-4 py-3 text-center">
                    <div className="flex items-center justify-center gap-1">
                      <button
                        onClick={() => handleViewDetail(r.id)}
                        className="p-1.5 text-gray-400 hover:text-indigo-600 hover:bg-indigo-50 dark:hover:bg-indigo-900/30 rounded-lg transition-colors"
                        title="查看详情"
                      >
                        <Eye className="w-4 h-4" />
                      </button>
                      {r.status !== 'completed' && (
                        <button
                          onClick={() => handleAutoScore(r.id)}
                          className="p-1.5 text-gray-400 hover:text-emerald-600 hover:bg-emerald-50 dark:hover:bg-emerald-900/30 rounded-lg transition-colors"
                          title="自动评分"
                        >
                          <Zap className="w-4 h-4" />
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );

  // ---------- Tab: Templates ----------
  const renderTemplates = () => (
    <div className="space-y-4">
      <div className="flex items-center gap-3">
        <button onClick={loadTemplates} className="flex items-center gap-1.5 px-3 py-1.5 text-sm text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-700 rounded-lg transition-colors">
          <RefreshCw className="w-4 h-4" /> 刷新
        </button>
        <button
          onClick={handleCreateDefaultTemplate}
          className="flex items-center gap-1.5 px-4 py-1.5 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 transition-colors"
        >
          <Star className="w-4 h-4" /> 创建标准模板
        </button>
      </div>

      {loadingTemplates ? (
        <div className="text-center py-12 text-gray-500 dark:text-gray-400">加载中...</div>
      ) : templates.length === 0 ? (
        <div className="text-center py-12 text-gray-500 dark:text-gray-400">
          <FileText className="w-12 h-12 mx-auto mb-3 opacity-40" />
          <p>暂无考核模板</p>
          <p className="text-sm mt-1">点击"创建标准模板"自动生成默认考核维度</p>
        </div>
      ) : (
        <div className="grid gap-4">
          {templates.map((t) => (
            <div key={t.id} className="bg-white dark:bg-gray-800 rounded-xl border border-gray-200 dark:border-gray-700 p-5">
              <div className="flex items-start justify-between mb-3">
                <div>
                  <h3 className="text-lg font-semibold text-gray-800 dark:text-gray-100">{t.name}</h3>
                  <p className="text-sm text-gray-500 dark:text-gray-400 mt-1">{t.description || '无描述'}</p>
                  <div className="flex items-center gap-3 mt-2">
                    <span className="text-xs text-gray-500 dark:text-gray-400">
                      <Clock className="w-3.5 h-3.5 inline mr-1" />
                      {t.period_type === 'monthly' ? '月度' : t.period_type === 'quarterly' ? '季度' : '年度'}
                    </span>
                    <span className={`text-xs px-2 py-0.5 rounded-full ${t.is_active ? 'bg-emerald-100 text-emerald-700' : 'bg-gray-100 text-gray-500'}`}>
                      {t.is_active ? '启用' : '停用'}
                    </span>
                  </div>
                </div>
                <span className="text-sm text-gray-500 dark:text-gray-400">{(t.dimensions || []).length} 个维度</span>
              </div>
              {(t.dimensions || []).length > 0 && (
                <div className="mt-3 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2">
                {t.dimensions
                    .slice()
                    .sort((a, b) => a.sort_order - b.sort_order)
                    .map((d) => (
                      <div key={d.id} className={`px-3 py-2 rounded-lg text-xs ${CATEGORY_COLORS[d.category] || 'bg-gray-100 text-gray-600'}`}>
                        <div className="font-medium">{d.name}</div>
                        <div className="opacity-70 mt-0.5">
                          {CATEGORY_LABELS[d.category] || d.category} · 权重 {d.weight}
                          {d.auto_score_rule && <span className="ml-1">⚡自动</span>}
                        </div>
                      </div>
                    ))}
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );

  // ---------- Tab: Ranking ----------
  const renderRanking = () => (
    <div className="space-y-4">
      <div className="flex items-center gap-3">
        <button onClick={loadRanking} className="flex items-center gap-1.5 px-3 py-1.5 text-sm text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-700 rounded-lg transition-colors">
          <RefreshCw className="w-4 h-4" /> 刷新
        </button>
      </div>

      {loadingRanking ? (
        <div className="text-center py-12 text-gray-500 dark:text-gray-400">加载中...</div>
      ) : ranking.length === 0 ? (
        <div className="text-center py-12 text-gray-500 dark:text-gray-400">
          <Trophy className="w-12 h-12 mx-auto mb-3 opacity-40" />
          <p>暂无排名数据</p>
          <p className="text-sm mt-1">完成考核评分后将自动生成排名</p>
        </div>
      ) : (
        <div className="bg-white dark:bg-gray-800 rounded-xl border border-gray-200 dark:border-gray-700 overflow-hidden">
          <table className="w-full text-sm">
            <thead className="bg-gray-50 dark:bg-gray-900">
              <tr>
                <th className="text-center px-4 py-3 font-medium text-gray-600 dark:text-gray-300 w-16">排名</th>
                <th className="text-left px-4 py-3 font-medium text-gray-600 dark:text-gray-300">项目经理</th>
                <th className="text-center px-4 py-3 font-medium text-gray-600 dark:text-gray-300">平均分</th>
                <th className="text-center px-4 py-3 font-medium text-gray-600 dark:text-gray-300">考核项目数</th>
                <th className="text-center px-4 py-3 font-medium text-gray-600 dark:text-gray-300">等级</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
              {ranking.map((r, idx) => (
                <tr key={r.pm_user_id} className="hover:bg-gray-50 dark:hover:bg-gray-750 transition-colors">
                  <td className="px-4 py-3 text-center">
                    {idx === 0 ? <span className="text-2xl">🥇</span> : idx === 1 ? <span className="text-2xl">🥈</span> : idx === 2 ? <span className="text-2xl">🥉</span> : <span className="text-gray-500 font-medium">{idx + 1}</span>}
                  </td>
                  <td className="px-4 py-3">
                    <div className="flex items-center gap-2">
                      <div className="w-8 h-8 rounded-full bg-indigo-100 dark:bg-indigo-900 flex items-center justify-center">
                        <span className="text-xs font-medium text-indigo-600 dark:text-indigo-300">
                          {(r.pm_user_name || '?').charAt(0)}
                        </span>
                      </div>
                      <span className="font-medium text-gray-800 dark:text-gray-200">{r.pm_user_name || '-'}</span>
                    </div>
                  </td>
                  <td className="px-4 py-3 text-center">
                    <span className="text-lg font-bold text-gray-800 dark:text-gray-100">{r.avg_score?.toFixed(1) || '-'}</span>
                  </td>
                  <td className="px-4 py-3 text-center text-gray-600 dark:text-gray-400">{r.project_count}</td>
                  <td className="px-4 py-3 text-center"><LevelBadge level={r.level} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );

  // ---------- Tab: Dashboard ----------
  const renderDashboard = () => (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <button onClick={loadDashboard} className="flex items-center gap-1.5 px-3 py-1.5 text-sm text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-700 rounded-lg transition-colors">
          <RefreshCw className="w-4 h-4" /> 刷新
        </button>
      </div>

      {!dashboard ? (
        <div className="text-center py-12 text-gray-500 dark:text-gray-400">加载中...</div>
      ) : (
        <>
          {/* Status summary */}
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
            {Object.entries(STATUS_LABELS).map(([key, label]) => (
              <div key={key} className="bg-white dark:bg-gray-800 rounded-xl border border-gray-200 dark:border-gray-700 p-4">
                <div className="text-2xl font-bold text-gray-800 dark:text-gray-100">
                  {dashboard.status_counts?.[key] || 0}
                </div>
                <div className="text-sm text-gray-500 dark:text-gray-400 mt-1">{label}</div>
              </div>
            ))}
          </div>

          {/* Level distribution */}
          {dashboard.level_distribution?.length > 0 && (
            <div className="bg-white dark:bg-gray-800 rounded-xl border border-gray-200 dark:border-gray-700 p-5">
              <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-200 mb-4">等级分布</h3>
              <div className="space-y-3">
                {dashboard.level_distribution.map((item) => (
                  <div key={item.level} className="flex items-center gap-3">
                    <span className="w-20 text-sm text-gray-600 dark:text-gray-300">{item.level || '未评定'}</span>
                    <div className="flex-1 h-6 bg-gray-100 dark:bg-gray-700 rounded-full overflow-hidden">
                      <div
                        className="h-full bg-indigo-500 rounded-full transition-all"
                        style={{ width: `${Math.min(100, (item.avg_score || 0))}%` }}
                      />
                    </div>
                    <span className="w-16 text-sm text-right text-gray-600 dark:text-gray-300">{item.avg_score?.toFixed(1) || 0} 分</span>
                    <span className="w-12 text-sm text-right text-gray-400">×{item.count}</span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Recent records */}
          {dashboard.recent_records?.length > 0 && (
            <div className="bg-white dark:bg-gray-800 rounded-xl border border-gray-200 dark:border-gray-700 p-5">
              <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-200 mb-4">最近考核记录</h3>
              <div className="space-y-2">
                {dashboard.recent_records.map((r) => (
                  <div key={r.id} className="flex items-center justify-between py-2 border-b border-gray-100 dark:border-gray-700 last:border-0">
                    <div className="flex items-center gap-3">
                      <span className="text-sm font-medium text-gray-800 dark:text-gray-200">{r.pm_user_name || '-'}</span>
                      <span className="text-xs text-gray-500 dark:text-gray-400">{r.project_name || '-'}</span>
                    </div>
                    <div className="flex items-center gap-3">
                      <span className="text-sm font-medium">{r.total_score?.toFixed(1) || '-'}</span>
                      <LevelBadge level={r.level} />
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );

  // ---------- Detail Modal ----------
  const renderDetailModal = () => {
    if (!selectedRecord) return null;
    const r = selectedRecord;

    // Group dimensions by category
    const grouped = {};
    (r.dimension_scores || []).forEach((ds) => {
      const cat = ds.dimension_category || 'other';
      if (!grouped[cat]) grouped[cat] = [];
      grouped[cat].push(ds);
    });

    return (
      <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" onClick={() => setSelectedRecord(null)}>
        <div className="bg-white dark:bg-gray-800 rounded-2xl max-w-4xl w-full max-h-[85vh] overflow-auto shadow-xl" onClick={(e) => e.stopPropagation()}>
          <div className="sticky top-0 bg-white dark:bg-gray-800 border-b border-gray-200 dark:border-gray-700 px-6 py-4 flex items-center justify-between z-10">
            <div>
              <h2 className="text-lg font-semibold text-gray-800 dark:text-gray-100">考核详情</h2>
              <p className="text-sm text-gray-500 dark:text-gray-400 mt-0.5">
                {r.pm_user_name} · {r.project_name} · {r.period_start && r.period_end ? `${r.period_start} ~ ${r.period_end}` : ''}
              </p>
            </div>
            <div className="flex items-center gap-4">
              {r.total_score != null && (
                <div className="text-center">
                  <div className="text-3xl font-bold text-indigo-600 dark:text-indigo-400">{r.total_score.toFixed(1)}</div>
                  <LevelBadge level={r.level} />
                </div>
              )}
              <button onClick={() => setSelectedRecord(null)} className="p-1.5 text-gray-400 hover:text-gray-600 dark:hover:text-gray-200 rounded-lg hover:bg-gray-100 dark:hover:bg-gray-700">
                <X className="w-5 h-5" />
              </button>
            </div>
          </div>
          <div className="p-6 space-y-6">
            {Object.entries(grouped).map(([category, scores]) => (
              <div key={category}>
                <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-200 mb-3 flex items-center gap-2">
                  <span className={`px-2 py-0.5 rounded text-xs font-medium ${CATEGORY_COLORS[category] || 'bg-gray-100 text-gray-600'}`}>
                    {CATEGORY_LABELS[category] || category}
                  </span>
                </h3>
                <div className="space-y-3">
                  {scores.map((ds) => (
                    <div key={ds.id} className="bg-gray-50 dark:bg-gray-900 rounded-lg p-4">
                      <div className="flex items-start justify-between mb-2">
                        <div>
                          <span className="text-sm font-medium text-gray-800 dark:text-gray-200">{ds.dimension_name || '-'}</span>
                          <span className="text-xs text-gray-400 ml-2">权重 {ds.weight || 1}</span>
                        </div>
                        <div className="flex items-center gap-2">
                          {ds.auto_score != null && (
                            <span className="text-xs text-blue-600 dark:text-blue-400 bg-blue-50 dark:bg-blue-900/30 px-2 py-0.5 rounded">
                              自动: {ds.auto_score.toFixed(1)}
                            </span>
                          )}
                          {ds.manual_score != null && (
                            <span className="text-xs text-emerald-600 dark:text-emerald-400 bg-emerald-50 dark:bg-emerald-900/30 px-2 py-0.5 rounded">
                              手动: {ds.manual_score.toFixed(1)}
                            </span>
                          )}
                          <button
                            onClick={() => openManualScoreModal(r.id, ds)}
                            className="p-1 text-gray-400 hover:text-indigo-600 hover:bg-indigo-50 dark:hover:bg-indigo-900/30 rounded transition-colors"
                            title="手动评分"
                          >
                            <Edit3 className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      </div>
                      <ScoreBar score={ds.score} maxScore={ds.max_score} />
                      {ds.evidence && (
                        <p className="text-xs text-gray-500 dark:text-gray-400 mt-2">{ds.evidence}</p>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
    );
  };

  // ---------- Create Record Modal ----------
  const renderCreateModal = () => {
    if (!showCreateModal) return null;
    return (
      <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" onClick={() => setShowCreateModal(false)}>
        <div className="bg-white dark:bg-gray-800 rounded-2xl max-w-lg w-full shadow-xl p-6" onClick={(e) => e.stopPropagation()}>
          <div className="flex items-center justify-between mb-5">
            <h2 className="text-lg font-semibold text-gray-800 dark:text-gray-100">新建考核记录</h2>
            <button onClick={() => setShowCreateModal(false)} className="p-1.5 text-gray-400 hover:text-gray-600 dark:hover:text-gray-200 rounded-lg hover:bg-gray-100 dark:hover:bg-gray-700">
              <X className="w-5 h-5" />
            </button>
          </div>
          <div className="space-y-4">
            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">考核模板 *</label>
              <select
                value={newRecord.template_id}
                onChange={(e) => setNewRecord({ ...newRecord, template_id: e.target.value })}
                className="w-full border border-gray-300 dark:border-gray-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-gray-800 dark:text-gray-200"
              >
                <option value="">选择模板</option>
                {templates.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
              </select>
            </div>
            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">项目 *</label>
              <select
                value={newRecord.project_id}
                onChange={(e) => setNewRecord({ ...newRecord, project_id: e.target.value })}
                className="w-full border border-gray-300 dark:border-gray-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-gray-800 dark:text-gray-200"
              >
                <option value="">选择项目</option>
                {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </select>
            </div>
            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">项目经理 *</label>
              <select
                value={newRecord.pm_user_id}
                onChange={(e) => setNewRecord({ ...newRecord, pm_user_id: e.target.value })}
                className="w-full border border-gray-300 dark:border-gray-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-gray-800 dark:text-gray-200"
              >
                <option value="">选择项目经理</option>
                {users.map((u) => <option key={u.id} value={u.id}>{u.full_name || u.username}</option>)}
              </select>
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">考核开始</label>
                <input
                  type="date"
                  value={newRecord.period_start}
                  onChange={(e) => setNewRecord({ ...newRecord, period_start: e.target.value })}
                  className="w-full border border-gray-300 dark:border-gray-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-gray-800 dark:text-gray-200"
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">考核结束</label>
                <input
                  type="date"
                  value={newRecord.period_end}
                  onChange={(e) => setNewRecord({ ...newRecord, period_end: e.target.value })}
                  className="w-full border border-gray-300 dark:border-gray-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-gray-800 dark:text-gray-200"
                />
              </div>
            </div>
          </div>
          <div className="flex justify-end gap-3 mt-6">
            <button
              onClick={() => setShowCreateModal(false)}
              className="px-4 py-2 text-sm text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-700 rounded-lg transition-colors"
            >
              取消
            </button>
            <button
              onClick={handleCreateRecord}
              disabled={creating}
              className="px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 transition-colors disabled:opacity-50"
            >
              {creating ? '创建中...' : '创建'}
            </button>
          </div>
        </div>
      </div>
    );
  };

  // ---------- Manual Score Modal ----------
  const renderManualScoreModal = () => {
    if (!manualScoreModal) return null;
    return (
      <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" onClick={() => setManualScoreModal(null)}>
        <div className="bg-white dark:bg-gray-800 rounded-2xl max-w-md w-full shadow-xl p-6" onClick={(e) => e.stopPropagation()}>
          <div className="flex items-center justify-between mb-5">
            <h2 className="text-lg font-semibold text-gray-800 dark:text-gray-100">手动评分</h2>
            <button onClick={() => setManualScoreModal(null)} className="p-1.5 text-gray-400 hover:text-gray-600 dark:hover:text-gray-200 rounded-lg hover:bg-gray-100 dark:hover:bg-gray-700">
              <X className="w-5 h-5" />
            </button>
          </div>
          <div className="space-y-4">
            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">维度</label>
              <div className="text-sm text-gray-800 dark:text-gray-200">{manualScoreModal.dimensionName}</div>
            </div>
            {manualScoreModal.currentAutoScore != null && (
              <div className="text-sm text-blue-600 dark:text-blue-400">自动评分: {manualScoreModal.currentAutoScore.toFixed(1)}</div>
            )}
            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">手动评分 (0-100)</label>
              <input
                type="number"
                min="0"
                max="100"
                step="0.1"
                value={manualScoreValue}
                onChange={(e) => setManualScoreValue(parseFloat(e.target.value) || 0)}
                className="w-full border border-gray-300 dark:border-gray-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-gray-800 dark:text-gray-200"
              />
            </div>
            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">备注</label>
              <textarea
                value={manualComment}
                onChange={(e) => setManualComment(e.target.value)}
                rows={3}
                className="w-full border border-gray-300 dark:border-gray-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-gray-800 dark:text-gray-200"
              />
            </div>
          </div>
          <div className="flex justify-end gap-3 mt-6">
            <button
              onClick={() => setManualScoreModal(null)}
              className="px-4 py-2 text-sm text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-700 rounded-lg transition-colors"
            >
              取消
            </button>
            <button
              onClick={handleManualScore}
              disabled={savingManual}
              className="px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 transition-colors disabled:opacity-50"
            >
              {savingManual ? '保存中...' : '保存'}
            </button>
          </div>
        </div>
      </div>
    );
  };

  const tabs = [
    { key: 'records', label: '考核记录', icon: FileText },
    { key: 'templates', label: '考核模板', icon: Star },
    { key: 'ranking', label: '排名', icon: Trophy },
    { key: 'dashboard', label: '总览', icon: BarChart3 },
  ];

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-2">
        <Award className="w-6 h-6 text-indigo-600 dark:text-indigo-400" />
        <h1 className="text-xl font-semibold text-gray-800 dark:text-gray-100">项目经理考核</h1>
      </div>

      {/* Tabs */}
      <div className="flex gap-1 bg-gray-100 dark:bg-gray-800 rounded-xl p-1">
        {tabs.map((tab) => (
          <button
            key={tab.key}
            onClick={() => setActiveTab(tab.key)}
            className={`flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium transition-colors ${
              activeTab === tab.key
                ? 'bg-white dark:bg-gray-700 text-indigo-600 dark:text-indigo-400 shadow-sm'
                : 'text-gray-600 dark:text-gray-400 hover:text-gray-800 dark:hover:text-gray-200'
            }`}
          >
            <tab.icon className="w-4 h-4" />
            {tab.label}
          </button>
        ))}
      </div>

      {/* Tab content */}
      {activeTab === 'records' && renderRecords()}
      {activeTab === 'templates' && renderTemplates()}
      {activeTab === 'ranking' && renderRanking()}
      {activeTab === 'dashboard' && renderDashboard()}

      {/* Modals */}
      {renderDetailModal()}
      {renderCreateModal()}
      {renderManualScoreModal()}
    </div>
  );
}
