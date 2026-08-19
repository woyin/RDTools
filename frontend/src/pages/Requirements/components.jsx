import { useState } from 'react';
import { ChevronRight, ChevronDown, Sparkles, Split, Lightbulb, X, Target, Link2, BarChart3, FileText } from 'lucide-react';
import {
  typeConfig, typeLabels, statusConfig, statusLabels, priorityConfig,
  BA_FIELDS, requirementTypeOptions, AI_ACTIONS,
} from './constants';

export function ConfigBadge({ config, labels, value, fallbackClass = 'bg-gray-100 text-gray-600' }) {
  return (
    <span className={`text-xs px-2 py-0.5 rounded-full ${config[value] || fallbackClass}`}>
      {labels[value] || value}
    </span>
  );
}

function RowActions({ req, onAiAction }) {
  return (
    <div className="flex items-center gap-1 opacity-0 group-hover:opacity-100 transition-opacity">
      <button onClick={(e) => { e.stopPropagation(); onAiAction('clarify', req); }} className="p-1 text-blue-500 hover:bg-blue-50 rounded text-xs flex items-center gap-1" title="AI澄清">
        <Sparkles className="w-3 h-3" />
      </button>
      <button onClick={(e) => { e.stopPropagation(); onAiAction('split', req); }} className="p-1 text-purple-500 hover:bg-purple-50 rounded text-xs flex items-center gap-1" title="AI拆分">
        <Split className="w-3 h-3" />
      </button>
      <button onClick={(e) => { e.stopPropagation(); onAiAction('brainstorm', req); }} className="p-1 text-amber-500 hover:bg-amber-50 rounded text-xs flex items-center gap-1" title="AI头脑风暴">
        <Lightbulb className="w-3 h-3" />
      </button>
    </div>
  );
}

export function RequirementRow({ req, level = 0, onSelect, onAiAction }) {
  const [expanded, setExpanded] = useState(true);
  const hasChildren = req.children?.length > 0;
  const priority = priorityConfig[req.priority] || priorityConfig.medium;

  return (
    <>
      <div
        className="flex items-center gap-2 px-4 py-3 hover:bg-gray-50 border-b border-gray-50 cursor-pointer transition-colors group"
        style={{ paddingLeft: `${level * 24 + 16}px` }}
      >
        {hasChildren ? (
          <button onClick={() => setExpanded(!expanded)} className="p-0.5 hover:bg-gray-200 rounded">
            {expanded ? <ChevronDown className="w-4 h-4 text-gray-400" /> : <ChevronRight className="w-4 h-4 text-gray-400" />}
          </button>
        ) : (
          <span className="w-5" />
        )}

        <div className={`w-2 h-2 rounded-full ${priority.dot}`} title={`优先级: ${priority.label}`} />

        <span className="flex-1 text-sm font-medium text-gray-800 cursor-pointer hover:text-indigo-600" onClick={() => onSelect(req)}>
          {req.title}
        </span>

        <ConfigBadge config={typeConfig} labels={typeLabels} value={req.type} />
        <ConfigBadge config={statusConfig} labels={statusLabels} value={req.status} />

        <RowActions req={req} onAiAction={onAiAction} />
      </div>

      {expanded && hasChildren && req.children.map((child) => (
        <RequirementRow key={child.id} req={child} level={level + 1} onSelect={onSelect} onAiAction={onAiAction} />
      ))}
    </>
  );
}

export function StatsBar({ baStats, allCount }) {
  const cards = [
    { label: '业务需求', value: baStats.business, icon: BarChart3, color: 'text-blue-500' },
    { label: '干系人需求', value: baStats.stakeholder, icon: FileText, color: 'text-purple-500' },
    { label: '解决方案需求', value: baStats.solution, icon: Split, color: 'text-green-500' },
    { label: '过渡需求', value: baStats.transition, icon: ChevronRight, color: 'text-cyan-500' },
    { label: '已关联价值', value: `${baStats.linkedValue}/${allCount || 0}`, icon: Target, color: 'text-indigo-500' },
  ];

  return (
    <div className="grid grid-cols-2 lg:grid-cols-5 gap-3 mb-4">
      {cards.map((c) => (
        <div key={c.label} className="bg-white border border-gray-100 rounded-xl p-3 shadow-sm">
          <div className="flex items-center gap-2 text-xs text-gray-500"><c.icon className={`w-3.5 h-3.5 ${c.color}`} />{c.label}</div>
          <div className="mt-2 text-xl font-semibold text-gray-900">{c.value}</div>
        </div>
      ))}
    </div>
  );
}

