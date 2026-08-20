import {
  AlertTriangle, Bot, CheckCircle2, Edit3, HelpCircle, Lightbulb,
  Plus, Target, Trash2, X, Save, Sparkles,
} from 'lucide-react';
import {
  CATEGORY_COLORS, CATEGORY_LABELS, STATUS_COLORS, STATUS_LABELS, WHY_COLORS,
  type CorrectiveAction, type FiveWhysAnalysis, type WhyStep,
} from './constants';

export function AnalysisDetail({ detailData, aiSuggestion, aiLoading, editingWhy, setEditingWhy, whyQuestion, setWhyQuestion, whyAnswer, setWhyAnswer, onDelete, onAISuggest, onAddWhyStep, onUpdateWhyStep, onMarkRootCause, onUpdateAction, onOpenActionForm, onCloseSuggestion }: {
  detailData: FiveWhysAnalysis | null;
  aiSuggestion: { level: number; suggestion: string } | null;
  aiLoading: boolean;
  editingWhy: string | number | null;
  setEditingWhy: (value: string | number | null) => void;
  whyQuestion: string;
  setWhyQuestion: (value: string) => void;
  whyAnswer: string;
  setWhyAnswer: (value: string) => void;
  onDelete: (id: string | number) => void;
  onAISuggest: (analysisId: string | number) => void;
  onAddWhyStep: (analysisId: string | number) => void;
  onUpdateWhyStep: (analysisId: string | number, stepId: string | number) => void;
  onMarkRootCause: (analysisId: string | number, stepId: string | number, isRoot: boolean) => void;
  onUpdateAction: (analysisId: string | number, actionId: string | number, status: string) => void;
  onOpenActionForm: () => void;
  onCloseSuggestion: () => void;
}) {
  if (!detailData) {
    return (
      <div className="lg:col-span-2">
        <div className="text-center py-12 text-gray-500 bg-white dark:bg-gray-800 rounded-xl border border-gray-200 dark:border-gray-700">
          <HelpCircle className="w-12 h-12 mx-auto mb-3 opacity-40" />
          <p>选择一个分析查看详情</p>
        </div>
      </div>
    );
  }

  return (
    <div className="lg:col-span-2">
      <div className="bg-white dark:bg-gray-800 rounded-xl border border-gray-200 dark:border-gray-700 p-5 space-y-6">
        <div className="flex items-start justify-between">
          <div>
            <h2 className="text-lg font-semibold text-gray-800 dark:text-gray-100">{detailData.title}</h2>
            <span className={`inline-flex items-center px-2 py-0.5 rounded-full text-xs mt-1 ${STATUS_COLORS[detailData.status] || ''}`}>{STATUS_LABELS[detailData.status] || detailData.status}</span>
          </div>
          <button onClick={() => onDelete(detailData.id)} className="p-1.5 text-gray-400 hover:text-red-600 rounded"><Trash2 className="w-4 h-4" /></button>
        </div>

        <div className="bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg p-4">
          <h3 className="text-sm font-semibold text-red-800 dark:text-red-300 mb-1 flex items-center gap-1.5"><AlertTriangle className="w-4 h-4" />问题描述</h3>
          <p className="text-sm text-red-700 dark:text-red-200">{detailData.problem_statement}</p>
          {detailData.occurrence_context && <p className="text-xs text-red-600 dark:text-red-300 mt-2">情境: {detailData.occurrence_context}</p>}
        </div>

        <WhyChain
          detailData={detailData}
          aiSuggestion={aiSuggestion}
          aiLoading={aiLoading}
          editingWhy={editingWhy}
          setEditingWhy={setEditingWhy}
          whyQuestion={whyQuestion}
          setWhyQuestion={setWhyQuestion}
          whyAnswer={whyAnswer}
          setWhyAnswer={setWhyAnswer}
          onAISuggest={onAISuggest}
          onAddWhyStep={onAddWhyStep}
          onUpdateWhyStep={onUpdateWhyStep}
          onMarkRootCause={onMarkRootCause}
          onCloseSuggestion={onCloseSuggestion}
        />

        {detailData.root_cause_summary && (
          <div className="bg-amber-50 dark:bg-amber-900/20 border border-amber-200 dark:border-amber-800 rounded-lg p-4">
            <h3 className="text-sm font-semibold text-amber-800 dark:text-amber-300 mb-1 flex items-center gap-1.5"><Lightbulb className="w-4 h-4" />根本原因</h3>
            <p className="text-sm text-amber-700 dark:text-amber-200">{detailData.root_cause_summary}</p>
            {detailData.root_cause_category && (
              <span className={`inline-flex items-center mt-2 px-2 py-0.5 rounded text-xs ${CATEGORY_COLORS[detailData.root_cause_category] || ''}`}>{CATEGORY_LABELS[detailData.root_cause_category]}</span>
            )}
          </div>
        )}

        <ActionSection actions={detailData.actions} onUpdateAction={(actionId, status) => onUpdateAction(detailData.id, actionId, status)} onOpenActionForm={onOpenActionForm} />
      </div>
    </div>
  );
}

