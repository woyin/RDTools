const requirementTypeOptions = [
  { value: 'business', label: '业务需求', group: 'business', className: 'bg-blue-100 text-blue-700' },
  { value: 'stakeholder', label: '干系人需求', group: 'stakeholder', className: 'bg-purple-100 text-purple-700' },
  { value: 'solution_functional', label: '解决方案需求-功能', group: 'solution', className: 'bg-green-100 text-green-700' },
  { value: 'solution_non_functional', label: '解决方案需求-非功能', group: 'solution', className: 'bg-emerald-100 text-emerald-700' },
  { value: 'transition', label: '过渡需求', group: 'transition', className: 'bg-cyan-100 text-cyan-700' },
  { value: 'constraint', label: '约束', group: 'constraint', className: 'bg-red-100 text-red-700' },
  { value: 'functional', label: '解决方案需求-功能', group: 'solution', className: 'bg-green-100 text-green-700' },
  { value: 'non_functional', label: '解决方案需求-非功能', group: 'solution', className: 'bg-emerald-100 text-emerald-700' },
];

export function getTypeGroup(type) {
  return requirementTypeOptions.find((option) => option.value === type)?.group || type;
}

export function flattenRequirements(items = []) {
  return items.flatMap((item) => [item, ...flattenRequirements(item.children || [])]);
}

export function normalizeRun(run) {
  return { ...run, results: run.results || [] };
}

export function normalizeProcess(process) {
  return {
    ...process,
    stages: [...(process.stages || [])].sort((a, b) => (a.sort_order || 0) - (b.sort_order || 0)),
  };
}
