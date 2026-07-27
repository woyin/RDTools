import { useState, useEffect } from 'react';
import { GitBranch, GitCommit, File, Folder, Plus, ArrowLeft, Code2, ExternalLink, X } from 'lucide-react';
import { reposApi, projectsApi } from '../api/client';

const mockProjects = [
  { id: 1, name: '智能客服系统' },
  { id: 2, name: '数据分析平台' },
];

const mockRepos = [
  {
    id: 1, name: 'rdtools-backend', url: 'https://gitlab.com/rdtools/backend',
    description: 'RDTools 后端服务，基于 Python FastAPI 构建', default_branch: 'main', project_id: 1,
  },
  {
    id: 2, name: 'rdtools-frontend', url: 'https://gitlab.com/rdtools/frontend',
    description: 'RDTools 前端应用，基于 React + Vite 构建', default_branch: 'main', project_id: 1,
  },
];

const mockTree = [
  { name: 'src', type: 'tree', path: 'src' },
  { name: 'README.md', type: 'blob', path: 'README.md', size: 1240 },
  { name: 'package.json', type: 'blob', path: 'package.json', size: 890 },
];

const mockTreeSrc = [
  { name: 'App.jsx', type: 'blob', path: 'src/App.jsx', size: 2100 },
  { name: 'main.jsx', type: 'blob', path: 'src/main.jsx', size: 340 },
  { name: 'index.css', type: 'blob', path: 'src/index.css', size: 560 },
];

const mockCommits = [
  { sha: 'a1b2c3d4e5f6789', message: 'feat: 添加用户认证模块', author: '张三', date: '2024-01-15T10:30:00Z' },
  { sha: 'b2c3d4e5f678901', message: 'fix: 修复登录页面样式问题', author: '李四', date: '2024-01-14T16:20:00Z' },
  { sha: 'c3d4e5f67890123', message: 'refactor: 重构 API 客户端代码', author: '张三', date: '2024-01-13T09:15:00Z' },
  { sha: 'd4e5f6789012345', message: 'docs: 更新 README 文档', author: '王五', date: '2024-01-12T14:45:00Z' },
  { sha: 'e5f67890123456a', message: 'chore: 升级依赖版本', author: '李四', date: '2024-01-11T11:00:00Z' },
];

const mockBlobContent = `import React from 'react';
import ReactDOM from 'react-dom/client';
import App from './App';
import './index.css';

ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
);`;

