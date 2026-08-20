import { useState, useEffect } from 'react';
import { sprintReportsApi, sprintsApi } from '../api/client';
import BurndownChart from '../components/charts/BurndownChart';
import BurnupChart from '../components/charts/BurnupChart';
import VelocityChart from '../components/charts/VelocityChart';
import CumulativeFlowChart from '../components/charts/CumulativeFlowChart';
import ChartWidget from '../components/charts/ChartWidget';

interface Sprint {
  id: string;
  name: string;
}

interface BurndownPoint {
  date: string;
  ideal: number;
  actual: number;
}

interface BurnupPoint {
  date: string;
  total: number;
  completed: number;
}

interface VelocityPoint {
  sprint: string;
  total_points: number;
  completed_points: number;
}

interface FlowPoint {
  date: string;
  needs_triage: number;
  in_progress: number;
  needs_validation: number;
  done: number;
  closed: number;
  // Allow arbitrary status columns from the API.
  [key: string]: unknown;
}

const mockSprints: Sprint[] = [
  { id: '1', name: 'Sprint 1' },
  { id: '2', name: 'Sprint 2' },
  { id: '3', name: 'Sprint 3 - 进行中' },
];

const mockBurndown: BurndownPoint[] = [
  { date: '01-01', ideal: 40, actual: 40 },
  { date: '01-03', ideal: 34, actual: 38 },
  { date: '01-05', ideal: 28, actual: 32 },
  { date: '01-07', ideal: 22, actual: 25 },
  { date: '01-09', ideal: 16, actual: 20 },
  { date: '01-11', ideal: 10, actual: 14 },
  { date: '01-14', ideal: 0, actual: 8 },
];

const mockBurnup: BurnupPoint[] = [
  { date: '01-01', total: 40, completed: 0 },
  { date: '01-03', total: 42, completed: 4 },
  { date: '01-05', total: 42, completed: 10 },
  { date: '01-07', total: 44, completed: 18 },
  { date: '01-09', total: 44, completed: 25 },
  { date: '01-11', total: 46, completed: 32 },
  { date: '01-14', total: 46, completed: 38 },
];

const mockVelocity: VelocityPoint[] = [
  { sprint: 'Sprint 1', total_points: 30, completed_points: 28 },
  { sprint: 'Sprint 2', total_points: 35, completed_points: 32 },
  { sprint: 'Sprint 3', total_points: 40, completed_points: 36 },
  { sprint: 'Sprint 4', total_points: 38, completed_points: 38 },
  { sprint: 'Sprint 5', total_points: 42, completed_points: 30 },
];

const mockCumulativeFlow: FlowPoint[] = [
  { date: '01-01', needs_triage: 10, in_progress: 5, needs_validation: 0, done: 0, closed: 0 },
  { date: '01-03', needs_triage: 8, in_progress: 8, needs_validation: 3, done: 2, closed: 0 },
  { date: '01-05', needs_triage: 6, in_progress: 10, needs_validation: 5, done: 6, closed: 1 },
  { date: '01-07', needs_triage: 4, in_progress: 12, needs_validation: 6, done: 10, closed: 3 },
  { date: '01-09', needs_triage: 3, in_progress: 8, needs_validation: 8, done: 16, closed: 5 },
  { date: '01-11', needs_triage: 2, in_progress: 6, needs_validation: 6, done: 22, closed: 8 },
  { date: '01-14', needs_triage: 1, in_progress: 4, needs_validation: 4, done: 26, closed: 12 },
];

export default function SprintReports() {
  const [sprints, setSprints] = useState<Sprint[]>(mockSprints);
  const [selectedSprint, setSelectedSprint] = useState<Sprint | null>(null);
  const [burndownData, setBurndownData] = useState<BurndownPoint[]>(mockBurndown);
  const [burnupData, setBurnupData] = useState<BurnupPoint[]>(mockBurnup);
  const [velocityData, setVelocityData] = useState<VelocityPoint[]>(mockVelocity);
  const [cumulativeFlowData, setCumulativeFlowData] = useState<FlowPoint[]>(mockCumulativeFlow);
  const [loading, setLoading] = useState<{ burndown: boolean; burnup: boolean }>({ burndown: false, burnup: false });

  useEffect(() => {
    const loadSprints = async () => {
      try {
        const res = await sprintsApi.list();
        if (res.data?.length) {
          setSprints(res.data);
          setSelectedSprint(res.data[0]);
        } else {
          setSelectedSprint(mockSprints[0]);
        }
      } catch {
        setSelectedSprint(mockSprints[0]);
      }
    };
    loadSprints();
  }, []);

  useEffect(() => {
    if (!selectedSprint) return;
    const loadReport = async () => {
      setLoading({ burndown: true, burnup: true });
      try {
        const [bd, bu] = await Promise.all([
          sprintReportsApi.burndown(selectedSprint.id),
          sprintReportsApi.burnup(selectedSprint.id),
        ]);
        if (bd.data?.length) setBurndownData(bd.data);
        if (bu.data?.length) setBurnupData(bu.data);
      } catch { /* keep mock data */ }
      setLoading({ burndown: false, burnup: false });
    };
    loadReport();
  }, [selectedSprint]);

  useEffect(() => {
    const loadVelocity = async () => {
      try {
        const res = await sprintReportsApi.velocity('1');
        if (res.data?.length) setVelocityData(res.data);
      } catch { /* keep mock */ }
    };
    loadVelocity();

    if (selectedSprint) {
      const loadCF = async () => {
        try {
          const res = await sprintReportsApi.cumulativeFlow(selectedSprint.id);
          if (res.data?.length) setCumulativeFlowData(res.data);
        } catch { /* keep mock */ }
      };
      loadCF();
    }
  }, [selectedSprint]);

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-gray-800">迭代报告</h1>
          <p className="mt-1 text-sm text-gray-500">查看迭代进度、速率和累积流量</p>
        </div>
        <div className="flex items-center gap-3">
          <span className="text-sm text-gray-500">选择迭代:</span>
          <select
            value={selectedSprint?.id || ''}
            onChange={(e) => {
              const s = sprints.find((sp) => String(sp.id) === e.target.value);
              setSelectedSprint(s || null);
            }}
            className="rounded-lg border border-gray-200 px-3 py-1.5 text-sm outline-none focus:border-indigo-500"
          >
            {sprints.map((s) => (
              <option key={s.id} value={s.id}>{s.name}</option>
            ))}
          </select>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <ChartWidget title="燃尽图">
          <BurndownChart data={burndownData} loading={loading.burndown} />
        </ChartWidget>

        <ChartWidget title="燃起图">
          <BurnupChart data={burnupData} loading={loading.burnup} />
        </ChartWidget>

        <ChartWidget title="迭代速率">
          <VelocityChart data={velocityData} />
        </ChartWidget>

        <ChartWidget title="累积流量图">
          <CumulativeFlowChart data={cumulativeFlowData} />
        </ChartWidget>
      </div>
    </div>
  );
}
