import { useState, useRef, useEffect, type FormEvent } from 'react';
import { Bot, Send, User, Sparkles, Split, TestTube2, MessageSquare, ChevronDown, type LucideIcon } from 'lucide-react';
import { aiApi } from '../api/client';

type Project = { id: number | string; name: string };
type Requirement = { id: number | string; title: string; project_id?: number | string; description?: string };
type Message = { role: 'user' | 'assistant'; content: string; timestamp: string };

const mockProjects: Project[] = [
  { id: 1, name: '智能客服系统' },
  { id: 2, name: '数据分析平台' },
  { id: 3, name: '移动办公APP' },
];

const mockRequirements: Requirement[] = [
  { id: 1, title: '用户注册功能', project_id: 1 },
  { id: 2, title: '智能路由分配', project_id: 1 },
  { id: 3, title: '数据看板', project_id: 2 },
];

const quickActions: { key: string; label: string; icon: LucideIcon; color: string; description: string }[] = [
  { key: 'clarify', label: '需求澄清', icon: Sparkles, color: 'bg-blue-50 text-blue-700 hover:bg-blue-100 dark:bg-blue-900/30 dark:text-blue-300 dark:hover:bg-blue-900/50', description: '分析需求的完整性和清晰度' },
  { key: 'split', label: '需求拆分', icon: Split, color: 'bg-purple-50 text-purple-700 hover:bg-purple-100 dark:bg-purple-900/30 dark:text-purple-300 dark:hover:bg-purple-900/50', description: '将大需求拆分为可执行的子需求' },
  { key: 'test', label: '生成测试用例', icon: TestTube2, color: 'bg-orange-50 text-orange-700 hover:bg-orange-100 dark:bg-orange-900/30 dark:text-orange-300 dark:hover:bg-orange-900/50', description: '根据需求自动生成测试用例' },
  { key: 'chat', label: '自由对话', icon: MessageSquare, color: 'bg-green-50 text-green-700 hover:bg-green-100 dark:bg-green-900/30 dark:text-green-300 dark:hover:bg-green-900/50', description: '与AI助手自由交流' },
];

const mockResponses: Record<string, string> = {
  clarify: `## 需求澄清分析

**当前需求**: 用户注册功能

### 需要澄清的问题:

1. **注册方式**: 目前只提到邮箱注册，是否需要支持手机号注册？
2. **验证流程**: 邮箱验证是否必须在注册后立即完成？
3. **密码规则**: 密码强度要求是什么？（长度、特殊字符等）
4. **用户协议**: 是否需要用户同意服务条款和隐私政策？
5. **防机器人**: 是否需要验证码（图形/短信）？

### 建议补充:
- 增加注册失败的错误处理说明
- 明确邮箱格式验证规则
- 定义重复注册的处理方式`,

  split: `## 需求拆分建议

**原始需求**: 用户注册功能

### 建议拆分为以下子需求:

1. **基础注册表单** (2天)
   - 邮箱输入和格式校验
   - 密码输入和强度校验
   - 提交按钮和加载状态

2. **邮箱验证功能** (1.5天)
   - 发送验证邮件
   - 验证链接处理
   - 重发验证邮件

3. **注册后处理** (1天)
   - 创建用户记录
   - 发送欢迎邮件
   - 引导至首页

4. **异常处理** (1天)
   - 重复邮箱提示
   - 网络错误处理
   - 服务端错误处理

**预估总工时**: 5.5天`,

  test: `## 自动生成测试用例

**需求**: 用户注册功能

### 测试用例:

| # | 用例名称 | 类型 | 预期结果 |
|---|---------|------|---------|
| 1 | 正常邮箱注册 | 正向 | 注册成功 |
| 2 | 无效邮箱格式 | 反向 | 提示格式错误 |
| 3 | 已注册邮箱 | 反向 | 提示已注册 |
| 4 | 弱密码注册 | 反向 | 提示密码过弱 |
| 5 | 空字段提交 | 反向 | 提示必填 |
| 6 | 并发注册 | 性能 | 正确处理 |

共生成 **6** 个测试用例`,

  chat: '你好！我是RDTools AI助手。我可以帮助你进行需求分析、需求拆分、生成测试用例等工作。请问有什么可以帮到你的吗？',
};

const ACTION_API_CALLS: Record<string, (text: string) => Promise<{ data?: unknown }>> = {
  clarify: (text) => aiApi.clarify({ requirement_text: text }),
  split: (text) => aiApi.split({ requirement_text: text, requirement_type: 'functional' }),
  test: (text) => aiApi.generateTestCases({ requirement_text: text, test_type: 'functional' }),
};

function findRequirement(selectedRequirement: string): Requirement | undefined {
  return mockRequirements.find((r) => String(r.id) === String(selectedRequirement));
}

function buildRequirementText(content: string, actionType: string | null, selectedRequirement: string) {
  if (actionType && actionType !== 'chat') {
    const record = findRequirement(selectedRequirement);
    return `${record?.title || content}\n${record?.description || ''}`.trim();
  }
  return content;
}

function extractContent(res: { data?: unknown }): unknown {
  const data = res.data as Record<string, unknown> | undefined;
  return data?.content || data?.suggestions || data?.generated_cases || res.data;
}

