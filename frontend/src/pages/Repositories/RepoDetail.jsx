import React from 'react';
import { ArrowLeft, Code2, File, Folder, GitBranch, GitCommit } from 'lucide-react';

function CodeViewer({ content, title }) {
  const lines = content.split('\n');
  return (
    <div className="bg-gray-900 rounded-lg overflow-hidden">
      <div className="flex items-center gap-2 px-4 py-2 bg-gray-800 border-b border-gray-700">
        <Code2 className="w-4 h-4 text-gray-400" />
        <span className="text-sm text-gray-300 font-mono">{title}</span>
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
}

function Breadcrumb({ repoName, pathParts, onNavigate }) {
  return (
    <div className="flex items-center gap-1 text-sm mb-3 flex-wrap">
      <button onClick={() => onNavigate('')} className="text-indigo-600 hover:underline font-medium">
        {repoName}
      </button>
      {pathParts.map((part, i) => (
        <span key={i} className="flex items-center gap-1">
          <span className="text-gray-400">/</span>
          <button
            onClick={() => onNavigate(pathParts.slice(0, i + 1).join('/'))}
            className={i === pathParts.length - 1 ? 'text-gray-700 font-medium' : 'text-indigo-600 hover:underline'}
          >
            {part}
          </button>
        </span>
      ))}
    </div>
  );
}

function FilesTab({ repo, treeData, pathParts, blobContent, onNavigateTree, onNavigateBreadcrumb, onBackToDir }) {
  return (
    <div>
      <Breadcrumb repoName={repo.name} pathParts={pathParts} onNavigate={onNavigateBreadcrumb} />
      {blobContent ? (
        <div>
          <button onClick={onBackToDir} className="text-sm text-gray-500 hover:text-indigo-600 mb-3 flex items-center gap-1">
            <ArrowLeft className="w-3 h-3" />
            返回目录
          </button>
          <CodeViewer content={blobContent} title={pathParts.join('/') || '文件'} />
        </div>
      ) : (
        <div className="bg-white rounded-xl shadow-sm border border-gray-100 overflow-hidden">
          {treeData
            .slice()
            .sort((a, b) => (a.type === b.type ? a.name.localeCompare(b.name) : a.type === 'tree' ? -1 : 1))
            .map((item) => (
              <div
                key={item.path}
                onClick={() => onNavigateTree(item)}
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
  );
}

function CommitsTab({ commits }) {
  return (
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
  );
}

export default function RepoDetail({
  repo, activeTab, setActiveTab, pathParts, treeData, commits, blobContent,
  onBack, onNavigateTree, onNavigateBreadcrumb, onBackToDir,
}) {
  return (
    <div>
      <div className="flex items-center gap-3 mb-6">
        <button onClick={onBack} className="flex items-center gap-1 text-sm text-gray-500 hover:text-indigo-600 transition-colors">
          <ArrowLeft className="w-4 h-4" />
          返回
        </button>
        <div className="flex items-center gap-2">
          <div className="w-8 h-8 rounded-lg bg-indigo-100 flex items-center justify-center">
            <Code2 className="w-4 h-4 text-indigo-600" />
          </div>
          <div>
            <h1 className="text-xl font-bold text-gray-800">{repo.name}</h1>
            <div className="flex items-center gap-2 text-xs text-gray-400">
              <GitBranch className="w-3 h-3" />
              {repo.default_branch}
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
            onClick={() => { setActiveTab(key); if (key === 'files') onBackToDir(); }}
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

      {activeTab === 'files' && (
        <FilesTab
          repo={repo}
          treeData={treeData}
          pathParts={pathParts}
          blobContent={blobContent}
          onNavigateTree={onNavigateTree}
          onNavigateBreadcrumb={onNavigateBreadcrumb}
          onBackToDir={onBackToDir}
        />
      )}
      {activeTab === 'commits' && <CommitsTab commits={commits} />}
    </div>
  );
}
