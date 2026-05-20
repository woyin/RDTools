import { useState, useCallback } from 'react';
import { Plus, X, Search, Save } from 'lucide-react';
import { filtersApi } from '../api/client';

const FIELDS = [
  { value: 'title', label: '标题', type: 'text' },
  { value: 'status', label: '状态', type: 'select', options: ['needs_triage', 'in_progress', 'needs_validation', 'done', 'closed'] },
  { value: 'type', label: '类型', type: 'select', options: ['requirement', 'bug', 'change', 'task', 'idea'] },
  { value: 'priority', label: '优先级', type: 'select', options: ['critical', 'high', 'medium', 'low'] },
  { value: 'assignee', label: '负责人', type: 'text' },
  { value: 'created_at', label: '创建时间', type: 'date' },
  { value: 'due_date', label: '截止日期', type: 'date' },
];

const OPERATORS_BY_TYPE = {
  text: [
    { value: 'contains', label: '包含' },
    { value: 'equals', label: '等于' },
    { value: 'not_contains', label: '不包含' },
  ],
  select: [
    { value: 'equals', label: '等于' },
    { value: 'not_equals', label: '不等于' },
    { value: 'in', label: '属于' },
  ],
  date: [
    { value: 'equals', label: '等于' },
    { value: 'before', label: '早于' },
    { value: 'after', label: '晚于' },
    { value: 'between', label: '区间' },
  ],
};

const defaultCondition = () => ({
  id: Date.now() + Math.random(),
  field: 'title',
  operator: 'contains',
  value: '',
  value_to: '',
});