export function SidePanel({ panelMode, selectedReq, formData, setFormData, aiLoading, aiResult, onClose, onSave, onAiAction, onEdit, navigate }) {
  const title = panelMode === 'create' ? '新建需求' : panelMode === 'edit' ? '编辑需求' : '需求详情';
  const showForm = panelMode === 'create' || panelMode === 'edit';

  return (
    <div className="fixed right-0 top-0 h-full w-96 bg-white shadow-xl border-l border-gray-200 z-40 overflow-y-auto">
      <div className="sticky top-0 bg-white border-b border-gray-100 px-5 py-4 flex items-center justify-between">
        <h3 className="font-semibold text-gray-800">{title}</h3>
        <button onClick={onClose} className="p-1 hover:bg-gray-100 rounded">
          <X className="w-5 h-5 text-gray-400" />
        </button>
      </div>

      <div className="p-5">
        {!showForm && selectedReq && (
          <RequirementView selectedReq={selectedReq} aiLoading={aiLoading} aiResult={aiResult} onAiAction={onAiAction} onEdit={onEdit} navigate={navigate} />
        )}
        {showForm && <RequirementForm formData={formData} setFormData={setFormData} onSave={onSave} onCancel={onClose} />}
      </div>
    </div>
  );
}

function RequirementView({ selectedReq, aiLoading, aiResult, onAiAction, onEdit, navigate }) {
  return (
    <div className="space-y-4">
      <div>
        <h4 className="text-lg font-semibold text-gray-800">{selectedReq.title}</h4>
        <div className="flex items-center gap-2 mt-2">
          <ConfigBadge config={typeConfig} labels={typeLabels} value={selectedReq.type} />
          <ConfigBadge config={statusConfig} labels={statusLabels} value={selectedReq.status} />
          <span className={`text-xs font-medium ${priorityConfig[selectedReq.priority]?.color}`}>
            优先级: {priorityConfig[selectedReq.priority]?.label}
          </span>
        </div>
      </div>
      <div>
        <label className="block text-xs font-medium text-gray-500 mb-1">描述</label>
        <p className="text-sm text-gray-700">{selectedReq.description || '暂无描述'}</p>
      </div>
      <div className="rounded-xl border border-indigo-100 bg-indigo-50/50 p-3 space-y-2">
        <div className="flex items-center gap-2 text-sm font-medium text-indigo-700"><Target className="w-4 h-4" />Business Analysis</div>
        <div className="grid grid-cols-1 gap-2 text-xs text-gray-600">
          {BA_FIELDS.map((field) => <BaField key={field.key} req={selectedReq} field={field} />)}
        </div>
        {selectedReq.value_outcome && (
          <button
            onClick={() => navigate(`/value-map?outcome=${encodeURIComponent(selectedReq.value_outcome)}`)}
            className="mt-2 inline-flex items-center gap-1.5 text-xs text-indigo-600 hover:text-indigo-800 font-medium"
          >
            <Link2 className="w-3.5 h-3.5" /> 查看对应价值地图
          </button>
        )}
      </div>
      <div className="flex gap-2">
        <button
          onClick={onEdit}
          className="flex-1 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 transition-colors"
        >
          编辑
        </button>
      </div>

      <div className="border-t border-gray-100 pt-4">
        <h5 className="text-sm font-medium text-gray-700 mb-3">AI 操作</h5>
        <div className="flex flex-col gap-2">
          <AiActionButton action="clarify" onAiAction={onAiAction} selectedReq={selectedReq} />
          <AiActionButton action="split" onAiAction={onAiAction} selectedReq={selectedReq} />
          <AiActionButton action="brainstorm" onAiAction={onAiAction} selectedReq={selectedReq} />
        </div>
      </div>

      {aiLoading && (
        <div className="border-t border-gray-100 pt-4">
          <div className="flex items-center gap-2 text-sm text-gray-500">
            <div className="w-4 h-4 border-2 border-indigo-500 border-t-transparent rounded-full animate-spin" />
            AI分析中...
          </div>
        </div>
      )}
      {aiResult && (
        <div className="border-t border-gray-100 pt-4">
          <h5 className="text-sm font-medium text-gray-700 mb-2">{aiResult.label} 结果</h5>
          <div className="bg-gray-50 rounded-lg p-3 text-sm text-gray-700 whitespace-pre-wrap">{aiResult.content}</div>
        </div>
      )}
    </div>
  );
}