function WhyChain({ detailData, aiSuggestion, aiLoading, editingWhy, setEditingWhy, whyQuestion, setWhyQuestion, whyAnswer, setWhyAnswer, onAISuggest, onAddWhyStep, onUpdateWhyStep, onMarkRootCause, onCloseSuggestion }: {
  detailData: FiveWhysAnalysis;
  aiSuggestion: { level: number; suggestion: string } | null;
  aiLoading: boolean;
  editingWhy: string | number | null;
  setEditingWhy: (value: string | number | null) => void;
  whyQuestion: string;
  setWhyQuestion: (value: string) => void;
  whyAnswer: string;
  setWhyAnswer: (value: string) => void;
  onAISuggest: (analysisId: string | number) => void;
  onAddWhyStep: (analysisId: string | number) => void;
  onUpdateWhyStep: (analysisId: string | number, stepId: string | number) => void;
  onMarkRootCause: (analysisId: string | number, stepId: string | number, isRoot: boolean) => void;
  onCloseSuggestion: () => void;
}) {
  const chain = detailData.why_chain || [];
  return (
    <div>
      <div className="flex items-center justify-between mb-3">
        <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-200">为什么链</h3>
        <div className="flex gap-2">
          <button onClick={() => onAISuggest(detailData.id)} disabled={aiLoading} className="flex items-center gap-1 px-2.5 py-1 text-xs bg-purple-100 text-purple-700 rounded-lg hover:bg-purple-200 disabled:opacity-50">
            <Sparkles className="w-3.5 h-3.5" /> {aiLoading ? '思考中...' : 'AI建议'}
          </button>
          <button onClick={() => onAddWhyStep(detailData.id)} className="flex items-center gap-1 px-2.5 py-1 text-xs bg-indigo-600 text-white rounded-lg hover:bg-indigo-700">
            <Plus className="w-3.5 h-3.5" /> 添加层级
          </button>
        </div>
      </div>

      {aiSuggestion && (
        <div className="mb-3 bg-purple-50 dark:bg-purple-900/20 border border-purple-200 dark:border-purple-800 rounded-lg p-3 flex items-start gap-2">
          <Bot className="w-5 h-5 text-purple-600 shrink-0 mt-0.5" />
          <div>
            <p className="text-sm text-purple-800 dark:text-purple-200 font-medium">AI建议第{aiSuggestion.level}问:</p>
            <p className="text-sm text-purple-700 dark:text-purple-300">{aiSuggestion.suggestion}</p>
          </div>
          <button onClick={onCloseSuggestion} className="text-purple-400 hover:text-purple-600 shrink-0"><X className="w-4 h-4" /></button>
        </div>
      )}

      <div className="space-y-2">
        {chain.map((step, idx) => (
          <WhyStepRow
            key={step.id}
            step={step}
            idx={idx}
            total={chain.length}
            editing={editingWhy === step.id}
            whyQuestion={whyQuestion}
            setWhyQuestion={setWhyQuestion}
            whyAnswer={whyAnswer}
            setWhyAnswer={setWhyAnswer}
            onEdit={() => { setEditingWhy(step.id); setWhyQuestion(step.question); setWhyAnswer(step.answer || ''); }}
            onSave={() => onUpdateWhyStep(detailData.id, step.id)}
            onCancel={() => setEditingWhy(null)}
            onMarkRootCause={() => onMarkRootCause(detailData.id, step.id, step.is_root_cause)}
          />
        ))}
      </div>
    </div>
  );
}

