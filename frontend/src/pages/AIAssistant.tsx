import { useState, useRef, useEffect, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { Bot, Send, User, Sparkles, Split, TestTube2, MessageSquare, ChevronDown, type LucideIcon } from 'lucide-react';
import { aiApi, projectsApi, workItemsApi } from '../api/client';

type Project = { id: number | string; name: string };
type Requirement = {
  id: number | string;
  title: string;
  project_id?: number | string;
  description?: string;
  status?: string;
  requirement_kind?: string | null;
};
type Citation = { work_item_id: string; key: string; title: string };
type Message = { role: 'user' | 'assistant'; content: string; timestamp: string; citations?: Citation[] };

const quickActions: { key: string; label: string; icon: LucideIcon; color: string; description: string }[] = [
  { key: 'clarify', label: '需求澄清', icon: Sparkles, color: 'bg-blue-50 text-blue-700 hover:bg-blue-100 dark:bg-blue-900/30 dark:text-blue-300 dark:hover:bg-blue-900/50', description: '分析需求的完整性和清晰度' },
  { key: 'split', label: '需求拆分', icon: Split, color: 'bg-purple-50 text-purple-700 hover:bg-purple-100 dark:bg-purple-900/30 dark:text-purple-300 dark:hover:bg-purple-900/50', description: '将大需求拆分为可执行的子需求' },
  { key: 'test', label: '生成测试用例', icon: TestTube2, color: 'bg-orange-50 text-orange-700 hover:bg-orange-100 dark:bg-orange-900/30 dark:text-orange-300 dark:hover:bg-orange-900/50', description: '根据需求自动生成测试用例' },
  { key: 'chat', label: '自由对话', icon: MessageSquare, color: 'bg-green-50 text-green-700 hover:bg-green-100 dark:bg-green-900/30 dark:text-green-300 dark:hover:bg-green-900/50', description: '与AI助手自由交流' },
];

function extractContent(res: { data?: unknown }): unknown {
  const data = res.data as Record<string, unknown> | undefined;
  if (typeof data?.content === 'string') return data;
  const content = data?.content || data?.suggestions || data?.generated_cases || res.data;
  if (content === undefined || content === null || content === '') {
    throw new Error('AI 服务没有返回内容，请重试');
  }
  return content;
}

function assistantMessage(content: unknown): Message {
  const data = typeof content === 'object' && content !== null ? content as Record<string, unknown> : null;
  const message = typeof data?.content === 'string' ? data.content : content;
  const text = typeof message === 'string' ? message : JSON.stringify(message, null, 2);
  const citations = Array.isArray(data?.citations)
    ? data.citations.filter((entry): entry is Citation => Boolean(entry && typeof entry === 'object' && 'key' in entry && 'title' in entry && 'work_item_id' in entry))
    : [];
  return { role: 'assistant', content: text, timestamp: new Date().toLocaleTimeString(), citations };
}

async function callAi(projectId: string, workItemId: string | null, messages: Message[], userMsg: Message) {
  const nextMessages = [...messages, userMsg].map(({ role, content }) => ({ role, content }));
  return aiApi.chat({ project_id: projectId, work_item_id: workItemId, messages: nextMessages });
}

function requestError(error: unknown): string {
  const response = (error as { response?: { status?: number; data?: { detail?: unknown } } })?.response;
  const detail = response?.data?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    return detail.map((item) => typeof item === 'object' && item !== null && 'msg' in item
      ? String((item as { msg: unknown }).msg)
      : String(item)).join('；');
  }
  if (response?.status === 403) return '没有权限读取此项目或调用 AI 服务';
  if (response?.status) return `请求失败（HTTP ${response.status}），请重试`;
  if (error instanceof Error && error.message) return error.message;
  return '网络请求失败，请检查连接后重试';
}

const initialMessage: Message = {
  role: 'assistant',
  content: '你好！我是 RDTools 项目助手。请先选择项目；我会基于当前有权查看的事项回答，可以整理需求、讨论拆分与测试建议。涉及修改的内容请在对应页面确认。',
  timestamp: new Date().toLocaleTimeString(),
};

