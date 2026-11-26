import { useEffect, useMemo, useState } from 'react';
import { projectsApi, sprintReportsApi, sprintsApi } from '../api/client';
import BurndownChart from '../components/charts/BurndownChart';
import BurnupChart from '../components/charts/BurnupChart';
import VelocityChart from '../components/charts/VelocityChart';
import CumulativeFlowChart from '../components/charts/CumulativeFlowChart';
import ChartWidget from '../components/charts/ChartWidget';
import ManagementReports from '../features/projects/ManagementReports';
import AIProjectReports from '../features/projects/AIProjectReports';
import {
  toBurnupChartData,
  toBurndownChartData,
  type BurndownReport,
  type BurnupReport,
  type CumulativeFlowReport,
  type VelocityReport,
} from '../lib/sprintReports';

interface Project {
  id: string;
  key?: string;
  name: string;
}

interface Sprint {
  id: string;
  name: string;
}

interface ReportState<T> {
  data: T | null;
  error: string;
  loading: boolean;
}

const emptyReport = <T,>(): ReportState<T> => ({ data: null, error: '', loading: false });

function responseErrorMessage(error: unknown, fallback: string): string {
  const detail = (error as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
  return typeof detail === 'string' ? detail : fallback;
}

function ScopeChangeTable({ report }: { report: BurndownReport | BurnupReport | null }) {
  if (!report?.scope_change_line.length) return null;
  return (
    <div className="mt-3 overflow-x-auto border-t border-gray-100 pt-3">
      <h4 className="mb-2 text-xs font-semibold text-gray-600">范围变化（相邻快照对账）</h4>
      <table className="w-full text-left text-xs text-gray-600">
        <thead>
          <tr className="text-gray-400">
            <th className="pb-1 pr-3 font-medium">日期</th>
            <th className="pb-1 pr-3 font-medium">加入</th>
            <th className="pb-1 pr-3 font-medium">移出</th>
            <th className="pb-1 pr-3 font-medium">估算调整</th>
            <th className="pb-1 font-medium">净范围变化</th>
          </tr>
        </thead>
        <tbody>
          {report.scope_change_line.map((change) => (
            <tr key={change.date}>
              <td className="py-1 pr-3 whitespace-nowrap">{change.date}</td>
              <td className="py-1 pr-3">{change.added_items} 项 / {change.added_points} 点{change.added_unknown_story_points_count > 0 ? ` / ${change.added_unknown_story_points_count} 项未估算` : ''}</td>
              <td className="py-1 pr-3">{change.removed_items} 项 / {change.removed_points} 点{change.removed_unknown_story_points_count > 0 ? ` / ${change.removed_unknown_story_points_count} 项未估算` : ''}</td>
              <td className="py-1 pr-3">{change.estimate_adjustment_points} 点{change.unknown_estimate_adjustment_count > 0 ? ` / ${change.unknown_estimate_adjustment_count} 项未知` : ''}</td>
              <td className="py-1">{change.net_scope_points > 0 ? '+' : ''}{change.net_scope_points} 点</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ReportWarning({ children }: { children: string | null | undefined }) {
  if (!children) return null;
  return <p role="note" className="mt-2 rounded-md bg-amber-50 px-3 py-2 text-xs text-amber-800">{children}</p>;
}

/** Render velocity with missing-estimate and snapshot warnings. */
function VelocityReportChart({ velocity }: { velocity: ReportState<VelocityReport> }) {
  return (
    <ChartWidget title="迭代速率">
      {velocity.error && <p role="alert" className="mb-2 text-sm text-red-700">{velocity.error}</p>}
      <VelocityChart data={velocity.data?.sprints ?? []} loading={velocity.loading} />
      {velocity.data?.average_velocity !== null && velocity.data?.average_velocity !== undefined && <p className="mt-2 text-xs text-gray-500">已知完成故事点的平均速率：{velocity.data.average_velocity}</p>}
      <ReportWarning>{velocity.data?.history_warning}</ReportWarning>
      {velocity.data?.sprints.some((sprint) => sprint.history_warning) && (
        <ul className="mt-2 space-y-1 text-xs text-amber-800">
          {velocity.data.sprints.filter((sprint) => sprint.history_warning).map((sprint) => <li key={sprint.sprint_id}>{sprint.sprint_name}：{sprint.history_warning}</li>)}
        </ul>
      )}
      {velocity.data?.sprints.some((sprint) => sprint.unknown_story_points_count > 0) && (
        <p className="mt-2 text-xs text-amber-800">未估算事项：{velocity.data.sprints.filter((sprint) => sprint.unknown_story_points_count > 0).map((sprint) => `${sprint.sprint_name} ${sprint.unknown_story_points_count} 项`).join('；')}</p>
      )}
    </ChartWidget>
  );
}

/** 按项目和迭代加载报告，并独立显示各报告的状态。 */
export default function SprintReports() {
  const requestedProjectId = new URLSearchParams(window.location.search).get('project_id');
  const requestedSprintId = new URLSearchParams(window.location.search).get('sprint_id');
  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState<string | null>(null);
  const [projectLoading, setProjectLoading] = useState(true);
  const [projectError, setProjectError] = useState('');
  const [sprints, setSprints] = useState<Sprint[]>([]);
  const [selectedSprintId, setSelectedSprintId] = useState<string | null>(null);
  const [sprintsLoading, setSprintsLoading] = useState(false);
  const [sprintsError, setSprintsError] = useState('');
  const [burndown, setBurndown] = useState<ReportState<BurndownReport>>(emptyReport);
  const [burnup, setBurnup] = useState<ReportState<BurnupReport>>(emptyReport);
  const [flow, setFlow] = useState<ReportState<CumulativeFlowReport>>(emptyReport);
  const [velocity, setVelocity] = useState<ReportState<VelocityReport>>(emptyReport);

  useEffect(() => {
    let active = true;
    setProjectLoading(true);
    setProjectError('');
    projectsApi.list().then((response) => {
      if (!active) return;
      const available = response.data as Project[];
      setProjects(available);
      const preferredId = requestedProjectId || localStorage.getItem('selectedProjectId');
      const selected = available.find((project) => String(project.id) === preferredId) || available[0];
      setSelectedProjectId(selected ? String(selected.id) : null);
    }).catch(() => {
      if (active) setProjectError('项目加载失败，请刷新重试');
    }).finally(() => {
      if (active) setProjectLoading(false);
    });
    return () => { active = false; };
  }, [requestedProjectId]);

  useEffect(() => {
    const handler = (event: Event) => {
      const projectId = String((event as CustomEvent<{ projectId?: string }>).detail?.projectId || '');
      if (!projectId) return;
      setSelectedProjectId(projectId);
      setSelectedSprintId(null);
      localStorage.setItem('selectedProjectId', projectId);
    };
    document.addEventListener('rdtools:project-changed', handler);
    return () => document.removeEventListener('rdtools:project-changed', handler);
  }, []);

  useEffect(() => {
    if (!selectedProjectId) {
      setSprints([]);
      setSelectedSprintId(null);
      return undefined;
    }
    let active = true;
    setSprintsLoading(true);
    setSprintsError('');
    setSprints([]);
    setSelectedSprintId(null);
    sprintsApi.list(selectedProjectId).then((response) => {
      if (!active) return;
      const available = response.data as Sprint[];
      setSprints(available);
      const queryProjectId = new URLSearchParams(window.location.search).get('project_id');
      const preferredId = queryProjectId === selectedProjectId ? requestedSprintId : null;
      const selected = available.find((sprint) => String(sprint.id) === preferredId) || available[0];
      setSelectedSprintId(selected ? String(selected.id) : null);
    }).catch((error: unknown) => {
      if (active) setSprintsError(responseErrorMessage(error, '迭代加载失败，请刷新重试'));
    }).finally(() => {
      if (active) setSprintsLoading(false);
    });
    return () => { active = false; };
  }, [selectedProjectId, requestedSprintId]);

  useEffect(() => {
    if (!selectedProjectId) {
      setVelocity(emptyReport());
      return undefined;
    }
    let active = true;
    setVelocity({ data: null, error: '', loading: true });
    sprintReportsApi.velocity(selectedProjectId).then((response) => {
      if (active) setVelocity({ data: response.data as VelocityReport, error: '', loading: false });
    }).catch((error: unknown) => {
      if (active) setVelocity({ data: null, error: responseErrorMessage(error, '速率数据加载失败'), loading: false });
    });
    return () => { active = false; };
  }, [selectedProjectId]);

  useEffect(() => {
    if (!selectedSprintId) {
      setBurndown(emptyReport());
      setBurnup(emptyReport());
      setFlow(emptyReport());
      return undefined;
    }
    let active = true;
    setBurndown({ data: null, error: '', loading: true });
    setBurnup({ data: null, error: '', loading: true });
    setFlow({ data: null, error: '', loading: true });
    void sprintReportsApi.burndown(selectedSprintId).then((response) => {
      if (active) setBurndown({ data: response.data as BurndownReport, error: '', loading: false });
    }).catch((error: unknown) => {
      if (active) setBurndown({ data: null, error: responseErrorMessage(error, '燃尽数据加载失败'), loading: false });
    });
    void sprintReportsApi.burnup(selectedSprintId).then((response) => {
      if (active) setBurnup({ data: response.data as BurnupReport, error: '', loading: false });
    }).catch((error: unknown) => {
      if (active) setBurnup({ data: null, error: responseErrorMessage(error, '燃起数据加载失败'), loading: false });
    });
    void sprintReportsApi.cumulativeFlow(selectedSprintId).then((response) => {
      if (active) setFlow({ data: response.data as CumulativeFlowReport, error: '', loading: false });
    }).catch((error: unknown) => {
      if (active) setFlow({ data: null, error: responseErrorMessage(error, '累积流量数据加载失败'), loading: false });
    });
    return () => { active = false; };
  }, [selectedSprintId]);

  const selectedSprint = sprints.find((sprint) => String(sprint.id) === selectedSprintId) || null;
  const burndownChartData = useMemo(() => burndown.data ? toBurndownChartData(burndown.data) : [], [burndown.data]);
  const burnupChartData = useMemo(() => burnup.data ? toBurnupChartData(burnup.data) : [], [burnup.data]);

  const changeProject = (projectId: string) => {
    setSelectedProjectId(projectId || null);
    setSelectedSprintId(null);
    localStorage.setItem('selectedProjectId', projectId);
    document.dispatchEvent(new CustomEvent('rdtools:project-changed', { detail: { projectId } }));
    const params = new URLSearchParams(window.location.search);
    params.set('project_id', projectId);
    params.delete('sprint_id');
    window.history.replaceState(null, '', `${window.location.pathname}?${params.toString()}`);
  };

  const changeSprint = (sprintId: string) => {
    setSelectedSprintId(sprintId || null);
    const params = new URLSearchParams(window.location.search);
    if (sprintId) params.set('sprint_id', sprintId);
    else params.delete('sprint_id');
    window.history.replaceState(null, '', `${window.location.pathname}?${params.toString()}`);
  };

  const renderReportSelectors = () => (
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div>
        <h1 className="text-xl font-bold text-gray-800">迭代报告</h1>
        <p className="mt-1 text-sm text-gray-500">按故事点和状态分类查看燃尽、燃起、迭代速率与累积流量</p>
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <label className="flex items-center gap-2 text-sm text-gray-500">
          项目
          <select aria-label="项目" value={selectedProjectId || ''} disabled={projectLoading || projects.length === 0} onChange={(event) => changeProject(event.target.value)} className="max-w-56 rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-sm text-gray-700">
            {!projects.length && <option value="">{projectLoading ? '加载项目…' : '无可用项目'}</option>}
            {projects.map((project) => <option key={project.id} value={project.id}>{project.key ? `${project.key} · ` : ''}{project.name}</option>)}
          </select>
        </label>
        <label className="flex items-center gap-2 text-sm text-gray-500">
          迭代
          <select aria-label="迭代" value={selectedSprintId || ''} disabled={sprintsLoading || sprints.length === 0} onChange={(event) => changeSprint(event.target.value)} className="max-w-56 rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-sm text-gray-700">
            {!sprints.length && <option value="">{sprintsLoading ? '加载迭代…' : '无可用迭代'}</option>}
            {sprints.map((sprint) => <option key={sprint.id} value={sprint.id}>{sprint.name}</option>)}
          </select>
        </label>
      </div>
    </div>
  );

  const renderSelectionStatus = () => (
    <>
      {projectLoading && <p role="status" className="text-sm text-gray-500">正在加载项目…</p>}
      {projectError && <p role="alert" className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700">{projectError}</p>}
      {!projectLoading && !projectError && projects.length === 0 && <p className="rounded-md bg-gray-50 px-3 py-3 text-sm text-gray-500">暂无可用项目</p>}
      {sprintsLoading && <p role="status" className="text-sm text-gray-500">正在加载迭代…</p>}
      {sprintsError && <p role="alert" className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700">{sprintsError}</p>}
      {!sprintsLoading && !sprintsError && selectedProjectId && sprints.length === 0 && <p className="rounded-md bg-gray-50 px-3 py-3 text-sm text-gray-500">该项目暂无迭代，报告数据不可用。</p>}
      {selectedSprint && <p className="text-sm text-gray-500">当前迭代：<span className="font-medium text-gray-700">{selectedSprint.name}</span></p>}
    </>
  );

  const renderCharts = () => (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
      <ChartWidget title="燃尽图">
        {burndown.error && <p role="alert" className="mb-2 text-sm text-red-700">{burndown.error}</p>}
        <BurndownChart data={burndownChartData} loading={burndown.loading} />
        <ReportWarning>{burndown.data?.history_warning}</ReportWarning>
        <ScopeChangeTable report={burndown.data} />
      </ChartWidget>

      <ChartWidget title="燃起图">
        {burnup.error && <p role="alert" className="mb-2 text-sm text-red-700">{burnup.error}</p>}
        <BurnupChart data={burnupChartData} loading={burnup.loading} />
        <ReportWarning>{burnup.data?.history_warning}</ReportWarning>
        <ScopeChangeTable report={burnup.data} />
      </ChartWidget>

      <VelocityReportChart velocity={velocity} />

      <ChartWidget title="累积流量图（事项数量）">
        {flow.error && <p role="alert" className="mb-2 text-sm text-red-700">{flow.error}</p>}
        <CumulativeFlowChart data={flow.data?.data_points ?? []} loading={flow.loading} />
        <ReportWarning>{flow.data?.history_warning}</ReportWarning>
        {flow.data?.data_points.length ? (
          <details className="mt-2 text-xs text-gray-600">
            <summary className="cursor-pointer">查看每日故事点与未知估算数</summary>
            <div className="mt-2 overflow-x-auto">
              <table className="w-full text-left">
                <thead><tr className="text-gray-400"><th className="pr-3 font-medium">日期</th><th className="pr-3 font-medium">待办</th><th className="pr-3 font-medium">进行中</th><th className="pr-3 font-medium">已完成</th><th className="font-medium">未估算</th></tr></thead>
                <tbody>{flow.data.data_points.map((point) => <tr key={point.date}>
                  <td className="py-1 pr-3">{point.date}</td>
                  <td className="py-1 pr-3">{point.todo} 项 / {point.todo_points} 点</td>
                  <td className="py-1 pr-3">{point.in_progress} 项 / {point.in_progress_points} 点</td>
                  <td className="py-1 pr-3">{point.done} 项 / {point.done_points} 点</td>
                  <td className="py-1">{point.unknown_story_points_count} 项</td>
                </tr>)}</tbody>
              </table>
            </div>
          </details>
        ) : null}
      </ChartWidget>
    </div>
  );

  return (
    <div className="space-y-6">
      {renderReportSelectors()}

      {renderSelectionStatus()}

      {renderCharts()}

      <ManagementReports projectId={selectedProjectId} />
      <AIProjectReports projectId={selectedProjectId} />
    </div>
  );
}
