export const mockProjects = [
  { id: 1, name: '智能客服系统' },
  { id: 2, name: '数据分析平台' },
];

export const mockRepos = [
  {
    id: 1, name: 'rdtools-backend', url: 'https://gitlab.com/rdtools/backend',
    description: 'RDTools 后端服务，基于 Python FastAPI 构建', default_branch: 'main', project_id: 1,
  },
  {
    id: 2, name: 'rdtools-frontend', url: 'https://gitlab.com/rdtools/frontend',
    description: 'RDTools 前端应用，基于 React + Vite 构建', default_branch: 'main', project_id: 1,
  },
];

export const mockTree = [
  { name: 'src', type: 'tree', path: 'src' },
  { name: 'README.md', type: 'blob', path: 'README.md', size: 1240 },
  { name: 'package.json', type: 'blob', path: 'package.json', size: 890 },
];

export const mockTreeSrc = [
  { name: 'App.jsx', type: 'blob', path: 'src/App.jsx', size: 2100 },
  { name: 'main.jsx', type: 'blob', path: 'src/main.jsx', size: 340 },
  { name: 'index.css', type: 'blob', path: 'src/index.css', size: 560 },
];

export const mockCommits = [
  { sha: 'a1b2c3d4e5f6789', message: 'feat: 添加用户认证模块', author: '张三', date: '2024-01-15T10:30:00Z' },
  { sha: 'b2c3d4e5f678901', message: 'fix: 修复登录页面样式问题', author: '李四', date: '2024-01-14T16:20:00Z' },
  { sha: 'c3d4e5f67890123', message: 'refactor: 重构 API 客户端代码', author: '张三', date: '2024-01-13T09:15:00Z' },
  { sha: 'd4e5f6789012345', message: 'docs: 更新 README 文档', author: '王五', date: '2024-01-12T14:45:00Z' },
  { sha: 'e5f67890123456a', message: 'chore: 升级依赖版本', author: '李四', date: '2024-01-11T11:00:00Z' },
];

export const mockBlobContent = `import React from 'react';
import ReactDOM from 'react-dom/client';
import App from './App';
import './index.css';

ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
);`;
