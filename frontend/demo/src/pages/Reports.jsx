import { useMemo, useState } from 'react';
import { Download, FileText } from 'lucide-react';
import NumberCard from '../../../src/components/charts/NumberCard';
import ChartWidget from '../../../src/components/charts/ChartWidget';
import VelocityChart from '../../../src/components/charts/VelocityChart';
import BurndownChart from '../../../src/components/charts/BurndownChart';
import DefectDistributionChart from '../../../src/components/charts/DefectDistributionChart';
import { useDemo } from '../store.jsx';
import { PRIORITY_LABELS, STATUS_LABELS, TYPE_LABELS } from '../dataset.js';
import { DemoTag, MarkdownPreview, PageHeader, btnGhost, btnPrimary, selectClass } from '../ui.jsx';
import { memberMap } from './Overview.jsx';

export default function Reports() {
  const { data, exportJson } = useDemo();
  const members = memberMap(data);
  const [sprintId, setSprintId] = useState(data.project.currentSprintId || data.sprints[0].id);
  const sprint = data.sprints.find((s) => s.id === sprintId) || data.sprints[0];
  const sprintItems = data.workItems.filter((i) => i.sprintId === sprint.id);

  const planned = sprintItems.reduce((s, i) => s + (Number(i.storyPoints) || 0), 0);
  const completed = sprintItems.filter((i) => i.status === 'done').reduce((s, i) => s + (Number(i.storyPoints) || 0), 0);
  const doneCount = sprintItems.filter((i) => i.status === 'done').length;
  const bugs = data.workItems.filter((i) => i.type === 'bug');
  const sprintBugs = sprintItems.filter((i) => i.type === 'bug');
  const accTotal = sprintItems.reduce((s, i) => s + i.acceptance.length, 0);
  const accPassed = sprintItems.reduce((s, i) => s + i.acceptance.filter((a) => a.passed).length, 0);
  const aiForSprint = data.aiRecords.filter((r) => r.sprintId === sprint.id);
  const aiSug = aiForSprint.reduce((s, r) => s + r.suggestions, 0);
  const aiAdo = aiForSprint.reduce((s, r) => s + r.adopted, 0);

  const velocityData = useMemo(() => data.sprints.map((s) => {
    const items = data.workItems.filter((i) => i.sprintId === s.id);
    return {
      sprint_name: s.name,
      planned_points: items.reduce((sum, i) => sum + (Number(i.storyPoints) || 0), 0),
      completed_points: items.filter((i) => i.status === 'done').reduce((sum, i) => sum + (Number(i.storyPoints) || 0), 0),
    };
  }), [data.sprints, data.workItems]);

  const burndownData = data.burndown[sprintId] || [];

  const defectData = useMemo(() => {
    const severity = {};
    const status = {};
    const assignee = {};
    bugs.forEach((b) => {
      const p = PRIORITY_LABELS[b.priority] || b.priority || '未定';
      severity[p] = (severity[p] || 0) + 1;
      const st = STATUS_LABELS[b.status] || b.status;
      status[st] = (status[st] || 0) + 1;
      const who = members[b.assignee]?.name || '未分配';
      assignee[who] = (assignee[who] || 0) + 1;
    });
    const toArr = (obj) => Object.entries(obj).map(([name, count]) => ({ name, count }));
    return { severity: toArr(severity), status: toArr(status), assignee: toArr(assignee) };
  }, [bugs, members]);

  const summary = [
    '# ' + sprint.name + ' 迭代报告（合成演示）',
    '',
    '- 项目：' + data.project.name + '（' + data.project.key + '）',
    '- 迭代周期：' + sprint.start + ' ~ ' + sprint.end + '（' + sprint.status + '）',
    '- 事项总数：' + sprintItems.length + ' 条，已完成 ' + doneCount + ' 条',
    '- 故事点：计划 ' + planned + '，完成 ' + completed + '（完成率 ' + (planned ? Math.round((completed / planned) * 100) : 0) + '%）',
    '- 缺陷：本迭代 ' + sprintBugs.length + ' 条（全项目 ' + bugs.length + ' 条）',
    '- 验收标准通过：' + accPassed + '/' + accTotal + ' 项',
    '- 合成 AI 建议采纳：' + aiAdo + '/' + aiSug + ' 条（未调用真实 AI）',
    '',
    '## 事项清单',
    ...sprintItems.map((i) => '- ' + i.key + ' [' + (TYPE_LABELS[i.type] || i.type) + '/' + (STATUS_LABELS[i.status] || i.status) + '] ' + i.title + '（' + (i.storyPoints || 0) + ' 点，' + (members[i.assignee]?.name || '未分配') + '）'),
    '',
    '> 本报告由浏览器内合成数据实时计算生成，不含任何真实项目数据，也未发起网络请求。',
  ].join('\n');

  const handleExport = () => {
    const blob = new Blob([exportJson()], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'rdtools-demo-data.json';
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  return (
    <div>
      <PageHeader title="迭代报告" description="基于当前浏览器内合成数据实时汇总；切换迭代即可查看对应报告。">
        <DemoTag />
        <label className="text-sm">
          <select value={sprintId} onChange={(e) => setSprintId(e.target.value)} className={selectClass + ' w-40'} aria-label="选择迭代" data-testid="report-sprint-select">
            {data.sprints.map((s) => <option key={s.id} value={s.id}>{s.name}（{s.status}）</option>)}
          </select>
        </label>
        <button type="button" className={btnPrimary} onClick={handleExport} data-testid="report-export-json">
          <Download className="h-4 w-4" /> 导出演示数据 JSON
        </button>
        <button type="button" className={btnGhost} onClick={() => window.print()}>
          <FileText className="h-4 w-4" /> 打印 / 另存 PDF
        </button>
      </PageHeader>

      <div className="mb-5 grid grid-cols-2 gap-3 lg:grid-cols-6">
        <NumberCard title="事项总数" value={sprintItems.length} subtitle={'已完成 ' + doneCount + ' 条'} />
        <NumberCard title="计划故事点" value={planned} />
        <NumberCard title="完成故事点" value={completed} />
        <NumberCard title="故事点完成率" value={(planned ? Math.round((completed / planned) * 100) : 0) + '%'} />
        <NumberCard title="本迭代缺陷" value={sprintBugs.length} subtitle={'全项目 ' + bugs.length + ' 条'} />
        <NumberCard title="验收通过率" value={(accTotal ? Math.round((accPassed / accTotal) * 100) : 0) + '%'} subtitle={accPassed + '/' + accTotal + ' 项'} />
      </div>

      <div className="mb-5 grid gap-4 lg:grid-cols-2">
        <ChartWidget title="迭代速率（计划 / 完成故事点，实时汇总）">
          <VelocityChart data={velocityData} />
        </ChartWidget>
        <ChartWidget title={sprint.name + ' 燃尽（合成基准曲线）'}>
          <BurndownChart data={burndownData} />
        </ChartWidget>
      </div>

      <div className="mb-5 grid gap-4 lg:grid-cols-2">
        <ChartWidget title="缺陷分布（全项目合成缺陷，可切换视角）">
          <DefectDistributionChart data={defectData} />
        </ChartWidget>
        <ChartWidget title="报告摘要（实时生成）">
          <div className="rounded-lg border border-gray-100 bg-gray-50 p-3">
            <MarkdownPreview content={summary} />
          </div>
        </ChartWidget>
      </div>

      <div className="rounded-xl border border-gray-200 bg-white p-4 text-xs leading-relaxed text-gray-500 shadow-sm">
        说明：速率图由当前事项的故事点实时计算；燃尽曲线来自预置的合成基准数据；缺陷分布基于合成缺陷事项。导出 JSON 仅在本机生成文件，不涉及任何服务器或外发请求。
      </div>
    </div>
  );
}