export default function Repositories() {
  const [repos, setRepos] = useState(mockRepos);
  const [projects, setProjects] = useState(mockProjects);
  const [selectedRepo, setSelectedRepo] = useState(null);
  const [activeTab, setActiveTab] = useState('files');
  const [currentPath, setCurrentPath] = useState('');
  const [treeData, setTreeData] = useState(mockTree);
  const [commits, setCommits] = useState(mockCommits);
  const [blobContent, setBlobContent] = useState(null);
  const [showModal, setShowModal] = useState(false);
  const [newRepo, setNewRepo] = useState({ name: '', url: '', description: '', project_id: '', default_branch: 'main' });

  useEffect(() => {
    const load = async () => {
      try {
        const res = await projectsApi.list();
        if (res.data?.length) setProjects(res.data);
      } catch { /* keep mock projects */ }
      try {
        const res = await reposApi.list();
        if (res.data?.length) setRepos(res.data);
      } catch { /* keep mock repositories */ }
    };
    load();
  }, []);

  const openRepo = async (repo) => {
    setSelectedRepo(repo);
    setActiveTab('files');
    setCurrentPath('');
    setBlobContent(null);
    try {
      const res = await reposApi.getTree(repo.id, repo.default_branch, '');
      if (res.data?.length) setTreeData(res.data);
      else setTreeData(mockTree);
    } catch {
      setTreeData(mockTree);
    }
    try {
      const res = await reposApi.getCommits(repo.id, repo.default_branch, '', 20);
      if (res.data?.length) setCommits(res.data);
      else setCommits(mockCommits);
    } catch {
      setCommits(mockCommits);
    }
  };

  const navigateTree = async (item) => {
    if (item.type === 'tree') {
      const newPath = item.path;
      setCurrentPath(newPath);
      setBlobContent(null);
      try {
        const res = await reposApi.getTree(selectedRepo.id, selectedRepo.default_branch, newPath);
        if (res.data?.length) setTreeData(res.data);
        else setTreeData(newPath === 'src' ? mockTreeSrc : mockTree);
      } catch {
        setTreeData(newPath === 'src' ? mockTreeSrc : mockTree);
      }
    } else {
      try {
        const res = await reposApi.getBlob(selectedRepo.id, selectedRepo.default_branch, item.path);
        setBlobContent(res.data?.content || mockBlobContent);
      } catch {
        setBlobContent(mockBlobContent);
      }
    }
  };

  const navigateBreadcrumb = async (targetPath) => {
    setCurrentPath(targetPath);
    setBlobContent(null);
    try {
      const res = await reposApi.getTree(selectedRepo.id, selectedRepo.default_branch, targetPath);
      if (res.data?.length) setTreeData(res.data);
      else setTreeData(targetPath === 'src' ? mockTreeSrc : mockTree);
    } catch {
      setTreeData(targetPath === 'src' ? mockTreeSrc : mockTree);
    }
  };

  const handleCreate = async (e) => {
    e.preventDefault();
    try {
      const res = await reposApi.create(newRepo);
      setRepos([res.data, ...repos]);
    } catch {
      const mock = { ...newRepo, id: Date.now(), project_id: Number(newRepo.project_id) };
      setRepos([mock, ...repos]);
    }
    setShowModal(false);
    setNewRepo({ name: '', url: '', description: '', project_id: '', default_branch: 'main' });
  };

  const pathParts = currentPath ? currentPath.split('/') : [];

  const renderCodeViewer = (content) => {
    const lines = content.split('\n');
    return (
      <div className="bg-gray-900 rounded-lg overflow-hidden">
        <div className="flex items-center gap-2 px-4 py-2 bg-gray-800 border-b border-gray-700">
          <Code2 className="w-4 h-4 text-gray-400" />
          <span className="text-sm text-gray-300 font-mono">{currentPath || blobContent ? pathParts.join('/') || '文件' : '文件'}</span>
        </div>
        <pre className="text-sm font-mono overflow-x-auto">
          <table className="w-full">
            <tbody>
              {lines.map((line, i) => (
                <tr key={i} className="hover:bg-gray-800/50">
                  <td className="px-4 py-0.5 text-right text-gray-500 select-none w-12 align-top">{i + 1}</td>
                  <td className="px-4 py-0.5 text-gray-200 whitespace-pre-wrap">{line || ' '}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </pre>
      </div>
    );
  };

  if (selectedRepo) {
    return (
      <div>
        <div className="flex items-center gap-3 mb-6">
          <button
            onClick={() => { setSelectedRepo(null); setBlobContent(null); setCurrentPath(''); }}
            className="flex items-center gap-1 text-sm text-gray-500 hover:text-indigo-600 transition-colors"
          >
            <ArrowLeft className="w-4 h-4" />
            返回
          </button>
          <div className="flex items-center gap-2">
            <div className="w-8 h-8 rounded-lg bg-indigo-100 flex items-center justify-center">
              <Code2 className="w-4 h-4 text-indigo-600" />
            </div>
            <div>
              <h1 className="text-xl font-bold text-gray-800">{selectedRepo.name}</h1>
              <div className="flex items-center gap-2 text-xs text-gray-400">
                <GitBranch className="w-3 h-3" />
                {selectedRepo.default_branch}
              </div>
            </div>
          </div>
        </div>

        {/* Tab Bar */}
        <div className="flex border-b border-gray-200 mb-4">
          {[
            { key: 'files', label: '文件' },
            { key: 'commits', label: '提交' },
          ].map(({ key, label }) => (
            <button
              key={key}
              onClick={() => { setActiveTab(key); if (key === 'files') setBlobContent(null); }}
              className={`flex items-center gap-2 px-4 py-2.5 text-sm font-medium border-b-2 transition-colors ${
                activeTab === key
                  ? 'border-indigo-600 text-indigo-600'
                  : 'border-transparent text-gray-500 hover:text-gray-700'
              }`}
            >
              {key === 'files' ? <File className="w-4 h-4" /> : <GitCommit className="w-4 h-4" />}
              {label}
            </button>
          ))}
        </div>

        {/* Files Tab */}
        {activeTab === 'files' && (
          <div>
            {/* Breadcrumb */}
            <div className="flex items-center gap-1 text-sm mb-3 flex-wrap">
              <button
                onClick={() => navigateBreadcrumb('')}
                className="text-indigo-600 hover:underline font-medium"
              >
                {selectedRepo.name}
              </button>
              {pathParts.map((part, i) => (
                <span key={i} className="flex items-center gap-1">
                  <span className="text-gray-400">/</span>
                  <button
                    onClick={() => navigateBreadcrumb(pathParts.slice(0, i + 1).join('/'))}
                    className={i === pathParts.length - 1 ? 'text-gray-700 font-medium' : 'text-indigo-600 hover:underline'}
                  >
                    {part}
                  </button>
                </span>
              ))}
            </div>

            {blobContent ? (
              <div>
                <button
                  onClick={() => setBlobContent(null)}
                  className="text-sm text-gray-500 hover:text-indigo-600 mb-3 flex items-center gap-1"
                >
                  <ArrowLeft className="w-3 h-3" />
                  返回目录
                </button>
                {renderCodeViewer(blobContent)}
              </div>
            ) : (
              <div className="bg-white rounded-xl shadow-sm border border-gray-100 overflow-hidden">
               {treeData
                  .slice()
                  .sort((a, b) => (a.type === b.type ? a.name.localeCompare(b.name) : a.type === 'tree' ? -1 : 1))
                  .map((item) => (
                    <div
                      key={item.path}
                      onClick={() => navigateTree(item)}
                      className="flex items-center gap-3 px-4 py-2.5 border-b border-gray-50 last:border-0 hover:bg-gray-50 cursor-pointer transition-colors"
                    >
                      {item.type === 'tree' ? (
                        <Folder className="w-4 h-4 text-indigo-500" />
                      ) : (
                        <File className="w-4 h-4 text-gray-400" />
                      )}
                      <span className="text-sm text-gray-700 font-mono">{item.name}</span>
                      {item.size && (
                        <span className="ml-auto text-xs text-gray-400">{item.size} B</span>
                      )}
                    </div>
                  ))}
              </div>
            )}
          </div>
        )}

        {/* Commits Tab */}
        {activeTab === 'commits' && (
          <div className="bg-white rounded-xl shadow-sm border border-gray-100 overflow-hidden">
            {commits.map((commit) => (
              <div key={commit.sha} className="flex items-center gap-4 px-4 py-3 border-b border-gray-50 last:border-0 hover:bg-gray-50 transition-colors">
                <div className="w-8 h-8 rounded-full bg-indigo-100 flex items-center justify-center flex-shrink-0">
                  <GitCommit className="w-4 h-4 text-indigo-600" />
                </div>
                <div className="flex-1 min-w-0">
                  <p className="text-sm font-medium text-gray-800 truncate">{commit.message}</p>
                  <p className="text-xs text-gray-400 mt-0.5">{commit.author}</p>
                </div>
                <div className="flex items-center gap-3 flex-shrink-0">
                  <code className="text-xs font-mono bg-gray-100 text-gray-600 px-2 py-1 rounded">{commit.sha.slice(0, 7)}</code>
                  <span className="text-xs text-gray-400">{new Date(commit.date).toLocaleDateString('zh-CN')}</span>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    );
  }

  return (
    <div>
      <div className="flex items-center justify-between mb-6">
        <div>
          <h1 className="text-xl font-bold text-gray-800">代码仓库</h1>
          <p className="text-sm text-gray-500 mt-1">管理和浏览项目代码仓库</p>
        </div>
        <button
          onClick={() => setShowModal(true)}
          className="flex items-center gap-2 bg-indigo-600 text-white px-4 py-2.5 rounded-lg hover:bg-indigo-700 transition-colors text-sm font-medium"
        >
          <Plus className="w-4 h-4" />
          添加仓库
        </button>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
        {repos.map((repo) => (
          <div
            key={repo.id}
            onClick={() => openRepo(repo)}
            className="bg-white rounded-xl shadow-sm border border-gray-100 p-5 hover:shadow-md hover:border-indigo-200 cursor-pointer transition-all"
          >
            <div className="flex items-start justify-between mb-3">
              <div className="flex items-center gap-3">
                <div className="w-10 h-10 rounded-lg bg-indigo-100 flex items-center justify-center">
                  <Code2 className="w-5 h-5 text-indigo-600" />
                </div>
                <div>
                  <h3 className="font-semibold text-gray-800">{repo.name}</h3>
                  <div className="flex items-center gap-1 text-xs text-gray-400">
                    <GitBranch className="w-3 h-3" />
                    {repo.default_branch}
                  </div>
                </div>
              </div>
              <a
                href={repo.url}
                target="_blank"
                rel="noopener noreferrer"
                onClick={(e) => e.stopPropagation()}
                className="text-gray-400 hover:text-indigo-600 transition-colors"
              >
                <ExternalLink className="w-4 h-4" />
              </a>
            </div>
            <p className="text-sm text-gray-500 mb-3 line-clamp-2">{repo.description}</p>
            <div className="text-xs text-gray-400 font-mono truncate">{repo.url}</div>
          </div>
        ))}
      </div>

      {/* Create Modal */}
      {showModal && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
          <div className="bg-white rounded-xl shadow-xl w-full max-w-lg mx-4 p-6">
            <div className="flex items-center justify-between mb-5">
              <h3 className="text-lg font-semibold text-gray-800">添加仓库</h3>
              <button onClick={() => setShowModal(false)} className="text-gray-400 hover:text-gray-600">
                <X className="w-5 h-5" />
              </button>
            </div>
            <form onSubmit={handleCreate} className="space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">仓库名称</label>
                <input
                  type="text"
                  value={newRepo.name}
                  onChange={(e) => setNewRepo({ ...newRepo, name: e.target.value })}
                  placeholder="如: my-project"
                  className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
                  required
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">仓库地址</label>
                <input
                  type="url"
                  value={newRepo.url}
                  onChange={(e) => setNewRepo({ ...newRepo, url: e.target.value })}
                  placeholder="https://gitlab.com/group/repo"
                  className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
                  required
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">描述</label>
                <textarea
                  value={newRepo.description}
                  onChange={(e) => setNewRepo({ ...newRepo, description: e.target.value })}
                  placeholder="请输入仓库描述"
                  rows={3}
                  className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none resize-none"
                />
              </div>
              <div className="grid grid-cols-2 gap-4">
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-1">所属项目</label>
                  <select
                    value={newRepo.project_id}
                    onChange={(e) => setNewRepo({ ...newRepo, project_id: e.target.value })}
                    className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
                    required
                  >
                    <option value="">请选择项目</option>
                    {projects.map((p) => (
                      <option key={p.id} value={p.id}>{p.name}</option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-1">默认分支</label>
                  <input
                    type="text"
                    value={newRepo.default_branch}
                    onChange={(e) => setNewRepo({ ...newRepo, default_branch: e.target.value })}
                    placeholder="main"
                    className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none"
                  />
                </div>
              </div>
              <div className="flex justify-end gap-3 pt-2">
                <button type="button" onClick={() => setShowModal(false)} className="px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 rounded-lg transition-colors">
                  取消
                </button>
                <button type="submit" className="px-4 py-2 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 transition-colors">
                  添加
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