function AiActionButton({ action, selectedReq, onAiAction }) {
  const styles = {
    clarify: 'bg-blue-50 text-blue-700 hover:bg-blue-100',
    split: 'bg-purple-50 text-purple-700 hover:bg-purple-100',
    brainstorm: 'bg-amber-50 text-amber-700 hover:bg-amber-100',
  };
  const icons = { clarify: Sparkles, split: Split, brainstorm: Lightbulb };
  const Icon = icons[action];
  const label = AI_ACTIONS[action].label;
  return (
    <button onClick={() => onAiAction(action, selectedReq)} className={`flex items-center gap-2 px-3 py-2 text-sm rounded-lg transition-colors ${styles[action]}`}>
      <Icon className="w-4 h-4" /> {label}
    </button>
  );
}

function BaField({ req, field }) {
  return (
    <div><span className="text-gray-400">{field.label}：</span>{req[field.key] || field.fallback}</div>
  );
}

export function RequirementForm({ formData, setFormData, onSave, onCancel }) {
  return (
    <div className="space-y-4">
      <div>
        <label className="block text-sm font-medium text-gray-700 mb-1">标题</label>
        <input
          type="text"
          value={formData.title}
          onChange={(e) => setFormData({ ...formData, title: e.target.value })}
          placeholder="请输入需求标题"
          className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none text-sm"
        />
      </div>
      <div>
        <label className="block text-sm font-medium text-gray-700 mb-1">类型</label>
        <select value={formData.type} onChange={(e) => setFormData({ ...formData, type: e.target.value })} className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none text-sm">
          {requirementTypeOptions.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
        </select>
      </div>
      <div>
        <label className="block text-sm font-medium text-gray-700 mb-1">优先级</label>
        <select value={formData.priority} onChange={(e) => setFormData({ ...formData, priority: e.target.value })} className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none text-sm">
          <option value="high">高</option>
          <option value="medium">中</option>
          <option value="low">低</option>
        </select>
      </div>
      <div>
        <label className="block text-sm font-medium text-gray-700 mb-1">描述</label>
        <textarea
          value={formData.description}
          onChange={(e) => setFormData({ ...formData, description: e.target.value })}
          placeholder="请输入需求描述"
          rows={4}
          className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none text-sm resize-none"
        />
      </div>
      <div className="border-t border-gray-100 pt-4 space-y-3">
        <div className="flex items-center gap-2 text-sm font-medium text-gray-700"><Target className="w-4 h-4 text-indigo-500" />价值与 BA 信息</div>
        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1">业务价值</label>
          <textarea value={formData.business_value} onChange={(e) => setFormData({ ...formData, business_value: e.target.value })} placeholder="说明为什么值得做" rows={2} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm resize-none" />
        </div>
        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1">价值目标</label>
          <input value={formData.value_outcome} onChange={(e) => setFormData({ ...formData, value_outcome: e.target.value })} placeholder="如：提升转化率" className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm" />
        </div>
        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1">衡量指标</label>
          <input value={formData.value_metric} onChange={(e) => setFormData({ ...formData, value_metric: e.target.value })} placeholder="如：下单转化率" className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm" />
        </div>
        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1">干系人/用户角色</label>
          <input value={formData.stakeholder} onChange={(e) => setFormData({ ...formData, stakeholder: e.target.value })} placeholder="如：采购经理" className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm" />
        </div>
        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1">验收标准</label>
          <textarea value={formData.acceptance_criteria} onChange={(e) => setFormData({ ...formData, acceptance_criteria: e.target.value })} placeholder="价值验证或验收条件" rows={2} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm resize-none" />
        </div>
      </div>
      <div className="flex gap-2 pt-2">
        <button onClick={onCancel} className="flex-1 py-2 text-sm border border-gray-300 text-gray-700 rounded-lg hover:bg-gray-50 transition-colors">取消</button>
        <button onClick={onSave} className="flex-1 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 transition-colors">保存</button>
      </div>
    </div>
  );
}
