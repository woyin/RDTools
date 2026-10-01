import { useEffect, useState, type FormEvent } from 'react';
import { Download, RefreshCw } from 'lucide-react';
import { managementReportsApi } from '../../api/client';
import type { components } from '../../api/generated/schema';

type ProjectWorkloadResponse = components['schemas']['ProjectWorkloadResponse'];

interface ManagementReport {
  project_id: string;
  date_from: string;
  date_to: string;
  as_of: string;
  visible_work_item_count: number;
  visibility_complete: boolean;
  work_hours: {
    original_estimate_hours: number;
    remaining_estimate_hours: number;
    actual_hours: number;
    unestimated_original_count: number;
    unestimated_remaining_count: number;
    unplanned_item_count: number;
    daily_actual: { logged_date: string; hours: number; log_count: number }[];
    actual_by_person: { user_id: string; user_name: string; hours: number; log_count: number }[];
  };
  workload: ProjectWorkloadResponse;
  overdue_items: { work_item_id: string; key: string | null; title: string; status: string; due_date: string | null; owner_name: string | null }[];
  blocked_items: { work_item_id: string; key: string | null; title: string; status: string; due_date: string | null; owner_name: string | null; blocker_titles: string[]; restricted_blocker_count: number }[];
  milestones: { milestone_id: string; name: string; status: string; due_date: string | null; item_count: number; completed_item_count: number; open_item_count: number }[];
  defects: { total: number; by_type: Record<string, number>; by_severity: Record<string, number>; by_resolution: Record<string, number>; by_status_category: Record<string, number>; by_priority: Record<string, number> };
  warnings: string[];
}

interface DateRange { date_from: string; date_to: string; as_of: string }

interface ProjectManagementReportsProps { projectId: string | null }

function todayLocal(): string {
  const now = new Date();
  const offset = now.getTimezoneOffset() * 60_000;
  return new Date(now.getTime() - offset).toISOString().slice(0, 10);
}

function defaultDateRange(): DateRange {
  const to = todayLocal();
  const fromDate = new Date(`${to}T00:00:00`);
  fromDate.setDate(fromDate.getDate() - 29);
  return { date_from: fromDate.toISOString().slice(0, 10), date_to: to, as_of: to };
}

function formatHours(value: number | null | undefined): string {
  return value === null || value === undefined ? '—' : `${Number(value.toFixed(2))} 小时`;
}

function GroupBreakdown({ title, values }: { title: string; values: Record<string, number> }) {
  const entries = Object.entries(values);
  return (
    <div>
      <h4 className="text-xs font-semibold text-gray-600">{title}</h4>
      {entries.length ? <ul className="mt-1 space-y-1 text-xs text-gray-600">{entries.map(([name, count]) => <li key={name} className="flex justify-between gap-3"><span>{name}</span><span>{count}</span></li>)}</ul> : <p className="mt-1 text-xs text-gray-400">暂无记录</p>}
    </div>
  );
}

