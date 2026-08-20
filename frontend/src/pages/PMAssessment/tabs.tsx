import {
  Award, Clock, FileText, Filter, Plus, RefreshCw, Star, Trophy, Zap, Eye,
} from 'lucide-react';
import { LevelBadge } from './common';
import {
  CATEGORY_COLORS, CATEGORY_LABELS, STATUS_COLORS, STATUS_LABELS,
  type AssessmentRecord, type DashboardData, type Project, type RankingItem, type Template, type User,
} from './constants';

// ---------- Tab: Records ----------
export function RecordsTab({
  projects, users, filterProject, setFilterProject, filterPm, setFilterPm,
  records, loadingRecords, onRefresh, onCreate, onViewDetail, onAutoScore,
}: {
  projects: Project[];
  users: User[];
  filterProject: string;
  setFilterProject: (value: string) => void;
  filterPm: string;
  setFilterPm: (value: string) => void;
  records: AssessmentRecord[];
  loadingRecords: boolean;
  onRefresh: () => void;
  onCreate: () => void;
  onViewDetail: (id: string) => void;
  onAutoScore: (id: string) => void;
}) {
  return (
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
        <button onClick={onRefresh} className="flex items-center gap-1.5 px-3 py-1.5 text-sm text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-700 rounded-lg transition-colors">
          <RefreshCw className="w-4 h-4" /> 刷新
        </button>
        <button
          onClick={onCreate}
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
                        onClick={() => onViewDetail(r.id)}
                        className="p-1.5 text-gray-400 hover:text-indigo-600 hover:bg-indigo-50 dark:hover:bg-indigo-900/30 rounded-lg transition-colors"
                        title="查看详情"
                      >
                        <Eye className="w-4 h-4" />
                      </button>
                      {r.status !== 'completed' && (
                        <button
                          onClick={() => onAutoScore(r.id)}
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
}

// ---------- Tab: Templates ----------
export function TemplatesTab({ templates, loadingTemplates, onRefresh, onCreateDefault }: {
  templates: Template[];
  loadingTemplates: boolean;
  onRefresh: () => void;
  onCreateDefault: () => void;
}) {
  return (
    <div className="space-y-4">
      <div className="flex items-center gap-3">
        <button onClick={onRefresh} className="flex items-center gap-1.5 px-3 py-1.5 text-sm text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-700 rounded-lg transition-colors">
          <RefreshCw className="w-4 h-4" /> 刷新
        </button>
        <button
          onClick={onCreateDefault}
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
                {(t.dimensions || [])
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
}

// ---------- Tab: Ranking ----------
export function RankingTab({ ranking, loadingRanking, onRefresh }: {
  ranking: RankingItem[];
  loadingRanking: boolean;
  onRefresh: () => void;
}) {
  return (
    <div className="space-y-4">
      <div className="flex items-center gap-3">
        <button onClick={onRefresh} className="flex items-center gap-1.5 px-3 py-1.5 text-sm text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-700 rounded-lg transition-colors">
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
}

// ---------- Tab: Dashboard ----------
export function DashboardTab({ dashboard, onRefresh }: {
  dashboard: DashboardData | null;
  onRefresh: () => void;
}) {
  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <button onClick={onRefresh} className="flex items-center gap-1.5 px-3 py-1.5 text-sm text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-700 rounded-lg transition-colors">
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
                  {dashboard.status_counts?.[key as keyof typeof dashboard.status_counts] || 0}
                </div>
                <div className="text-sm text-gray-500 dark:text-gray-400 mt-1">{label}</div>
              </div>
            ))}
          </div>

          {/* Level distribution */}
          {dashboard.level_distribution && dashboard.level_distribution.length > 0 && (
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
          {dashboard.recent_records && dashboard.recent_records.length > 0 && (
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
}
