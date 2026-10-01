import { useState, useEffect, type FormEvent } from 'react';
import { useSearchParams } from 'react-router-dom';
import { TestTube2, Plus, Search, Filter, X, Sparkles, ChevronDown, Eye, FileText } from 'lucide-react';
import { testCasesApi, workItemsApi } from '../api/client';
import { useDraftReview } from '../features/test-drafts/useDraftReview';
import { DraftReviewPanel } from '../features/test-drafts/DraftReviewPanel';

type DraftSummary = {
  id: string;
  test_type: string;
  accepted: boolean | null;
  created_at: string;
  payload?: { test_cases?: Array<{ title?: string }> };
};


type TestCase = {
  id: number | string;
  title: string;
  type: string;
  status: string;
  priority: string;
  requirement_title?: string;
  requirement_id?: number | string | null;
  work_item_id?: string | null;
  steps?: string | null;
  expected?: string;
  expected_result?: string | null;
  covered_acceptance_item_ids?: string[];
};

type Requirement = { id: number | string; title: string };

// JR-M08: 需求已并入事项，关联需求读取 requirement_kind 非空的工作事项。
async function loadRequirementItems(projectId: string) {
  const res = await workItemsApi.list({ project_id: projectId });
  return (res.data || [])
    .filter((item: { requirement_kind?: string | null }) => item.requirement_kind)
    .map((item: { id: string; title: string }) => ({ id: item.id, title: item.title }));
}

const mockTestCases: TestCase[] = [
  { id: 1, title: '用户注册-邮箱正常流程', type: '功能测试', status: '通过', priority: 'high', requirement_title: '用户注册功能', steps: '1. 打开注册页面\n2. 输入有效邮箱\n3. 输入密码\n4. 点击注册\n5. 验证注册成功', expected: '注册成功，跳转到首页' },
  { id: 2, title: '用户注册-邮箱格式错误', type: '功能测试', status: '通过', priority: 'medium', requirement_title: '用户注册功能', steps: '1. 打开注册页面\n2. 输入无效邮箱\n3. 点击注册', expected: '提示邮箱格式错误' },
  { id: 3, title: '用户登录-密码错误锁定', type: '功能测试', status: '失败', priority: 'high', requirement_title: '用户登录功能', steps: '1. 输入正确用户名\n2. 连续输入5次错误密码\n3. 验证账户锁定', expected: '账户锁定15分钟' },
  { id: 4, title: '并发登录性能测试', type: '性能测试', status: '未执行', priority: 'high', requirement_title: '系统性能要求', steps: '1. 配置100并发用户\n2. 执行登录操作\n3. 记录响应时间', expected: '平均响应时间<500ms' },
  { id: 5, title: 'XSS注入防护测试', type: '安全测试', status: '通过', priority: 'high', requirement_title: '权限控制', steps: '1. 在输入框注入脚本\n2. 提交表单\n3. 验证脚本未执行', expected: '脚本被过滤或转义' },
  { id: 6, title: '数据导出-大数据量', type: '性能测试', status: '未执行', priority: 'medium', requirement_title: '报表导出', steps: '1. 选择10万条数据\n2. 点击导出\n3. 验证导出文件', expected: '30秒内完成导出' },
  { id: 7, title: 'SSO单点登录集成', type: '集成测试', status: '阻塞', priority: 'high', requirement_title: '用户登录功能', steps: '1. 配置SSO\n2. 跳转认证\n3. 回调验证', expected: '成功获取用户信息' },
];

const mockRequirements: Requirement[] = [
  { id: 1, title: '用户注册功能' },
  { id: 2, title: '用户登录功能' },
  { id: 3, title: '权限控制' },
  { id: 4, title: '系统性能要求' },
  { id: 5, title: '报表导出' },
];