function downloadCsv(content: Blob, filename: string) {
  const url = URL.createObjectURL(content);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

export default function ManagementReports({ projectId }: ProjectManagementReportsProps) {
  const [draftRange, setDraftRange] = useState<DateRange>(defaultDateRange);
  const [range, setRange] = useState<DateRange>(defaultDateRange);
  const [report, setReport] = useState<ManagementReport | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [exporting, setExporting] = useState(false);

  useEffect(() => {
    if (!projectId) {
      setReport(null);
      return undefined;
    }
    let active = true;
    setLoading(true);
    setError('');
    setReport(null);
    managementReportsApi.get(projectId, range).then((response) => {
      if (active) setReport(response.data as ManagementReport);
    }).catch((requestError: unknown) => {
      const detail = (requestError as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
      if (active) setError(typeof detail === 'string' ? detail : '项目管理报表加载失败，请刷新重试');
    }).finally(() => {
      if (active) setLoading(false);
    });
    return () => { active = false; };
  }, [projectId, range]);

  const applyRange = (event: FormEvent) => {
    event.preventDefault();
    if (draftRange.date_from > draftRange.date_to) {
      setError('结束日期不能早于开始日期');
      setReport(null);
      return;
    }
    setRange({ ...draftRange });
  };

  const exportReport = async () => {
    if (!projectId || !report || exporting) return;
    setExporting(true);
    setError('');
    try {
      const response = await managementReportsApi.exportCsv(projectId, range);
      downloadCsv(response.data as Blob, `project-management-${range.date_from}-${range.date_to}.csv`);
    } catch {
      setError('CSV 导出失败，请重试');
    } finally {
      setExporting(false);
    }
  };

  return (
    <section className="space-y-4 rounded-lg border border-gray-200 bg-white p-4 shadow-sm" data-testid="project-management-reports">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-gray-800">项目管理汇总</h2>
          <p className="mt-1 text-xs text-gray-500">工时、人员负荷、超期与阻塞、里程碑及缺陷；故事点与工时分开统计。</p>
        </div>
        <button type="button" disabled={!report || loading || exporting} onClick={() => void exportReport()} className="inline-flex items-center gap-2 rounded-lg border border-gray-200 px-3 py-2 text-sm text-gray-700 hover:bg-gray-50 disabled:opacity-50">
          <Download className="h-4 w-4" />{exporting ? '导出中…' : '导出 CSV'}
        </button>
      </div>

      <form onSubmit={applyRange} className="flex flex-wrap items-end gap-3">
        <label className="grid gap-1 text-xs text-gray-500">开始日期<input type="date" value={draftRange.date_from} onChange={(event) => setDraftRange((current) => ({ ...current, date_from: event.target.value }))} className="rounded-md border border-gray-200 px-2 py-1.5 text-sm text-gray-700" /></label>
        <label className="grid gap-1 text-xs text-gray-500">结束日期<input type="date" value={draftRange.date_to} onChange={(event) => setDraftRange((current) => ({ ...current, date_to: event.target.value }))} className="rounded-md border border-gray-200 px-2 py-1.5 text-sm text-gray-700" /></label>
        <label className="grid gap-1 text-xs text-gray-500">统计时点<input type="date" value={draftRange.as_of} onChange={(event) => setDraftRange((current) => ({ ...current, as_of: event.target.value }))} className="rounded-md border border-gray-200 px-2 py-1.5 text-sm text-gray-700" /></label>
        <button type="submit" disabled={!projectId || loading} className="inline-flex items-center gap-2 rounded-md bg-indigo-600 px-3 py-2 text-sm font-medium text-white disabled:opacity-50"><RefreshCw className="h-4 w-4" />查询</button>
      </form>

      {loading && <p role="status" className="text-sm text-gray-500">正在读取项目管理数据…</p>}
      {error && <p role="alert" className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>}
      {!projectId && <p className="text-sm text-gray-500">请先选择项目。</p>}
      {report && (
        <>
          <p className="text-xs text-gray-500">工时登记日期 {report.date_from} 至 {report.date_to}；超期与结转按 {report.as_of} 判断；可见事项 {report.visible_work_item_count} 项。</p>
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            {[
              ['原始估算', formatHours(report.work_hours.original_estimate_hours), report.work_hours.unestimated_original_count ? `${report.work_hours.unestimated_original_count} 项未估算` : '当前估算'],
              ['剩余估算', formatHours(report.work_hours.remaining_estimate_hours), report.work_hours.unestimated_remaining_count ? `${report.work_hours.unestimated_remaining_count} 项未估算` : '当前估算'],
              ['实际工时', formatHours(report.work_hours.actual_hours), `${report.work_hours.daily_actual.length} 个有记录日期`],
              ['延期 / 阻塞', `${report.overdue_items.length} / ${report.blocked_items.length} 项`, '按事项状态分类判断完成'],
            ].map(([label, value, note]) => <div key={label} data-testid={label === '实际工时' ? 'management-actual-hours' : undefined} className="rounded-md border border-gray-100 bg-gray-50 p-3"><p className="text-xs text-gray-500">{label}</p><p className="mt-1 text-lg font-semibold text-gray-800">{value}</p><p className="mt-1 text-xs text-gray-400">{note}</p></div>)}
          </div>

          <div className="grid gap-4 xl:grid-cols-2">
            <div className="overflow-x-auto rounded-md border border-gray-100 p-3">
              <h3 className="mb-2 text-sm font-semibold text-gray-700">人员日期区间负荷</h3>
              {report.workload.members.length ? <table className="w-full text-left text-xs text-gray-600"><thead><tr className="text-gray-400"><th className="pb-2 pr-3 font-medium">人员</th><th className="pb-2 pr-3 font-medium">剩余负荷</th><th className="pb-2 pr-3 font-medium">容量</th><th className="pb-2 pr-3 font-medium">故事点</th><th className="pb-2 font-medium">覆盖</th></tr></thead><tbody>{report.workload.members.map((member) => <tr key={member.user_id} className="border-t border-gray-50"><td className="py-2 pr-3">{member.user_name}</td><td className="py-2 pr-3">{formatHours(member.planned_hours)}</td><td className="py-2 pr-3">{formatHours(member.capacity_hours)}</td><td className="py-2 pr-3">{member.story_points}</td><td className="py-2">{member.overloaded === true ? '超负荷' : member.overloaded === false ? '正常' : '未知'}{!member.load_complete ? ' · 部分未知' : ''}</td></tr>)}</tbody></table> : <p className="text-xs text-gray-400">暂无可见成员负荷记录</p>}
              <p className="mt-2 text-xs text-gray-500">未分配 {report.workload.unassigned_work_item_count} 项；Agent 执行 {report.workload.agent_work_item_count} 项；工作量覆盖 {report.workload.visibility_complete ? '完整' : '不完整'}。</p>
            </div>
            <div className="overflow-x-auto rounded-md border border-gray-100 p-3">
              <h3 className="mb-2 text-sm font-semibold text-gray-700">每日实际工时</h3>
              {report.work_hours.daily_actual.length ? <table className="w-full text-left text-xs text-gray-600"><thead><tr className="text-gray-400"><th className="pb-2 pr-3 font-medium">登记日期</th><th className="pb-2 pr-3 font-medium">工时</th><th className="pb-2 font-medium">记录数</th></tr></thead><tbody>{report.work_hours.daily_actual.map((row) => <tr key={row.logged_date} className="border-t border-gray-50"><td className="py-2 pr-3">{row.logged_date}</td><td className="py-2 pr-3">{formatHours(row.hours)}</td><td className="py-2">{row.log_count}</td></tr>)}</tbody></table> : <p className="text-xs text-gray-400">所选期间没有工时记录</p>}
              {report.work_hours.actual_by_person.length > 0 && <p className="mt-2 text-xs text-gray-500">按人员：{report.work_hours.actual_by_person.map((row) => `${row.user_name} ${formatHours(row.hours)}`).join('；')}</p>}
            </div>
          </div>

          <div className="grid gap-4 xl:grid-cols-2">
            <div className="overflow-x-auto rounded-md border border-gray-100 p-3">
              <h3 className="mb-2 text-sm font-semibold text-gray-700">超期事项</h3>
              {report.overdue_items.length ? <table className="w-full text-left text-xs text-gray-600"><thead><tr className="text-gray-400"><th className="pb-2 pr-3 font-medium">事项</th><th className="pb-2 pr-3 font-medium">负责人</th><th className="pb-2 pr-3 font-medium">到期</th><th className="pb-2 font-medium">状态</th></tr></thead><tbody>{report.overdue_items.map((item) => <tr key={item.work_item_id} className="border-t border-gray-50"><td className="py-2 pr-3">{item.key ? `${item.key} · ` : ''}{item.title}</td><td className="py-2 pr-3">{item.owner_name || '未分配'}</td><td className="py-2 pr-3">{item.due_date || '未排期'}</td><td className="py-2">{item.status}</td></tr>)}</tbody></table> : <p className="text-xs text-gray-400">暂无超期事项</p>}
            </div>
            <div className="overflow-x-auto rounded-md border border-gray-100 p-3">
              <h3 className="mb-2 text-sm font-semibold text-gray-700">阻塞事项</h3>
              {report.blocked_items.length ? <table className="w-full text-left text-xs text-gray-600"><thead><tr className="text-gray-400"><th className="pb-2 pr-3 font-medium">事项</th><th className="pb-2 pr-3 font-medium">阻塞来源</th><th className="pb-2 font-medium">负责人</th></tr></thead><tbody>{report.blocked_items.map((item) => <tr key={item.work_item_id} className="border-t border-gray-50"><td className="py-2 pr-3">{item.key ? `${item.key} · ` : ''}{item.title}</td><td className="py-2 pr-3">{item.blocker_titles.join('、') || '不可见依赖'}{item.restricted_blocker_count ? `（另有 ${item.restricted_blocker_count} 个不可见）` : ''}</td><td className="py-2">{item.owner_name || '未分配'}</td></tr>)}</tbody></table> : <p className="text-xs text-gray-400">暂无可见阻塞事项</p>}
            </div>
          </div>

          <div className="grid gap-4 xl:grid-cols-2">
            <div className="overflow-x-auto rounded-md border border-gray-100 p-3">
              <h3 className="mb-2 text-sm font-semibold text-gray-700">里程碑进度</h3>
              {report.milestones.length ? <table className="w-full text-left text-xs text-gray-600"><thead><tr className="text-gray-400"><th className="pb-2 pr-3 font-medium">里程碑</th><th className="pb-2 pr-3 font-medium">目标日期</th><th className="pb-2 pr-3 font-medium">已完成</th><th className="pb-2 font-medium">未完成</th></tr></thead><tbody>{report.milestones.map((milestone) => <tr key={milestone.milestone_id} className="border-t border-gray-50"><td className="py-2 pr-3">{milestone.name}</td><td className="py-2 pr-3">{milestone.due_date || '未设置'}</td><td className="py-2 pr-3">{milestone.completed_item_count}/{milestone.item_count}</td><td className="py-2">{milestone.open_item_count}</td></tr>)}</tbody></table> : <p className="text-xs text-gray-400">暂无里程碑记录</p>}
            </div>
            <div className="rounded-md border border-gray-100 p-3">
              <h3 className="mb-3 text-sm font-semibold text-gray-700">缺陷分布（{report.defects.total} 项）</h3>
              {report.defects.total ? <div className="grid grid-cols-2 gap-4"><GroupBreakdown title="严重度" values={report.defects.by_severity} /><GroupBreakdown title="解决结果" values={report.defects.by_resolution} /><GroupBreakdown title="状态分类" values={report.defects.by_status_category} /><GroupBreakdown title="优先级" values={report.defects.by_priority} /></div> : <p className="text-xs text-gray-400">所选项目当前没有缺陷记录</p>}
            </div>
          </div>
          {report.warnings.length > 0 && <div role="note" className="space-y-1 rounded-md bg-amber-50 px-3 py-2 text-xs text-amber-800">{report.warnings.map((warning) => <p key={warning}>{warning}</p>)}</div>}
        </>
      )}
    </section>
  );
}
