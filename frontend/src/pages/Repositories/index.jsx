import React from 'react';
import { useState, useEffect } from 'react';
import { AlertCircle, GitBranch, Code2, ExternalLink, Plus } from 'lucide-react';
import { reposApi, projectsApi } from '../../api/client';
import RepoDetail from './RepoDetail';
import CreateRepoModal from './CreateRepoModal';

export default function Repositories() {
  const [repos, setRepos] = useState([]);
  const [projects, setProjects] = useState([]);
  const [selectedRepo, setSelectedRepo] = useState(null);
  const [activeTab, setActiveTab] = useState('files');
  const [currentPath, setCurrentPath] = useState('');
  const [treeData, setTreeData] = useState([]);
  const [commits, setCommits] = useState([]);
  const [blobContent, setBlobContent] = useState(null);
  const [treeError, setTreeError] = useState(false);
  const [showModal, setShowModal] = useState(false);
  const [createError, setCreateError] = useState('');
  const [creating, setCreating] = useState(false);
  const [reposState, setReposState] = useState('loading'); // 'loading' | 'ready' | 'error'
  const [newRepo, setNewRepo] = useState({ name: '', url: '', description: '', project_id: '', default_branch: 'main' });

  useEffect(() => {
    const load = async () => {
      try {
        const res = await projectsApi.list();
        setProjects(res.data || []);
        setReposState('ready');
      } catch {
        setProjects([]);
      }
      try {
        const res = await reposApi.list();
        setRepos(res.data || []);
        setReposState('ready');
      } catch {
        setRepos([]);
        setReposState('error');
      }
    };
    load();
  }, []);

  const openRepo = async (repo) => {
    setSelectedRepo(repo);
    setActiveTab('files');
    setCurrentPath('');
    setBlobContent(null);
    setTreeError(false);
    try {
      const res = await reposApi.getTree(repo.id, repo.default_branch, '');
      setTreeData(res.data || []);
      setTreeError(false);
    } catch {
      // 读取失败不展示示例代码：空树 + 显式错误，可重试。
      setTreeData([]);
      setTreeError(true);
    }
    try {
      const res = await reposApi.getCommits(repo.id, repo.default_branch, '', 20);
      setCommits(res.data || []);
    } catch {
      setCommits([]);
    }
  };

  const navigateTree = async (item) => {
    if (item.type === 'tree') {
      const newPath = item.path;
      setCurrentPath(newPath);
      setBlobContent(null);
      try {
        const res = await reposApi.getTree(selectedRepo.id, selectedRepo.default_branch, newPath);
        setTreeData(res.data || []);
        setTreeError(res.data?.length ? false : true);
      } catch {
        setTreeData([]);
        setTreeError(true);
      }
    } else {
      try {
        const res = await reposApi.getBlob(selectedRepo.id, selectedRepo.default_branch, item.path);
        setBlobContent(res.data?.content ?? null);
      } catch {
        // 读取失败不展示假源码。
        setBlobContent(null);
        setTreeError(true);
      }
    }
  };

  const navigateBreadcrumb = async (targetPath) => {
    setCurrentPath(targetPath);
    setBlobContent(null);
    try {
      const res = await reposApi.getTree(selectedRepo.id, selectedRepo.default_branch, targetPath);
      setTreeData(res.data || []);
      setTreeError(res.data?.length ? false : true);
    } catch {
      setTreeData([]);
      setTreeError(true);
    }
  };

  const handleCreate = async (e) => {
    e.preventDefault();
    setCreating(true);
    setCreateError('');
    try {
      const res = await reposApi.create(newRepo);
      // Only the backend receipt (with a real ID) enters the list.
      setRepos([res.data, ...repos]);
      setShowModal(false);
      setNewRepo({ name: '', url: '', description: '', project_id: '', default_branch: 'main' });
    } catch {
      // 创建失败：不追加本地假记录，保留表单供修正后重试。
      setCreateError('创建仓库失败，请检查配置后重试');
    } finally {
      setCreating(false);
    }
  };

  const pathParts = currentPath ? currentPath.split('/') : [];

  if (selectedRepo) {
    return (
      <div>
        {treeError && (
          <div className="mb-4 flex items-center gap-2 rounded-lg border border-red-100 bg-red-50 px-4 py-3 text-sm text-red-700" data-testid="repo-tree-error">
            <AlertCircle className="w-4 h-4" />
            仓库内容加载失败，未显示任何文件
          </div>
        )}
        <RepoDetail
          repo={selectedRepo}
          activeTab={activeTab}
          setActiveTab={setActiveTab}
          pathParts={pathParts}
          treeData={treeData}
          commits={commits}
          blobContent={blobContent}
          onBack={() => { setSelectedRepo(null); setBlobContent(null); setCurrentPath(''); }}
          onNavigateTree={navigateTree}
          onNavigateBreadcrumb={navigateBreadcrumb}
          onBackToDir={() => setBlobContent(null)}
        />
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

      {reposState === 'error' && (
        <div className="mb-4 flex items-center gap-2 rounded-lg border border-red-100 bg-red-50 px-4 py-3 text-sm text-red-700" data-testid="repos-load-error">
          <AlertCircle className="w-4 h-4" />
          仓库列表加载失败
        </div>
      )}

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

      {reposState === 'ready' && repos.length === 0 && (
        <div className="text-center py-12 text-gray-400 text-sm">暂无仓库</div>
      )}

      {showModal && (
        <CreateRepoModal
          projects={projects}
          newRepo={newRepo}
          setNewRepo={setNewRepo}
          error={createError}
          submitting={creating}
          onClose={() => { setShowModal(false); setCreateError(''); }}
          onSubmit={handleCreate}
        />
      )}
    </div>
  );
}