export default function FilterBar({ projectId, onSearch, onClose }) {
  const [conditions, setConditions] = useState([defaultCondition()]);
  const [savedFilters, setSavedFilters] = useState([]);
  const [showSaveDialog, setShowSaveDialog] = useState(false);
  const [filterName, setFilterName] = useState('');

  const addCondition = () => {
    setConditions((prev) => [...prev, defaultCondition()]);
  };

  const removeCondition = (id) => {
    if (conditions.length <= 1) return;
    setConditions((prev) => prev.filter((c) => c.id !== id));
  };

  const updateCondition = useCallback((id, key, value) => {
    setConditions((prev) =>
      prev.map((c) => {
        if (c.id !== id) return c;
        const updated = { ...c, [key]: value };
        if (key === 'field') {
          const fieldDef = FIELDS.find((f) => f.value === value);
          const ops = OPERATORS_BY_TYPE[fieldDef?.type || 'text'];
          updated.operator = ops?.[0]?.value || 'contains';
          updated.value = '';
          updated.value_to = '';
        }
        return updated;
      })
    );
  }, []);

  const handleApply = () => {
    const filters = conditions
      .filter((c) => c.value)
      .map((c) => ({
        field: c.field,
        operator: c.operator,
        value: c.value,
        ...(c.operator === 'between' && c.value_to ? { value_to: c.value_to } : {}),
      }));
    onSearch?.(filters);
  };

  const handleSave = async () => {
    if (!filterName.trim()) return;
    const filters = conditions
      .filter((c) => c.value)
      .map((c) => ({ field: c.field, operator: c.operator, value: c.value }));
    try {
      await filtersApi.save({ name: filterName, project_id: projectId, filters });
    } catch { /* saved locally */ }
    setSavedFilters((prev) => [...prev, { id: Date.now(), name: filterName, filters }]);
    setFilterName('');
    setShowSaveDialog(false);
  };

  const getFieldDef = (fieldValue) => FIELDS.find((f) => f.value === fieldValue);
  const getOperators = (fieldValue) => {
    const def = getFieldDef(fieldValue);
    return OPERATORS_BY_TYPE[def?.type || 'text'] || [];
  };

  return (
    <div className="rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
      <div className="flex items-center justify-between mb-3">
        <h3 className="text-sm font-semibold text-gray-700">高级筛选</h3>
        <button onClick={onClose} className="text-gray-400 hover:text-gray-600">
          <X className="w-4 h-4" />
        </button>
      </div>

      <div className="space-y-2">
        {conditions.map((cond) => {
          const fieldDef = getFieldDef(cond.field);
          return (
            <div key={cond.id} className="flex items-center gap-2">
              <select
                value={cond.field}
                onChange={(e) => updateCondition(cond.id, 'field', e.target.value)}
                className="rounded-md border border-gray-200 px-2 py-1.5 text-sm outline-none focus:border-indigo-500"
              >
                {FIELDS.map((f) => (
                  <option key={f.value} value={f.value}>{f.label}</option>
                ))}
              </select>

              <select
                value={cond.operator}
                onChange={(e) => updateCondition(cond.id, 'operator', e.target.value)}
                className="rounded-md border border-gray-200 px-2 py-1.5 text-sm outline-none focus:border-indigo-500"
              >
                {getOperators(cond.field).map((op) => (
                  <option key={op.value} value={op.value}>{op.label}</option>
                ))}
              </select>

              {fieldDef?.type === 'select' ? (
                <select
                  value={cond.value}
                  onChange={(e) => updateCondition(cond.id, 'value', e.target.value)}
                  className="flex-1 rounded-md border border-gray-200 px-2 py-1.5 text-sm outline-none focus:border-indigo-500"
                >
                  <option value="">选择...</option>
                  {fieldDef.options.map((opt) => (
                    <option key={opt} value={opt}>{opt}</option>
                  ))}
                </select>
              ) : (
                <input
                  type={fieldDef?.type === 'date' ? 'date' : 'text'}
                  value={cond.value}
                  onChange={(e) => updateCondition(cond.id, 'value', e.target.value)}
                  placeholder="输入值..."
                  className="flex-1 rounded-md border border-gray-200 px-2 py-1.5 text-sm outline-none focus:border-indigo-500"
                />
              )}

              {cond.operator === 'between' && (
                <input
                  type="date"
                  value={cond.value_to}
                  onChange={(e) => updateCondition(cond.id, 'value_to', e.target.value)}
                  className="rounded-md border border-gray-200 px-2 py-1.5 text-sm outline-none focus:border-indigo-500"
                />
              )}

              <button
                onClick={() => removeCondition(cond.id)}
                disabled={conditions.length <= 1}
                className="text-gray-400 hover:text-red-500 disabled:opacity-30"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
          );
        })}
      </div>

      <div className="mt-3 flex items-center justify-between">
        <button onClick={addCondition} className="flex items-center gap-1 text-sm text-indigo-600 hover:text-indigo-700">
          <Plus className="w-4 h-4" />
          添加条件
        </button>
        <div className="flex items-center gap-2">
          <button
            onClick={() => setShowSaveDialog(true)}
            className="flex items-center gap-1 rounded-lg border border-gray-200 px-3 py-1.5 text-sm text-gray-600 hover:bg-gray-50"
          >
            <Save className="w-4 h-4" />
            保存筛选
          </button>
          <button
            onClick={handleApply}
            className="flex items-center gap-1 rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-indigo-700"
          >
            <Search className="w-4 h-4" />
            应用
          </button>
        </div>
      </div>

      {showSaveDialog && (
        <div className="mt-3 flex items-center gap-2 rounded-lg bg-gray-50 p-3">
          <input
            value={filterName}
            onChange={(e) => setFilterName(e.target.value)}
            placeholder="筛选器名称..."
            className="flex-1 rounded-md border border-gray-200 px-2 py-1.5 text-sm outline-none focus:border-indigo-500"
          />
          <button onClick={handleSave} className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm text-white hover:bg-indigo-700">
            保存
          </button>
          <button onClick={() => setShowSaveDialog(false)} className="rounded-lg border border-gray-200 px-3 py-1.5 text-sm text-gray-600 hover:bg-gray-50">
            取消
          </button>
        </div>
      )}

      {savedFilters.length > 0 && (
        <div className="mt-3 border-t border-gray-100 pt-3">
          <p className="mb-2 text-xs text-gray-500">已保存的筛选器</p>
          <div className="flex flex-wrap gap-2">
            {savedFilters.map((sf) => (
              <button
                key={sf.id}
                onClick={() => onSearch?.(sf.filters)}
                className="rounded-full bg-gray-100 px-3 py-1 text-xs text-gray-600 hover:bg-indigo-50 hover:text-indigo-600"
              >
                {sf.name}
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