function WhyStepRow({ step, idx, total, editing, whyQuestion, setWhyQuestion, whyAnswer, setWhyAnswer, onEdit, onSave, onCancel, onMarkRootCause }: {
  step: WhyStep;
  idx: number;
  total: number;
  editing: boolean;
  whyQuestion: string;
  setWhyQuestion: (value: string) => void;
  whyAnswer: string;
  setWhyAnswer: (value: string) => void;
  onEdit: () => void;
  onSave: () => void;
  onCancel: () => void;
  onMarkRootCause: () => void;
}) {
  const isRoot = step.is_root_cause;
  const contentClass = isRoot ? 'bg-red-50 dark:bg-red-900/10 border border-red-200 dark:border-red-800' : 'bg-gray-50 dark:bg-gray-900 border border-gray-200 dark:border-gray-700';

  return (
    <div className="relative flex gap-3">
      <WhyStepConnector step={step} idx={idx} isRoot={isRoot} showLine={idx < total - 1} />
      <div className={`flex-1 pb-3 ${contentClass} rounded-lg p-3`}>
        {editing ? (
          <WhyStepEditor whyQuestion={whyQuestion} setWhyQuestion={setWhyQuestion} whyAnswer={whyAnswer} setWhyAnswer={setWhyAnswer} onSave={onSave} onCancel={onCancel} />
        ) : (
          <WhyStepView step={step} isRoot={isRoot} onEdit={onEdit} onMarkRootCause={onMarkRootCause} />
        )}
      </div>
    </div>
  );
}

function WhyStepConnector({ step, idx, isRoot, showLine }: {
  step: WhyStep;
  idx: number;
  isRoot: boolean;
  showLine: boolean;
}) {
  return (
    <div className="flex flex-col items-center">
      <div
        className={`w-8 h-8 rounded-full flex items-center justify-center text-white font-bold text-sm shrink-0 ${isRoot ? 'bg-red-500 ring-2 ring-red-300' : ''}`}
        style={{ backgroundColor: isRoot ? undefined : WHY_COLORS[idx % WHY_COLORS.length] }}
      >
        {step.level}
      </div>
      {showLine && <div className="w-0.5 flex-1 bg-gray-300 dark:bg-gray-600 my-1" />}
    </div>
  );
}

function WhyStepEditor({ whyQuestion, setWhyQuestion, whyAnswer, setWhyAnswer, onSave, onCancel }: {
  whyQuestion: string;
  setWhyQuestion: (value: string) => void;
  whyAnswer: string;
  setWhyAnswer: (value: string) => void;
  onSave: () => void;
  onCancel: () => void;
}) {
  return (
    <div className="space-y-2">
      <input value={whyQuestion} onChange={e => setWhyQuestion(e.target.value)} className="w-full border border-gray-300 dark:border-gray-600 rounded px-2 py-1 text-sm bg-white dark:bg-gray-800 dark:text-gray-200" placeholder="为什么...？" />
      <textarea value={whyAnswer} onChange={e => setWhyAnswer(e.target.value)} rows={2} className="w-full border border-gray-300 dark:border-gray-600 rounded px-2 py-1 text-sm bg-white dark:bg-gray-800 dark:text-gray-200" placeholder="因为..." />
      <div className="flex gap-2">
        <button onClick={onSave} className="flex items-center gap-1 px-2 py-1 text-xs bg-indigo-600 text-white rounded"><Save className="w-3 h-3" /> 保存</button>
        <button onClick={onCancel} className="px-2 py-1 text-xs text-gray-600 dark:text-gray-300 rounded">取消</button>
      </div>
    </div>
  );
}

