// ─── Simple Markdown → HTML converter ────────────────────────────────────────
export function mdToHtml(md: string): string {
  if (!md) return '';
  // Escape all raw HTML first to prevent stored XSS
  let html = md.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

  // Code blocks (``` ... ```)
  html = html.replace(/```(\w*)\n([\s\S]*?)```/g, (_match: string, _lang: string, code: string) => {
    return `<pre class="bg-gray-100 rounded-lg p-4 overflow-x-auto text-sm my-3 border"><code>${code}</code></pre>`;
  });

  // Inline code
  html = html.replace(/`([^`]+)`/g, '<code class="bg-gray-100 text-indigo-700 px-1.5 py-0.5 rounded text-sm">$1</code>');

  // Headings
  html = html.replace(/^### (.+)$/gm, '<h3 class="text-lg font-semibold mt-5 mb-2 text-gray-800">$1</h3>');
  html = html.replace(/^## (.+)$/gm, '<h2 class="text-xl font-bold mt-6 mb-3 text-gray-800">$1</h2>');
  html = html.replace(/^# (.+)$/gm, '<h1 class="text-2xl font-bold mt-6 mb-4 text-gray-900">$1</h1>');

  // Blockquotes
  html = html.replace(/^> (.+)$/gm, '<blockquote class="border-l-4 border-indigo-300 pl-4 py-1 my-3 text-gray-600 italic">$1</blockquote>');

  // Bold & italic
  html = html.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
  html = html.replace(/\*(.+?)\*/g, '<em>$1</em>');

  // Unordered lists
  html = html.replace(/^- (.+)$/gm, '<li class="ml-4 list-disc">$1</li>');
  html = html.replace(/(<li[^>]*>.*<\/li>\n?)+/g, (match: string) => `<ul class="my-2 space-y-1">${match}</ul>`);

  // Line breaks (double newline → paragraph break, single → <br>)
  html = html.replace(/\n\n/g, '</p><p class="my-2">');
  html = html.replace(/\n/g, '<br/>');

  return `<p class="my-2">${html}</p>`;
}

// ─── Types ───────────────────────────────────────────────────────────────────
export interface WikiProject {
  id: string | number;
  name: string;
}

export interface WikiSpace {
  id: string | number;
  name: string;
  description?: string;
  project_id?: string | number | null;
}

export interface WikiPage {
  id: string | number;
  space_id: string | number;
  parent_id: string | number | null;
  title: string;
  content?: string;
  updated_at?: string;
}

export interface WikiVersion {
  id: string | number;
  page_id: string | number;
  version: number;
  author: string;
  created_at: string;
  summary: string;
}

export interface WikiComment {
  id: string | number;
  page_id: string | number;
  author: string;
  content: string;
  created_at: string;
}

// ─── Mock Data ───────────────────────────────────────────────────────────────
export const mockProjects: WikiProject[] = [
  { id: 1, name: 'RDTools 项目' },
  { id: 2, name: '电商平台' },
];

const sampleContent = `# API 设计规范

## 概述

本文档定义了团队 **RESTful API** 的设计标准和最佳实践。

## 命名规范

- 使用 *小写字母* 和连字符
- 资源名称使用复数形式
- 避免嵌套超过两层

> 所有 API 必须经过评审后才能发布

## 示例

\`\`\`json
{
  "id": 1,
  "name": "示例项目",
  "status": "active",
  "created_at": "2024-01-15"
}
\`\`\`

### 请求格式

使用 \`Content-Type: application/json\` 头部。

- GET 请求不应有 body
- POST/PUT 需包含完整资源数据
- PATCH 只需包含变更字段`;

const archContent = `# 系统架构设计

## 技术栈

- **前端**: React 19 + Tailwind CSS 4
- **后端**: Python FastAPI
- **数据库**: PostgreSQL 16

## 部署架构

> 采用容器化部署，使用 Kubernetes 进行编排

\`\`\`yaml
services:
  frontend:
    image: rdtools-frontend:latest
    ports:
      - "3000:80"
  backend:
    image: rdtools-backend:latest
    ports:
      - "8000:8000"
\`\`\`

### 高可用设计

- 应用层：多副本部署，最少 *2* 个实例
- 数据库：主从复制 + 自动故障转移`;

export const mockSpaces: WikiSpace[] = [
  { id: 1, name: '产品文档', description: '产品需求与设计文档', project_id: 1 },
  { id: 2, name: '技术文档', description: '技术方案与架构文档', project_id: 1 },
];

export const mockPages: WikiPage[] = [
  { id: 1, space_id: 1, parent_id: null, title: '产品概述', content: '# 产品概述\n\nRDTools 是一款面向研发团队的 **全流程管控工具**。\n\n## 核心功能\n\n- 项目管理\n- 需求管理\n- 测试管理\n- 迭代管理\n\n> 让研发管理更简单高效', updated_at: '2024-06-01' },
  { id: 2, space_id: 1, parent_id: 1, title: '功能清单', content: '# 功能清单\n\n## 已完成\n\n- 用户认证与授权\n- 项目 CRUD\n- 需求树管理\n\n## 进行中\n\n- Wiki 知识库\n- AI 助手增强\n\n```javascript\n// 示例代码\nconst features = await api.getFeatures();\nconsole.log(features);\n```', updated_at: '2024-06-10' },
  { id: 3, space_id: 1, parent_id: 1, title: '路线图', content: '# 产品路线图\n\n## Q1 2024\n\n- 基础框架搭建\n- 用户管理模块\n\n## Q2 2024\n\n- 需求管理\n- 测试管理\n- **Wiki 知识库**\n\n## Q3 2024\n\n- AI 辅助功能\n- 数据分析看板', updated_at: '2024-06-05' },
  { id: 4, space_id: 2, parent_id: null, title: 'API 设计规范', content: sampleContent, updated_at: '2024-06-12' },
  { id: 5, space_id: 2, parent_id: null, title: '系统架构设计', content: archContent, updated_at: '2024-06-08' },
];

export const mockVersions: WikiVersion[] = [
  { id: 1, page_id: 4, version: 3, author: '张三', created_at: '2024-06-12T10:30:00', summary: '添加请求格式说明' },
  { id: 2, page_id: 4, version: 2, author: '李四', created_at: '2024-06-10T14:00:00', summary: '更新命名规范' },
  { id: 3, page_id: 4, version: 1, author: '张三', created_at: '2024-06-01T09:00:00', summary: '初始创建' },
];

export const mockComments: WikiComment[] = [
  { id: 1, page_id: 4, author: '李四', content: '建议补充错误码规范', created_at: '2024-06-11T16:00:00' },
  { id: 2, page_id: 4, author: '王五', content: '分页接口的参数约定也需要加上', created_at: '2024-06-12T09:20:00' },
];