const testCaseStatusOptions = [
  { value: 'passed', label: '通过', className: 'bg-green-100 text-green-700' },
  { value: 'failed', label: '失败', className: 'bg-red-100 text-red-700' },
  { value: 'draft', label: '草稿', className: 'bg-gray-100 text-gray-600' },
  { value: 'ready', label: '就绪', className: 'bg-blue-100 text-blue-700' },
  { value: 'blocked', label: '阻塞', className: 'bg-orange-100 text-orange-700' },
  { value: 'skipped', label: '跳过', className: 'bg-slate-100 text-slate-700' },
];

const testCaseTypeOptions = [
  { value: 'functional', label: '功能测试', className: 'bg-blue-100 text-blue-700' },
  { value: 'performance', label: '性能测试', className: 'bg-purple-100 text-purple-700' },
  { value: 'security', label: '安全测试', className: 'bg-red-100 text-red-700' },
  { value: 'integration', label: '集成测试', className: 'bg-teal-100 text-teal-700' },
  { value: 'api', label: 'API测试', className: 'bg-cyan-100 text-cyan-700' },
  { value: 'usability', label: '可用性测试', className: 'bg-amber-100 text-amber-700' },
];

const statusConfig: Record<string, string> = Object.fromEntries(testCaseStatusOptions.map((option) => [option.value, option.className]));
const statusLabels: Record<string, string> = Object.fromEntries(testCaseStatusOptions.map((option) => [option.value, option.label]));
const typeConfig: Record<string, string> = Object.fromEntries(testCaseTypeOptions.map((option) => [option.value, option.className]));
const typeLabels: Record<string, string> = Object.fromEntries(testCaseTypeOptions.map((option) => [option.value, option.label]));

const PRIORITY_STYLE: Record<string, string> = { high: 'text-red-500', medium: 'text-yellow-500', low: 'text-green-500' };
const PRIORITY_LABEL: Record<string, string> = { high: '高', medium: '中', low: '低' };

function resolveRequirementTitle(testCase: TestCase, requirements: Requirement[]) {
  if (testCase.requirement_title) return testCase.requirement_title;
  const found = requirements.find((r) => String(r.id) === String(testCase.work_item_id ?? testCase.requirement_id));
  return found?.title || '-';
}

type CreateFormData = {
  title: string;
  type: string;
  priority: string;
  requirement_id: string;
  steps: string;
  expected_result: string;
};

const emptyForm: CreateFormData = { title: '', type: 'functional', priority: 'medium', requirement_id: '', steps: '', expected_result: '' };

