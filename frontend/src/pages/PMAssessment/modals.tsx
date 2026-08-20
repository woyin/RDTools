import { Edit3, X } from 'lucide-react';
import { LevelBadge, ScoreBar } from './common';
import {
  CATEGORY_COLORS, CATEGORY_LABELS,
  type AssessmentRecord, type DimensionScore, type ManualScoreModalData, type NewRecord, type Project, type Template, type User,
} from './constants';

// ---------- Detail Modal ----------
export function RecordDetailModal({ record, onClose, onManualScore }: {
  record: AssessmentRecord | null;
  onClose: () => void;
  onManualScore: (recordId: string, ds: DimensionScore) => void;
}) {
  if (!record) return null;
  const r = record;

  // Group dimensions by category
  const grouped: Record<string, DimensionScore[]> = {};
  (r.dimension_scores || []).forEach((ds) => {
    const cat = ds.dimension_category || 'other';
    if (!grouped[cat]) grouped[cat] = [];
    grouped[cat].push(ds);
  });

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" onClick={onClose}>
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
            <button onClick={onClose} className="p-1.5 text-gray-400 hover:text-gray-600 dark:hover:text-gray-200 rounded-lg hover:bg-gray-100 dark:hover:bg-gray-700">
              <X className="w-5 h-5" />
            </button>
          </div>
        </div>
        <div className="p-6 space-y-6">
          {Object.entries(grouped).map(([category, scores]) => (
            <div key={category}>
              <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-200 mb-3 flex items-center gap-2">
                <span className={`px-2 py-0.5 rounded text-xs font-medium ${CATEGORY_COLORS[category as keyof typeof CATEGORY_COLORS] || 'bg-gray-100 text-gray-600'}`}>
                  {CATEGORY_LABELS[category as keyof typeof CATEGORY_LABELS] || category}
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
                          onClick={() => onManualScore(r.id, ds)}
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
}

// ---------- Create Record Modal ----------
export function CreateRecordModal({
  templates, projects, users, newRecord, setNewRecord, creating, onClose, onSubmit,
}: {
  templates: Template[];
  projects: Project[];
  users: User[];
  newRecord: NewRecord;
  setNewRecord: (record: NewRecord) => void;
  creating: boolean;
  onClose: () => void;
  onSubmit: () => void;
}) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" onClick={onClose}>
      <div className="bg-white dark:bg-gray-800 rounded-2xl max-w-lg w-full shadow-xl p-6" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between mb-5">
          <h2 className="text-lg font-semibold text-gray-800 dark:text-gray-100">新建考核记录</h2>
          <button onClick={onClose} className="p-1.5 text-gray-400 hover:text-gray-600 dark:hover:text-gray-200 rounded-lg hover:bg-gray-100 dark:hover:bg-gray-700">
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
            onClick={onClose}
            className="px-4 py-2 text-sm text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-700 rounded-lg transition-colors"
          >
            取消
          </button>
          <button
            onClick={onSubmit}
            disabled={creating}
            className="px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 transition-colors disabled:opacity-50"
          >
            {creating ? '创建中...' : '创建'}
          </button>
        </div>
      </div>
    </div>
  );
}

// ---------- Manual Score Modal ----------
export function ManualScoreModal({
  modal, score, comment, setScore, setComment, saving, onClose, onSave,
}: {
  modal: ManualScoreModalData | null;
  score: number;
  comment: string;
  setScore: (value: number) => void;
  setComment: (value: string) => void;
  saving: boolean;
  onClose: () => void;
  onSave: () => void;
}) {
  if (!modal) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" onClick={onClose}>
      <div className="bg-white dark:bg-gray-800 rounded-2xl max-w-md w-full shadow-xl p-6" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between mb-5">
          <h2 className="text-lg font-semibold text-gray-800 dark:text-gray-100">手动评分</h2>
          <button onClick={onClose} className="p-1.5 text-gray-400 hover:text-gray-600 dark:hover:text-gray-200 rounded-lg hover:bg-gray-100 dark:hover:bg-gray-700">
            <X className="w-5 h-5" />
          </button>
        </div>
        <div className="space-y-4">
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">维度</label>
            <div className="text-sm text-gray-800 dark:text-gray-200">{modal.dimensionName}</div>
          </div>
          {modal.currentAutoScore != null && (
            <div className="text-sm text-blue-600 dark:text-blue-400">自动评分: {modal.currentAutoScore.toFixed(1)}</div>
          )}
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">手动评分 (0-100)</label>
            <input
              type="number"
              min="0"
              max="100"
              step="0.1"
              value={score}
              onChange={(e) => setScore(parseFloat(e.target.value) || 0)}
              className="w-full border border-gray-300 dark:border-gray-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-gray-800 dark:text-gray-200"
            />
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">备注</label>
            <textarea
              value={comment}
              onChange={(e) => setComment(e.target.value)}
              rows={3}
              className="w-full border border-gray-300 dark:border-gray-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-gray-800 dark:text-gray-200"
            />
          </div>
        </div>
        <div className="flex justify-end gap-3 mt-6">
          <button
            onClick={onClose}
            className="px-4 py-2 text-sm text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-700 rounded-lg transition-colors"
          >
            取消
          </button>
          <button
            onClick={onSave}
            disabled={saving}
            className="px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 transition-colors disabled:opacity-50"
          >
            {saving ? '保存中...' : '保存'}
          </button>
        </div>
      </div>
    </div>
  );
}