function WhyStepView({ step, isRoot, onEdit, onMarkRootCause }: {
  step: WhyStep;
  isRoot: boolean;
  onEdit: () => void;
  onMarkRootCause: () => void;
}) {
  return (
    <>
      <div className="flex items-start justify-between">
        <div>
          <p className="text-sm font-medium text-gray-800 dark:text-gray-200">{step.question}</p>
          {step.answer ? (
            <p className="text-sm text-gray-600 dark:text-gray-400 mt-1">{step.answer}</p>
          ) : (
            <p className="text-sm text-gray-400 mt-1 italic">尚未回答</p>
          )}
        </div>
        <div className="flex gap-1">
          <button onClick={onEdit} className="p-1 text-gray-400 hover:text-indigo-600"><Edit3 className="w-3.5 h-3.5" /></button>
          <button onClick={onMarkRootCause} className={`p-1 rounded ${isRoot ? 'text-red-600 bg-red-100' : 'text-gray-400 hover:text-red-600'}`} title="标记为根因">
            <Target className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>
      {step.evidence && <p className="text-xs text-gray-500 mt-1">证据: {step.evidence}</p>}
      {step.ai_suggested && <span className="text-xs text-purple-500 mt-1 inline-block">🤖 AI建议</span>}
      {isRoot && <div className="mt-2 flex items-center gap-1 text-xs text-red-700 dark:text-red-400 font-medium"><Target className="w-3.5 h-3.5" /> 根本原因</div>}
    </>
  );
}

function ActionSection({ actions, onUpdateAction, onOpenActionForm }: {
  actions?: CorrectiveAction[];
  onUpdateAction: (actionId: string | number, status: string) => void;
  onOpenActionForm: () => void;
}) {
  return (
    <div>
      <div className="flex items-center justify-between mb-3">
        <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-200">纠正措施</h3>
        <button onClick={onOpenActionForm} className="flex items-center gap-1 px-2.5 py-1 text-xs bg-emerald-600 text-white rounded-lg hover:bg-emerald-700">
          <Plus className="w-3.5 h-3.5" /> 添加措施
        </button>
      </div>
      {actions && actions.length > 0 ? (
        <div className="space-y-2">
          {actions.map(action => (
            <ActionItem key={action.id} action={action} onUpdateAction={onUpdateAction} />
          ))}
        </div>
      ) : (
        <p className="text-sm text-gray-400 text-center py-4">暂无纠正措施</p>
      )}
    </div>
  );
}

function ActionItem({ action, onUpdateAction }: {
  action: CorrectiveAction;
  onUpdateAction: (actionId: string | number, status: string) => void;
}) {
  const done = action.status === 'done';
  return (
    <div className="flex items-center gap-3 bg-gray-50 dark:bg-gray-900 rounded-lg p-3 border border-gray-200 dark:border-gray-700">
      <button onClick={() => onUpdateAction(action.id, done ? 'pending' : 'done')} className={`shrink-0 ${done ? 'text-emerald-600' : 'text-gray-400 hover:text-emerald-500'}`}>
        <CheckCircle2 className="w-5 h-5" />
      </button>
      <div className="flex-1 min-w-0">
        <p className={`text-sm ${done ? 'line-through text-gray-400' : 'text-gray-800 dark:text-gray-200'}`}>{action.title}</p>
        {action.description && <p className="text-xs text-gray-500 dark:text-gray-400 mt-0.5">{action.description}</p>}
      </div>
      <div className="flex items-center gap-2">
        <span className={`text-xs px-1.5 py-0.5 rounded ${action.priority === 'high' ? 'bg-red-100 text-red-700' : action.priority === 'medium' ? 'bg-amber-100 text-amber-700' : 'bg-gray-100 text-gray-600'}`}>{action.priority}</span>
        {action.due_date && <span className="text-xs text-gray-400">{action.due_date}</span>}
        {action.target_why_level && <span className="text-xs text-indigo-500">→第{action.target_why_level}问</span>}
      </div>
    </div>
  );
}