export default function TestCases() {
  const [testCases, setTestCases] = useState<TestCase[]>(mockTestCases);
  const [requirements, setRequirements] = useState<Requirement[]>(mockRequirements);
  const [searchQuery, setSearchQuery] = useState('');
  const [filterStatus, setFilterStatus] = useState('');
  const [filterType, setFilterType] = useState('');
  const [showCreateForm, setShowCreateForm] = useState(false);
  const [showDetail, setShowDetail] = useState<TestCase | null>(null);
  const [showAiDialog, setShowAiDialog] = useState(false);
  const [aiGenReqId, setAiGenReqId] = useState('');
  const [aiGenType, setAiGenType] = useState('functional');
  const [aiGenerated, setAiGenerated] = useState<TestCase[]>([]);
  const [aiError, setAiError] = useState('');
  const [aiLoading, setAiLoading] = useState(false);
  const [pendingDrafts, setPendingDrafts] = useState<DraftSummary[]>([]);
  const [highlightIds, setHighlightIds] = useState<Set<string>>(new Set());
  const [formData, setFormData] = useState<CreateFormData>(emptyForm);
  const [searchParams, setSearchParams] = useSearchParams();

  const openDraftForReview = async (draftId: string) => {
    setAiError('');
    await review.load(draftId);
    if (review.draftId === draftId || review.error === '') {
      setShowAiDialog(true);
    }
  };

  const loadPendingDrafts = async () => {
    const projectId = localStorage.getItem('selectedProjectId');
    if (!projectId) {
      setPendingDrafts([]);
      return;
    }
    try {
      const res = await testCasesApi.listDrafts({ project_id: projectId, pending_only: true });
      setPendingDrafts(Array.isArray(res.data) ? res.data : []);
    } catch {
      setPendingDrafts([]); // never fabricate drafts when the request fails
    }
  };

  useEffect(() => {
    const load = async () => {
      const projectId = localStorage.getItem('selectedProjectId');
      try {
        const res = await testCasesApi.list((projectId || undefined) as string);
        if (res.data?.length) setTestCases(res.data);
      } catch { /* keep mock test cases */ }
      if (projectId) {
        try {
          const reqs = await loadRequirementItems(projectId);
          if (reqs.length) setRequirements(reqs);
        } catch { /* keep mock requirements */ }
      }
      await loadPendingDrafts();
    };
    load();
     
  }, []);

  // Deep link: /test-cases?draft_id=... reopens the persisted draft.
  useEffect(() => {
    const draftId = searchParams.get('draft_id');
    if (!draftId) return;
    setSearchParams({}, { replace: true });
    void openDraftForReview(draftId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchParams]);

  const filtered = testCases.filter((tc) => {
    if (searchQuery && !tc.title.includes(searchQuery)) return false;
    if (filterStatus && tc.status !== filterStatus) return false;
    if (filterType && tc.type !== filterType) return false;
    return true;
  });

  const handleCreate = async (e: FormEvent) => {
    e.preventDefault();
    const projectId = localStorage.getItem('selectedProjectId');
    if (!projectId) {
      setShowCreateForm(false);
      return;
    }

    const payload = {
      project_id: projectId,
      work_item_id: formData.requirement_id || null,
      title: formData.title,
      type: formData.type,
      priority: formData.priority,
      steps: formData.steps || null,
      expected_result: formData.expected_result || null,
    };

    try {
      const res = await testCasesApi.create(payload);
      setTestCases([res.data, ...testCases]);
    } catch {
      setTestCases([{ ...payload, id: Date.now(), status: 'draft' }, ...testCases]);
    }
    setShowCreateForm(false);
    setFormData(emptyForm);
  };

  const reloadCases = async () => {
    try {
      const res = await testCasesApi.list((localStorage.getItem('selectedProjectId') || undefined) as string);
      if (res.data) setTestCases(res.data);
    } catch { /* keep current list */ }
    await loadPendingDrafts();
  };

  const review = useDraftReview(reloadCases);

  const handleAdoptDecision = (caseIds: string[]) => {
    // Success state comes only from the backend receipt ids.
    setHighlightIds(new Set(caseIds));
  };

  const handleAiGenerate = async () => {
    setAiLoading(true);
    setAiError('');
    try {
      const res = await testCasesApi.generateDraft({
        requirement_id: aiGenReqId || null,
        test_type: aiGenType,
      });
      const draft = res.data;
      await review.load(draft.id);
      await loadPendingDrafts();
    } catch {
      setAiError('AI 草稿生成失败，请稍后重试');
      setAiGenerated([]);
    }
    setAiLoading(false);
  };

  const handleAdoptDecisionWrapper = async (decision: { adoptedCaseIds: string[] } | null) => {
    if (decision) handleAdoptDecision(decision.adoptedCaseIds);
  };

  const closeAiDialog = () => {
    setShowAiDialog(false);
    setAiGenerated([]);
    setAiError('');
    review.reset();
  };

  return (
    <div>
      <div className="flex items-center justify-between mb-6">
        <div>
          <h1 className="text-xl font-bold text-gray-800">测试管理</h1>
          <p className="text-sm text-gray-500 mt-1">管理和跟踪测试用例</p>
        </div>
        <div className="flex items-center gap-3">
          <button onClick={() => setShowAiDialog(true)} className="flex items-center gap-2 bg-purple-600 text-white px-4 py-2.5 rounded-lg hover:bg-purple-700 transition-colors text-sm font-medium">
            <Sparkles className="w-4 h-4" />
            AI生成测试用例
          </button>
          <button onClick={() => setShowCreateForm(true)} className="flex items-center gap-2 bg-indigo-600 text-white px-4 py-2.5 rounded-lg hover:bg-indigo-700 transition-colors text-sm font-medium">
            <Plus className="w-4 h-4" />
            新建用例
          </button>
        </div>
      </div>

      {/* Filters */}
      <div className="flex items-center gap-3 mb-4">
        <div className="relative flex-1">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-400" />
          <input type="text" value={searchQuery} onChange={(e) => setSearchQuery(e.target.value)} placeholder="搜索测试用例..." className="w-full pl-10 pr-4 py-2 border border-gray-200 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none text-sm" />
        </div>
        <select value={filterStatus} onChange={(e) => setFilterStatus(e.target.value)} className="px-3 py-2 border border-gray-200 rounded-lg text-sm text-gray-600 outline-none">
          <option value="">全部状态</option>
          {Object.keys(statusConfig).map((s) => <option key={s} value={s}>{s}</option>)}
        </select>
        <select value={filterType} onChange={(e) => setFilterType(e.target.value)} className="px-3 py-2 border border-gray-200 rounded-lg text-sm text-gray-600 outline-none">
          <option value="">全部类型</option>
          {Object.keys(typeConfig).map((t) => <option key={t} value={t}>{t}</option>)}
        </select>
      </div>

      {/* Pending AI drafts: persisted, project-scoped, resumable review */}
      {pendingDrafts.length > 0 && (
        <div className="bg-purple-50 border border-purple-100 rounded-xl p-4 mb-6">
          <div className="flex items-center gap-2 mb-2 text-sm font-medium text-purple-700">
            <FileText className="w-4 h-4" />
            {pendingDrafts.length} 份 AI 用例草稿待处理
          </div>
          <div className="flex flex-wrap gap-2">
            {pendingDrafts.map((draft) => (
              <button
                key={draft.id}
                onClick={() => void openDraftForReview(draft.id)}
                data-testid={`pending-draft-${draft.id}`}
                className="bg-white border border-purple-200 text-purple-700 px-3 py-1.5 rounded-lg text-xs hover:bg-purple-100 transition-colors"
              >
                草稿 · {draft.test_type} · {draft.payload?.test_cases?.length ?? 0} 条 · 继续审阅
              </button>
            ))}
          </div>
        </div>
      )}

      {/* Table */}
      <div className="bg-white rounded-xl shadow-sm border border-gray-100 overflow-hidden">
        <table className="w-full">
          <thead>
            <tr className="bg-gray-50 border-b border-gray-100">
              <th className="text-left p-4 text-xs font-medium text-gray-500 uppercase">用例名称</th>
              <th className="text-left p-4 text-xs font-medium text-gray-500 uppercase">类型</th>
              <th className="text-left p-4 text-xs font-medium text-gray-500 uppercase">状态</th>
              <th className="text-left p-4 text-xs font-medium text-gray-500 uppercase">优先级</th>
              <th className="text-left p-4 text-xs font-medium text-gray-500 uppercase">关联需求</th>
              <th className="text-left p-4 text-xs font-medium text-gray-500 uppercase">操作</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-50">
            {filtered.map((tc) => (
              <TestCaseRow
                key={tc.id}
                tc={tc}
                requirements={requirements}
                onView={setShowDetail}
                highlighted={highlightIds.has(String(tc.id))}
              />
            ))}
          </tbody>
        </table>
        {filtered.length === 0 && (
          <div className="text-center py-12 text-gray-400 text-sm">暂无测试用例</div>
        )}
      </div>

      {showDetail && (
        <TestCaseDetailModal testCase={showDetail} requirements={requirements} onClose={() => setShowDetail(null)} />
      )}

      {showCreateForm && (
        <TestCaseCreateModal
          formData={formData}
          setFormData={setFormData}
          requirements={requirements}
          onClose={() => setShowCreateForm(false)}
          onSubmit={handleCreate}
        />
      )}

      {showAiDialog && (
        <AiGenerateDialog
          requirements={requirements}
          aiGenReqId={aiGenReqId}
          setAiGenReqId={setAiGenReqId}
          aiGenType={aiGenType}
          setAiGenType={setAiGenType}
          aiLoading={aiLoading}
          aiError={aiError}
          aiGenerated={aiGenerated}
          onGenerate={handleAiGenerate}
          review={review}
          onDecision={handleAdoptDecisionWrapper}
          onClose={closeAiDialog}
        />
      )}
    </div>
  );
}

function Badge({ config, label }: { config?: string; label: string }) {
  return <span className={`text-xs px-2 py-0.5 rounded-full ${config || 'bg-gray-100 text-gray-600'}`}>{label}</span>;
}

function PriorityBadge({ priority }: { priority: string }) {
  return (
    <span className={`text-xs font-medium ${PRIORITY_STYLE[priority] || 'text-green-500'}`}>
      {PRIORITY_LABEL[priority] || '低'}
    </span>
  );
}

function TestCaseRow({ tc, requirements, onView, highlighted }: {
  tc: TestCase;
  requirements: Requirement[];
  onView: (tc: TestCase) => void;
  highlighted?: boolean;
}) {
  return (
    <tr className={`transition-colors ${highlighted ? 'bg-green-50 border-l-4 border-green-400' : 'hover:bg-gray-50'}`}>
      <td className="p-4 text-sm font-medium text-gray-800">{tc.title}</td>
      <td className="p-4"><Badge config={typeConfig[tc.type]} label={typeLabels[tc.type] || tc.type} /></td>
      <td className="p-4"><Badge config={statusConfig[tc.status]} label={statusLabels[tc.status] || tc.status} /></td>
      <td className="p-4"><PriorityBadge priority={tc.priority} /></td>
      <td className="p-4 text-sm text-gray-500">{resolveRequirementTitle(tc, requirements)}</td>
      <td className="p-4">
        <button onClick={() => onView(tc)} className="p-1 text-gray-400 hover:text-indigo-600 hover:bg-indigo-50 rounded transition-colors">
          <Eye className="w-4 h-4" />
        </button>
      </td>
    </tr>
  );
}

function TestCaseDetailModal({ testCase, requirements, onClose }: {
  testCase: TestCase;
  requirements: Requirement[];
  onClose: () => void;
}) {
  return (
    <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
      <div className="bg-white rounded-xl shadow-xl w-full max-w-lg mx-4 p-6">
        <div className="flex items-center justify-between mb-4">
          <h3 className="text-lg font-semibold text-gray-800">用例详情</h3>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600"><X className="w-5 h-5" /></button>
        </div>
        <div className="space-y-4">
          <div>
            <h4 className="text-base font-medium text-gray-800">{testCase.title}</h4>
            <div className="flex gap-2 mt-2">
              <span className={`text-xs px-2 py-0.5 rounded-full ${typeConfig[testCase.type]}`}>{typeLabels[testCase.type] || testCase.type}</span>
              <span className={`text-xs px-2 py-0.5 rounded-full ${statusConfig[testCase.status]}`}>{statusLabels[testCase.status] || testCase.status}</span>
            </div>
          </div>
          <div><label className="block text-xs font-medium text-gray-500 mb-1">关联需求</label><p className="text-sm text-gray-700">{resolveRequirementTitle(testCase, requirements)}</p></div>
          <div><label className="block text-xs font-medium text-gray-500 mb-1">测试步骤</label><pre className="text-sm text-gray-700 bg-gray-50 rounded-lg p-3 whitespace-pre-wrap">{testCase.steps}</pre></div>
          <div><label className="block text-xs font-medium text-gray-500 mb-1">预期结果</label><p className="text-sm text-gray-700 bg-gray-50 rounded-lg p-3">{testCase.expected_result || testCase.expected}</p></div>
          {testCase.covered_acceptance_item_ids && testCase.covered_acceptance_item_ids.length > 0 && <div><label className="block text-xs font-medium text-gray-500 mb-1">覆盖验收项</label><ul className="list-disc pl-5 text-sm text-gray-700">{testCase.covered_acceptance_item_ids.map((id) => <li key={id}>{id}</li>)}</ul></div>}
        </div>
      </div>
    </div>
  );
}

function TestCaseCreateModal({ formData, setFormData, requirements, onClose, onSubmit }: {
  formData: CreateFormData;
  setFormData: React.Dispatch<React.SetStateAction<CreateFormData>>;
  requirements: Requirement[];
  onClose: () => void;
  onSubmit: (e: FormEvent) => void;
}) {
  return (
    <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
      <div className="bg-white rounded-xl shadow-xl w-full max-w-lg mx-4 p-6 max-h-[90vh] overflow-y-auto">
        <div className="flex items-center justify-between mb-5">
          <h3 className="text-lg font-semibold text-gray-800">新建测试用例</h3>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600"><X className="w-5 h-5" /></button>
        </div>
        <form onSubmit={onSubmit} className="space-y-4">
          <div><label className="block text-sm font-medium text-gray-700 mb-1">用例名称</label><input type="text" value={formData.title} onChange={(e) => setFormData({ ...formData, title: e.target.value })} className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none text-sm" required /></div>
          <div className="grid grid-cols-2 gap-4">
            <div><label className="block text-sm font-medium text-gray-700 mb-1">类型</label><select value={formData.type} onChange={(e) => setFormData({ ...formData, type: e.target.value })} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm">{testCaseTypeOptions.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}</select></div>
            <div><label className="block text-sm font-medium text-gray-700 mb-1">优先级</label><select value={formData.priority} onChange={(e) => setFormData({ ...formData, priority: e.target.value })} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm"><option value="high">高</option><option value="medium">中</option><option value="low">低</option></select></div>
          </div>
          <div><label className="block text-sm font-medium text-gray-700 mb-1">关联需求</label><select value={formData.requirement_id} onChange={(e) => setFormData({ ...formData, requirement_id: e.target.value })} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm"><option value="">未关联</option>{requirements.map((req) => <option key={req.id} value={req.id}>{req.title}</option>)}</select></div>
          <div><label className="block text-sm font-medium text-gray-700 mb-1">测试步骤</label><textarea value={formData.steps} onChange={(e) => setFormData({ ...formData, steps: e.target.value })} rows={4} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm resize-none" placeholder="1. 步骤一&#10;2. 步骤二" /></div>
          <div><label className="block text-sm font-medium text-gray-700 mb-1">预期结果</label><textarea value={formData.expected_result} onChange={(e) => setFormData({ ...formData, expected_result: e.target.value })} rows={2} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm resize-none" /></div>
          <div className="flex justify-end gap-3 pt-2">
            <button type="button" onClick={onClose} className="px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 rounded-lg">取消</button>
            <button type="submit" className="px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700">创建</button>
          </div>
        </form>
      </div>
    </div>
  );
}

function AiGenerateDialog({
  requirements, aiGenReqId, setAiGenReqId, aiGenType, setAiGenType,
  aiLoading, aiError, aiGenerated, onGenerate, review, onDecision, onClose,
}: {
  requirements: Requirement[];
  aiGenReqId: string;
  setAiGenReqId: React.Dispatch<React.SetStateAction<string>>;
  aiGenType: string;
  setAiGenType: React.Dispatch<React.SetStateAction<string>>;
  aiLoading: boolean;
  aiError: string;
  aiGenerated: TestCase[];
  onGenerate: () => void;
  review: ReturnType<typeof useDraftReview>;
  onDecision: (decision: { adoptedCaseIds: string[] } | null) => void;
  onClose: () => void;
}) {

  return (
    <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
      <div className="bg-white rounded-xl shadow-xl w-full max-w-2xl mx-4 p-6 max-h-[90vh] overflow-y-auto">
        <div className="flex items-center justify-between mb-5">
          <h3 className="text-lg font-semibold text-gray-800 flex items-center gap-2"><Sparkles className="w-5 h-5 text-purple-500" /> AI生成测试用例</h3>
          <button onClick={onClose} aria-label="关闭草稿对话框" className="text-gray-400 hover:text-gray-600"><X className="w-5 h-5" /></button>
        </div>

        <div className="grid grid-cols-2 gap-4 mb-4">
          <div>
            <label htmlFor="ai-gen-requirement" className="block text-sm font-medium text-gray-700 mb-1">选择需求</label>
            <select id="ai-gen-requirement" value={aiGenReqId} onChange={(e) => setAiGenReqId(e.target.value)} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm">
              <option value="">请选择需求</option>
              {requirements.map((r) => <option key={r.id} value={r.id}>{r.title}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="ai-gen-test-type" className="block text-sm font-medium text-gray-700 mb-1">测试类型</label>
            <select id="ai-gen-test-type" value={aiGenType} onChange={(e) => setAiGenType(e.target.value)} className="w-full px-3 py-2 border border-gray-300 rounded-lg outline-none text-sm">
              {testCaseTypeOptions.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
            </select>
          </div>
        </div>

        <button
          onClick={onGenerate}
          disabled={!aiGenReqId || aiLoading}
          className="w-full flex items-center justify-center gap-2 bg-purple-600 text-white py-2.5 rounded-lg hover:bg-purple-700 transition-colors text-sm font-medium disabled:opacity-50 mb-4"
        >
          {aiLoading ? (
            <><div className="w-4 h-4 border-2 border-white border-t-transparent rounded-full animate-spin" /> 生成中...</>
          ) : (
            <><Sparkles className="w-4 h-4" /> 生成测试用例</>
          )}
        </button>

        {aiError && (
          <div className="mb-4 text-sm text-red-600 bg-red-50 border border-red-100 rounded-lg px-3 py-2">{aiError}</div>
        )}

        {review.draftId ? (
          <DraftReviewPanel review={review} onDecision={onDecision} />
        ) : (
          aiGenerated.length > 0 && (
            <DraftPreview aiGenerated={aiGenerated} aiGenType={aiGenType} onReject={onClose} onAdopt={onClose} />
          )
        )}
      </div>
    </div>
  );
}

function DraftPreview({ aiGenerated, aiGenType, onReject, onAdopt }: {
  aiGenerated: TestCase[];
  aiGenType: string;
  onReject: () => void;
  onAdopt: () => void;
}) {
  return (
    <div className="space-y-3">
      <h4 className="text-sm font-medium text-gray-700">草稿预览 ({aiGenerated.length}个用例，采纳后入库)</h4>
      {aiGenerated.map((tc, i) => (
        <div key={i} className="border border-gray-200 rounded-lg p-4">
          <div className="flex items-center justify-between mb-2">
            <h5 className="text-sm font-medium text-gray-800">{tc.title || '(未命名用例)'}</h5>
            <span className={`text-xs px-2 py-0.5 rounded-full ${typeConfig[tc.type] || typeConfig[aiGenType]}`}>{typeLabels[tc.type] || typeLabels[aiGenType] || aiGenType}</span>
          </div>
          <div className="text-xs text-gray-500 mb-1">步骤:</div>
          <pre className="text-xs text-gray-600 bg-gray-50 rounded p-2 mb-2 whitespace-pre-wrap">{tc.steps}</pre>
          <div className="text-xs text-gray-500 mb-1">预期结果:</div>
          <p className="text-xs text-gray-600 bg-gray-50 rounded p-2">{tc.expected_result || tc.expected}</p>
        </div>
      ))}
      <div className="flex gap-3">
        <button onClick={onReject} className="flex-1 py-2.5 bg-gray-100 text-gray-700 rounded-lg hover:bg-gray-200 transition-colors text-sm font-medium">
          拒绝草稿
        </button>
        <button onClick={onAdopt} className="flex-1 py-2.5 bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 transition-colors text-sm font-medium">
          审阅通过，采纳入库
        </button>
      </div>
    </div>
  );
}