export default function AIAssistant() {
  const [messages, setMessages] = useState<Message[]>([initialMessage]);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [selectedProject, setSelectedProject] = useState(() => localStorage.getItem('selectedProjectId') || '');
  const [selectedRequirement, setSelectedRequirement] = useState('');
  const [projects, setProjects] = useState<Project[]>([]);
  const [projectsEmpty, setProjectsEmpty] = useState(false);
  const [requirements, setRequirements] = useState<Requirement[]>([]);
  const [contextError, setContextError] = useState('');
  const [contextLoading, setContextLoading] = useState(false);
  const [requestErrorText, setRequestErrorText] = useState('');
  const [showContext, setShowContext] = useState(false);
  const messagesEndRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView?.({ behavior: 'smooth' });
  }, [messages]);

  useEffect(() => {
    let active = true;
    projectsApi.list()
      .then((res) => {
        if (!active) return;
        const records = (res.data || []) as Project[];
        setProjects(records);
        setProjectsEmpty(records.length === 0);
        setContextError('');
      })
      .catch((error: unknown) => {
        if (active) {
          setProjectsEmpty(false);
          setContextError(requestError(error));
        }
      });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    let active = true;
    setSelectedRequirement('');
    if (!selectedProject) {
      setRequirements([]);
      return () => { active = false; };
    }
    setContextLoading(true);
    setContextError('');
    workItemsApi.list({ project_id: selectedProject, limit: 200 })
      .then((res) => {
        if (!active) return;
        setRequirements(((res.data || []) as Requirement[]).filter((item) => item.requirement_kind));
      })
      .catch((error: unknown) => {
        if (active) {
          setRequirements([]);
          setContextError(requestError(error));
        }
      })
      .finally(() => { if (active) setContextLoading(false); });
    return () => { active = false; };
  }, [selectedProject]);

  const selectedRequirementRecord = requirements.find((r) => String(r.id) === String(selectedRequirement));

  const sendMessage = async (content: string, _actionType: string | null = null) => {
    if (!selectedProject) {
      setInput(content);
      setRequestErrorText('请先选择一个项目，再使用 AI 助手');
      return;
    }
    const userMsg: Message = { role: 'user', content, timestamp: new Date().toLocaleTimeString() };
    setMessages((prev) => [...prev, userMsg]);
    setLoading(true);
    setRequestErrorText('');

    try {
      const res = await callAi(
        selectedProject,
        selectedRequirement ? String(selectedRequirement) : null,
        messages,
        userMsg,
      );
      setMessages((prev) => [...prev, assistantMessage(extractContent(res))]);
      setInput('');
    } catch (error: unknown) {
      setInput(content);
      setRequestErrorText(requestError(error));
    } finally {
      setLoading(false);
    }
  };

  const handleQuickAction = (action: { key: string; label: string; icon: LucideIcon; color: string; description: string }) => {
    const req = selectedRequirementRecord;
    const actionMessages: Record<string, string> = {
      clarify: req ? `请帮我澄清需求：${req.title}` : '请帮我澄清当前输入的需求。',
      split: req ? `请帮我拆分需求：${req.title}` : '请帮我拆分当前输入的需求。',
      test: req ? `请为需求生成测试用例：${req.title}` : '请为当前输入的需求生成测试用例。',
          chat: '请介绍一下当前项目里你可以帮助我处理哪些问题。',
    };
    sendMessage(actionMessages[action.key], action.key);
  };

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!input.trim()) return;
    sendMessage(input.trim());
  };

  return (
    <div className="flex flex-col h-[calc(100vh-8rem)]">
      {/* Context Selector */}
      <div className="bg-white dark:bg-gray-800 rounded-xl shadow-sm border border-gray-100 dark:border-gray-700 p-3 mb-4">
        <button
          onClick={() => setShowContext(!showContext)}
          className="flex items-center gap-2 text-sm text-gray-600 dark:text-gray-300 hover:text-gray-800 w-full"
        >
          <ChevronDown className={`w-4 h-4 transition-transform ${showContext ? 'rotate-180' : ''}`} />
          上下文设置
          {/* Status indicator */}
          {selectedProject && selectedRequirement ? (
            <span className="flex items-center gap-1 ml-auto text-xs text-green-700">
              <span className="w-2 h-2 rounded-full bg-green-500" />
              已关联
            </span>
          ) : selectedProject ? (
            <span className="flex items-center gap-1 ml-auto text-xs text-yellow-700">
              <span className="w-2 h-2 rounded-full bg-yellow-500" />
              已选项目
            </span>
          ) : (
            <span className="flex items-center gap-1 ml-auto text-xs text-gray-400 dark:text-gray-500">
              <span className="w-2 h-2 rounded-full bg-gray-300" />
              未配置
            </span>
          )}
        </button>
        {showContext && (
          <div className="grid grid-cols-2 gap-3 mt-3 pt-3 border-t border-gray-100 dark:border-gray-700">
            <div>
              <label htmlFor="assistant-project" className="block text-xs font-medium text-gray-500 dark:text-gray-400 mb-1">项目</label>
              <select
                id="assistant-project"
                value={selectedProject}
                onChange={(e) => { setSelectedProject(e.target.value); setSelectedRequirement(''); }}
                className="w-full px-3 py-1.5 border border-gray-200 dark:border-gray-600 bg-white dark:bg-gray-800 text-gray-800 dark:text-gray-100 rounded-lg text-sm outline-none"
              >
                <option value="">全部项目</option>
                {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </select>
            </div>
            <div>
              <label htmlFor="assistant-requirement" className="block text-xs font-medium text-gray-500 dark:text-gray-400 mb-1">需求</label>
              <select
                id="assistant-requirement"
                value={selectedRequirement}
                onChange={(e) => setSelectedRequirement(e.target.value)}
                disabled={!selectedProject || contextLoading}
                className="w-full px-3 py-1.5 border border-gray-200 dark:border-gray-600 bg-white dark:bg-gray-800 text-gray-800 dark:text-gray-100 rounded-lg text-sm outline-none"
              >
                <option value="">全部需求</option>
                {requirements.map((r) => <option key={r.id} value={r.id}>{r.title}</option>)}
              </select>
            </div>
            {projectsEmpty && <p role="status" className="col-span-2 text-xs text-gray-500">当前账号暂无可用项目</p>}
            {!contextError && !contextLoading && selectedProject && requirements.length === 0 && (
              <p role="status" className="col-span-2 text-xs text-gray-500">该项目暂无需求事项</p>
            )}
            {contextError && <p role="alert" className="col-span-2 text-xs text-red-700">上下文加载失败：{contextError}</p>}
          </div>
        )}
        {!showContext && contextError && (
          <p role="alert" className="mt-2 text-xs text-red-700 dark:text-red-300">项目上下文加载失败：{contextError}</p>
        )}
      </div>

      {/* Quick Actions */}
      <div className="grid grid-cols-4 gap-3 mb-4">
        {quickActions.map((action) => (
          <button
            key={action.key}
            onClick={() => handleQuickAction(action)}
            className={`flex flex-col items-center gap-2 p-3 rounded-xl transition-colors ${action.color}`}
          >
            <action.icon className="w-5 h-5" />
            <span className="text-sm font-medium">{action.label}</span>
            <span className="text-xs opacity-70">{action.description}</span>
          </button>
        ))}
      </div>

      {/* Messages */}
      <div className="flex-1 bg-white dark:bg-gray-800 rounded-xl shadow-sm border border-gray-100 dark:border-gray-700 overflow-y-auto p-4 space-y-4">
        {messages.map((msg, i) => (
          <div key={i} className={`flex gap-3 ${msg.role === 'user' ? 'flex-row-reverse' : ''}`}>
            <div className={`w-8 h-8 rounded-full flex items-center justify-center flex-shrink-0 ${
              msg.role === 'user' ? 'bg-indigo-100 dark:bg-indigo-900/30' : 'bg-purple-100 dark:bg-purple-900/30'
            }`}>
              {msg.role === 'user' ? (
                <User className="w-4 h-4 text-indigo-600 dark:text-indigo-300" />
              ) : (
                <Bot className="w-4 h-4 text-purple-600 dark:text-purple-300" />
              )}
            </div>
            <div className={`max-w-[70%] ${msg.role === 'user' ? 'text-right' : ''}`}>
              <div className={`inline-block rounded-2xl px-4 py-3 text-sm ${
                msg.role === 'user'
                  ? 'bg-indigo-600 text-white rounded-tr-md'
                  : 'bg-gray-50 dark:bg-gray-750 text-gray-800 dark:text-gray-100 rounded-tl-md'
              }`}>
                <div className="whitespace-pre-wrap">{msg.content}</div>
                {msg.citations && msg.citations.length > 0 && (
                  <div className="mt-2 flex flex-wrap gap-2 border-t border-gray-200 pt-2 text-xs">
                    {msg.citations.map((citation) => <Link key={citation.work_item_id} to={`/browse/${citation.key}`} className="rounded bg-indigo-100 px-2 py-1 text-indigo-700 hover:underline">{citation.key} · {citation.title}</Link>)}
                  </div>
                )}
              </div>
              <div className="text-xs text-gray-400 dark:text-gray-500 mt-1 px-1">{msg.timestamp}</div>
            </div>
          </div>
        ))}

        {loading && (
          <div className="flex gap-3">
            <div className="w-8 h-8 rounded-full bg-purple-100 dark:bg-purple-900/30 flex items-center justify-center flex-shrink-0">
              <Bot className="w-4 h-4 text-purple-600 dark:text-purple-300" />
            </div>
            <div className="bg-gray-50 dark:bg-gray-750 rounded-2xl rounded-tl-md px-4 py-3">
              <div className="flex items-center gap-1">
                <div className="w-2 h-2 bg-gray-400 rounded-full animate-bounce" style={{ animationDelay: '0ms' }} />
                <div className="w-2 h-2 bg-gray-400 rounded-full animate-bounce" style={{ animationDelay: '150ms' }} />
                <div className="w-2 h-2 bg-gray-400 rounded-full animate-bounce" style={{ animationDelay: '300ms' }} />
              </div>
            </div>
          </div>
        )}

        {/* Example prompts — only show on initial welcome */}
        {messages.length === 1 && !loading && (
          <div className="flex flex-wrap gap-2 justify-center">
            <button
              type="button"
              onClick={() => setInput('请分析这条需求是否清晰、完整，并指出需要补充的信息')}
              className="px-4 py-2 text-sm border border-indigo-200 text-indigo-700 bg-indigo-50 rounded-lg hover:bg-indigo-100 dark:hover:bg-indigo-900/30 transition-colors"
            >
              如何判断需求是否完整？
            </button>
            <button
              type="button"
              onClick={() => setInput('请把这条需求拆分成可执行的子任务')}
              className="px-4 py-2 text-sm border border-indigo-200 text-indigo-700 bg-indigo-50 rounded-lg hover:bg-indigo-100 dark:hover:bg-indigo-900/30 transition-colors"
            >
              拆分当前需求
            </button>
            <button
              type="button"
              onClick={() => setInput('请根据当前需求列出主要测试场景')}
              className="px-4 py-2 text-sm border border-indigo-200 text-indigo-700 bg-indigo-50 rounded-lg hover:bg-indigo-100 dark:hover:bg-indigo-900/30 transition-colors"
            >
              生成需求测试场景
            </button>
          </div>
        )}

        <div ref={messagesEndRef} />
      </div>

      {/* Input */}
      <form onSubmit={handleSubmit} className="mt-4 flex gap-3">
        <input
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="输入需求、测试场景或流程问题..."
          disabled={loading}
          className="flex-1 px-4 py-3 border border-gray-200 dark:border-gray-600 bg-white dark:bg-gray-800 text-gray-800 dark:text-gray-100 rounded-xl focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none text-sm disabled:opacity-50"
        />
        <button
          type="submit"
          disabled={loading || !input.trim()}
          className="bg-indigo-600 text-white px-5 py-3 rounded-xl hover:bg-indigo-700 transition-colors disabled:opacity-50 flex items-center gap-2"
        >
          <Send className="w-4 h-4" />
        </button>
      </form>
      {requestErrorText && (
        <div role="alert" className="mt-2 flex items-center justify-between gap-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
          <span>AI 请求失败：{requestErrorText}。输入内容已保留，可修改后重试。</span>
          <button type="button" onClick={() => void sendMessage(input.trim())} disabled={!input.trim() || loading} className="shrink-0 font-medium underline disabled:opacity-50">重试</button>
        </div>
      )}
      <div className="mt-1.5 text-xs text-gray-400 dark:text-gray-500 text-right px-1">Enter 发送 · Shift+Enter 换行</div>
    </div>
  );
}
