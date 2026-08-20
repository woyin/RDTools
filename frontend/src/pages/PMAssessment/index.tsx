import { useEffect, useState, useCallback } from 'react';
import { Award, BarChart3, FileText, Star, Trophy, type LucideIcon } from 'lucide-react';
import { pmAssessmentApi, projectsApi, teamsApi } from '../../api/client';
import { RecordsTab, TemplatesTab, RankingTab, DashboardTab } from './tabs';
import { RecordDetailModal, CreateRecordModal, ManualScoreModal } from './modals';
import type {
  AssessmentRecord, DashboardData, DimensionScore, ManualScoreModalData, NewRecord, Project, RankingItem, Template, User,
} from './constants';

type TabKey = 'records' | 'templates' | 'ranking' | 'dashboard';

export default function PMAssessment() {
  const [activeTab, setActiveTab] = useState<TabKey>('records');
  const [projects, setProjects] = useState<Project[]>([]);
  const [users, setUsers] = useState<User[]>([]);
  const [filterProject, setFilterProject] = useState('');
  const [filterPm, setFilterPm] = useState('');

  // Records state
  const [records, setRecords] = useState<AssessmentRecord[]>([]);
  const [loadingRecords, setLoadingRecords] = useState(false);

  // Templates state
  const [templates, setTemplates] = useState<Template[]>([]);
  const [loadingTemplates, setLoadingTemplates] = useState(false);

  // Ranking state
  const [ranking, setRanking] = useState<RankingItem[]>([]);
  const [loadingRanking, setLoadingRanking] = useState(false);

  // Dashboard state
  const [dashboard, setDashboard] = useState<DashboardData | null>(null);

  // Detail modal
  const [selectedRecord, setSelectedRecord] = useState<AssessmentRecord | null>(null);
  const [, setDetailLoading] = useState(false);

  // Create record modal
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [creating, setCreating] = useState(false);
  const [newRecord, setNewRecord] = useState<NewRecord>({ template_id: '', project_id: '', pm_user_id: '', period_start: '', period_end: '' });

  // Manual score modal
  const [manualScoreModal, setManualScoreModal] = useState<ManualScoreModalData | null>(null);
  const [manualScoreValue, setManualScoreValue] = useState(0);
  const [manualComment, setManualComment] = useState('');
  const [savingManual, setSavingManual] = useState(false);

  const loadProjects = useCallback(async () => {
    try {
      const res = await projectsApi.list();
      setProjects(res.data || []);
    } catch { /* empty */ }
  }, []);

  const loadUsers = useCallback(async (projectId: string) => {
    if (!projectId) { setUsers([]); return; }
    try {
      const res = await teamsApi.listUsers(projectId);
      setUsers(res.data || []);
    } catch { /* empty */ }
  }, []);

  const loadRecords = useCallback(async () => {
    setLoadingRecords(true);
    try {
      const params: Record<string, unknown> = {};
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

  const handleAutoScore = async (recordId: string) => {
    try {
      await pmAssessmentApi.autoScore(recordId, 30);
      loadRecords();
    } catch (err) {
      alert('自动评分失败: ' + ((err as { response?: { data?: { detail?: unknown } } }).response?.data?.detail || (err as Error).message));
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
      alert('创建失败: ' + ((err as { response?: { data?: { detail?: unknown } } }).response?.data?.detail || (err as Error).message));
    }
    setCreating(false);
  };

  const handleCreateDefaultTemplate = async () => {
    try {
      await pmAssessmentApi.createDefaultTemplate();
      loadTemplates();
    } catch (err) {
      alert('创建模板失败: ' + ((err as { response?: { data?: { detail?: unknown } } }).response?.data?.detail || (err as Error).message));
    }
  };

  const handleViewDetail = async (recordId: string) => {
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
      alert('设置手动评分失败: ' + ((err as { response?: { data?: { detail?: unknown } } }).response?.data?.detail || (err as Error).message));
    }
    setSavingManual(false);
  };

  const openManualScoreModal = (recordId: string, dimScore: DimensionScore) => {
    setManualScoreModal({
      recordId,
      dimensionId: dimScore.dimension_id,
      dimensionName: dimScore.dimension_name,
      currentAutoScore: dimScore.auto_score,
    });
    setManualScoreValue(dimScore.manual_score || dimScore.auto_score || 0);
    setManualComment(dimScore.comment || '');
  };

  const tabs: { key: TabKey; label: string; icon: LucideIcon }[] = [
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
      {activeTab === 'records' && (
        <RecordsTab
          projects={projects}
          users={users}
          filterProject={filterProject}
          setFilterProject={setFilterProject}
          filterPm={filterPm}
          setFilterPm={setFilterPm}
          records={records}
          loadingRecords={loadingRecords}
          onRefresh={loadRecords}
          onCreate={() => setShowCreateModal(true)}
          onViewDetail={handleViewDetail}
          onAutoScore={handleAutoScore}
        />
      )}
      {activeTab === 'templates' && (
        <TemplatesTab
          templates={templates}
          loadingTemplates={loadingTemplates}
          onRefresh={loadTemplates}
          onCreateDefault={handleCreateDefaultTemplate}
        />
      )}
      {activeTab === 'ranking' && (
        <RankingTab ranking={ranking} loadingRanking={loadingRanking} onRefresh={loadRanking} />
      )}
      {activeTab === 'dashboard' && (
        <DashboardTab dashboard={dashboard} onRefresh={loadDashboard} />
      )}

      {/* Modals */}
      <RecordDetailModal
        record={selectedRecord}
        onClose={() => setSelectedRecord(null)}
        onManualScore={openManualScoreModal}
      />
      {showCreateModal && (
        <CreateRecordModal
          templates={templates}
          projects={projects}
          users={users}
          newRecord={newRecord}
          setNewRecord={setNewRecord}
          creating={creating}
          onClose={() => setShowCreateModal(false)}
          onSubmit={handleCreateRecord}
        />
      )}
      <ManualScoreModal
        modal={manualScoreModal}
        score={manualScoreValue}
        comment={manualComment}
        setScore={setManualScoreValue}
        setComment={setManualComment}
        saving={savingManual}
        onClose={() => setManualScoreModal(null)}
        onSave={handleManualScore}
      />
    </div>
  );
}
