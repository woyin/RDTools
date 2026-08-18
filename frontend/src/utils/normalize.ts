/**
 * Requirement-type metadata used across the Requirements pages.
 *
 * `getTypeGroup` maps a type value to its grouping. Some values are aliases of
 * the same logical type (e.g. `functional` vs `solution_functional`), so we
 * keep them as separate entries here for backward compatibility with any
 * persisted values while resolving them to the same group.
 */

export interface RequirementTypeOption {
  value: string;
  label: string;
  group: string;
  className: string;
}

const requirementTypeOptions: RequirementTypeOption[] = [
  { value: 'business', label: '业务需求', group: 'business', className: 'bg-blue-100 text-blue-700' },
  { value: 'stakeholder', label: '干系人需求', group: 'stakeholder', className: 'bg-purple-100 text-purple-700' },
  { value: 'solution_functional', label: '解决方案需求-功能', group: 'solution', className: 'bg-green-100 text-green-700' },
  { value: 'solution_non_functional', label: '解决方案需求-非功能', group: 'solution', className: 'bg-emerald-100 text-emerald-700' },
  { value: 'transition', label: '过渡需求', group: 'transition', className: 'bg-cyan-100 text-cyan-700' },
  { value: 'constraint', label: '约束', group: 'constraint', className: 'bg-red-100 text-red-700' },
  { value: 'functional', label: '解决方案需求-功能', group: 'solution', className: 'bg-green-100 text-green-700' },
  { value: 'non_functional', label: '解决方案需求-非功能', group: 'solution', className: 'bg-emerald-100 text-emerald-700' },
];

// Build a value -> group lookup once so getTypeGroup is O(1) instead of a
// linear scan on every call.
const typeGroupMap = new Map<string, string>(
  requirementTypeOptions.map((option) => [option.value, option.group]),
);

/** Return the group for a requirement type, or the type itself if unknown. */
export function getTypeGroup(type: string): string {
  return typeGroupMap.get(type) || type;
}

interface WithChildren {
  children?: WithChildren[];
}

/** Recursively flatten a nested requirement tree into a flat list. */
export function flattenRequirements(items: WithChildren[] = []): WithChildren[] {
  return items.flatMap((item) => [item, ...flattenRequirements(item.children || [])]);
}

/** Ensure a test run always exposes a `results` array. */
export function normalizeRun<T extends { results?: unknown[] }>(run: T): T & { results: unknown[] } {
  return { ...run, results: run.results || [] } as T & { results: unknown[] };
}

interface SortableStage {
  sort_order?: number;
}

/** Normalize a process, sorting its stages by `sort_order`. */
export function normalizeProcess<T extends { stages?: SortableStage[] }>(
  process: T,
): T & { stages: SortableStage[] } {
  return {
    ...process,
    stages: [...(process.stages || [])].sort((a, b) => (a.sort_order || 0) - (b.sort_order || 0)),
  } as T & { stages: SortableStage[] };
}

/** The full list of requirement type options (for select/dropdown rendering). */
export { requirementTypeOptions };
