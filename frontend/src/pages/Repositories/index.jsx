import { useState, useEffect } from 'react';
import { GitBranch, Code2, ExternalLink, Plus } from 'lucide-react';
import { reposApi, projectsApi } from '../../api/client';
import { mockProjects, mockRepos, mockTree, mockTreeSrc, mockCommits, mockBlobContent } from './mock';
import RepoDetail from './RepoDetail';
import CreateRepoModal from './CreateRepoModal';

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

  if (selectedRepo) {
    return (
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

      {showModal && (
        <CreateRepoModal
          projects={projects}
          newRepo={newRepo}
          setNewRepo={setNewRepo}
          onClose={() => setShowModal(false)}
          onSubmit={handleCreate}
        />
      )}
    </div>
  );
}