function assistantMessage(content: unknown): Message {
  const text = typeof content === 'string' ? content : JSON.stringify(content, null, 2);
  return { role: 'assistant', content: text, timestamp: new Date().toLocaleTimeString() };
}

async function callAi(actionType: string | null, requirementText: string, messages: Message[], userMsg: Message) {
  if (actionType && actionType !== 'chat' && ACTION_API_CALLS[actionType]) {
    return ACTION_API_CALLS[actionType](requirementText);
  }
  const nextMessages = [...messages, userMsg].map(({ role, content }) => ({ role, content }));
  return aiApi.chat({ messages: nextMessages });
}

const initialMessage: Message = {
  role: 'assistant',
  content: '你好！我是RDTools AI助手 🤖\n\n我可以帮助你:\n- 📋 分析和澄清需求\n- ✂️ 拆分大需求为子任务\n- 🧪 自动生成测试用例\n- 💬 解答研发流程问题\n\n请选择下方快捷操作或直接输入你的问题。',
  timestamp: new Date().toLocaleTimeString(),
};

export default function AIAssistant() {
  const [messages, setMessages] = useState<Message[]>([initialMessage]);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [selectedProject, setSelectedProject] = useState('');
  const [selectedRequirement, setSelectedRequirement] = useState('');
  const [showContext, setShowContext] = useState(false);
  const messagesEndRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  const filteredRequirements = selectedProject
    ? mockRequirements.filter((r) => String(r.project_id) === String(selectedProject))
    : mockRequirements;

  const sendMessage = async (content: string, actionType: string | null = null) => {
    const userMsg: Message = { role: 'user', content, timestamp: new Date().toLocaleTimeString() };
    setMessages((prev) => [...prev, userMsg]);
    setInput('');
    setLoading(true);

    try {
      const requirementText = buildRequirementText(content, actionType, selectedRequirement);
      const res = await callAi(actionType, requirementText, messages, userMsg);
      setMessages((prev) => [...prev, assistantMessage(extractContent(res))]);
    } catch {
      const fallback = actionType && mockResponses[actionType] ? mockResponses[actionType] : mockResponses.chat;
      setMessages((prev) => [...prev, assistantMessage(fallback)]);
    } finally {
      setLoading(false);
    }
  };

  const handleQuickAction = (action: { key: string; label: string; icon: LucideIcon; color: string; description: string }) => {
    const req = findRequirement(selectedRequirement);
    const actionMessages: Record<string, string> = {
      clarify: `请帮我澄清需求: ${req?.title || '用户注册功能'}`,
      split: `请帮我拆分需求: ${req?.title || '用户注册功能'}`,
      test: `请为需求生成测试用例: ${req?.title || '用户注册功能'}`,
      chat: '你好，请介绍一下你能做什么？',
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
              <label className="block text-xs font-medium text-gray-500 dark:text-gray-400 mb-1">项目</label>
              <select
                value={selectedProject}
                onChange={(e) => { setSelectedProject(e.target.value); setSelectedRequirement(''); }}
                className="w-full px-3 py-1.5 border border-gray-200 dark:border-gray-600 bg-white dark:bg-gray-800 text-gray-800 dark:text-gray-100 rounded-lg text-sm outline-none"
              >
                <option value="">全部项目</option>
                {mockProjects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </select>
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-500 dark:text-gray-400 mb-1">需求</label>
              <select
                value={selectedRequirement}
                onChange={(e) => setSelectedRequirement(e.target.value)}
                className="w-full px-3 py-1.5 border border-gray-200 dark:border-gray-600 bg-white dark:bg-gray-800 text-gray-800 dark:text-gray-100 rounded-lg text-sm outline-none"
              >
                <option value="">全部需求</option>
                {filteredRequirements.map((r) => <option key={r.id} value={r.id}>{r.title}</option>)}
              </select>
            </div>
          </div>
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
              onClick={() => setInput('分析用户注册需求的完整性')}
              className="px-4 py-2 text-sm border border-indigo-200 text-indigo-700 bg-indigo-50 rounded-lg hover:bg-indigo-100 dark:hover:bg-indigo-900/30 transition-colors"
            >
              分析用户注册需求的完整性
            </button>
            <button
              type="button"
              onClick={() => setInput('把登录功能拆分成子任务')}
              className="px-4 py-2 text-sm border border-indigo-200 text-indigo-700 bg-indigo-50 rounded-lg hover:bg-indigo-100 dark:hover:bg-indigo-900/30 transition-colors"
            >
              把登录功能拆分成子任务
            </button>
            <button
              type="button"
              onClick={() => setInput('为数据看板生成测试用例')}
              className="px-4 py-2 text-sm border border-indigo-200 text-indigo-700 bg-indigo-50 rounded-lg hover:bg-indigo-100 dark:hover:bg-indigo-900/30 transition-colors"
            >
              为数据看板生成测试用例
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
      <div className="mt-1.5 text-xs text-gray-400 dark:text-gray-500 text-right px-1">Enter 发送 · Shift+Enter 换行</div>
    </div>
  );
}
