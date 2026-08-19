import { useState, useEffect, useMemo } from 'react';
import { useNavigate } from 'react-router-dom';
import { FileText, Plus, Search, Filter } from 'lucide-react';
import { requirementsApi } from '../../api/client';
import { flattenRequirements, getTypeGroup } from '../../utils/normalize';
import { mockRequirements, baFilterOptions, typeConfig, typeLabels, createEmptyForm, formFromRequirement, AI_ACTIONS, MOCK_AI_RESULTS } from './constants';
import { RequirementRow, StatsBar, SidePanel } from './components';

export default function Requirements() {
  const navigate = useNavigate();
  const [requirements, setRequirements] = useState(mockRequirements);
  const [selectedReq, setSelectedReq] = useState(null);
  const [showPanel, setShowPanel] = useState(false);
  const [panelMode, setPanelMode] = useState('view');
  const [searchQuery, setSearchQuery] = useState('');
  const [typeFilter, setTypeFilter] = useState('all');
  const [aiResult, setAiResult] = useState(null);
  const [aiLoading, setAiLoading] = useState(false);
  const [formData, setFormData] = useState(createEmptyForm());

  useEffect(() => {
    const load = async () => {
      try {
        const projectId = localStorage.getItem('selectedProjectId');
        if (!projectId) return;
        const res = await requirementsApi.list(projectId, true);
        if (res.data?.length) setRequirements(res.data);
      } catch { /* keep mock requirements */ }
    };
    load();
  }, []);

  const allRequirements = useMemo(() => flattenRequirements(requirements), [requirements]);
  const baStats = useMemo(() => {
    const counts = { business: 0, stakeholder: 0, solution: 0, transition: 0, linkedValue: 0 };
    for (const req of allRequirements) {
      const group = getTypeGroup(req.type);
      if (counts[group] !== undefined) counts[group] += 1;
      if (req.value_outcome) counts.linkedValue += 1;
    }
    return counts;
  }, [allRequirements]);

  const filteredRequirements = useMemo(() => {
    const needle = searchQuery.trim().toLowerCase();
    const matches = (req) => {
      const typeMatches = typeFilter === 'all' || getTypeGroup(req.type) === typeFilter;
      const textMatches = !needle || [req.title, req.description, req.value_outcome, req.stakeholder].some((value) => (value || '').toLowerCase().includes(needle));
      const childMatches = (req.children || []).some(matches);
      return (typeMatches && textMatches) || childMatches;
    };
    return requirements.filter(matches);
  }, [requirements, searchQuery, typeFilter]);

  const handleSelect = (req) => {
    setSelectedReq(req);
    setPanelMode('view');
    setShowPanel(true);
    setAiResult(null);
  };

  const handleCreate = () => {
    setSelectedReq(null);
    setPanelMode('create');
    setFormData(createEmptyForm());
    setShowPanel(true);
    setAiResult(null);
  };

  const handleSave = async () => {
    try {
      if (panelMode === 'create') {
        const projectId = localStorage.getItem('selectedProjectId');
        if (!projectId) {
          setShowPanel(false);
          return;
        }
        await requirementsApi.create({ ...formData, project_id: projectId });
      } else {
        await requirementsApi.update(selectedReq.id, formData);
      }
    } catch {
      if (panelMode === 'create') {
        const newReq = { ...formData, id: Date.now(), children: [], status: 'draft' };
        setRequirements([...requirements, newReq]);
      }
    }
    setShowPanel(false);
  };

  const handleAiAction = async (action, req) => {
    setSelectedReq(req);
    setShowPanel(true);
    setPanelMode('view');
    setAiLoading(true);
    setAiResult(null);

    const config = AI_ACTIONS[action];
    const requirementText = `${req.title}\n${req.description || ''}`.trim();
    try {
      const res = await config.api(config.buildPayload(req, requirementText));
      const content = res.data?.content || res.data?.suggestions || res.data;
      setAiResult({ type: action, label: config.label, content: typeof content === 'string' ? content : JSON.stringify(content, null, 2) });
    } catch {
      setAiResult({ type: action, label: config.label, content: MOCK_AI_RESULTS[action](req) });
    }
    setAiLoading(false);
  };

  return (
    <div className="flex gap-0 h-full">
      <div className={`flex-1 transition-all ${showPanel ? 'mr-96' : ''}`}>
        <div className="flex items-center justify-between mb-4">
          <div>
            <h1 className="text-xl font-bold text-gray-800">需求管理</h1>
            <p className="text-sm text-gray-500 mt-1">管理和跟踪所有项目需求</p>
          </div>
          <button onClick={handleCreate} className="flex items-center gap-2 bg-indigo-600 text-white px-4 py-2.5 rounded-lg hover:bg-indigo-700 transition-colors text-sm font-medium">
            <Plus className="w-4 h-4" />
            新建需求
          </button>
        </div>

        <StatsBar baStats={baStats} allCount={allRequirements.length} />

        <div className="flex items-center gap-3 mb-4">
          <div className="relative flex-1">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-400" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="搜索需求..."
              className="w-full pl-10 pr-4 py-2 border border-gray-200 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none text-sm"
            />
          </div>
          <button className="flex items-center gap-2 px-3 py-2 border border-gray-200 rounded-lg hover:bg-gray-50 text-sm text-gray-600">
            <Filter className="w-4 h-4" />
            筛选
          </button>
        </div>

        <div className="flex items-center gap-2 mb-4 flex-wrap">
          {baFilterOptions.map((option) => (
            <button
              key={option.value}
              onClick={() => setTypeFilter(option.value)}
              className={`px-3 py-1.5 rounded-full text-xs font-medium border transition-colors ${typeFilter === option.value ? 'bg-indigo-600 text-white border-indigo-600' : 'bg-white text-gray-600 border-gray-200 hover:border-indigo-200'}`}
            >
              {option.label}
            </button>
          ))}
        </div>

        <div className="flex items-center gap-3 mb-4 flex-wrap">
          {Object.entries(typeConfig).map(([type, cls]) => (
            <span key={type} className={`text-xs px-2 py-0.5 rounded-full ${cls}`}>{typeLabels[type] || type}</span>
          ))}
        </div>

        <div className="bg-white rounded-xl shadow-sm border border-gray-100">
          <div className="border-b border-gray-100 px-4 py-3 flex items-center gap-2 text-xs font-medium text-gray-500 uppercase">
            <FileText className="w-4 h-4" />
            需求列表 ({requirements.length})
          </div>
          {filteredRequirements
            .map((req) => (
              <RequirementRow key={req.id} req={req} onSelect={handleSelect} onAiAction={handleAiAction} />
            ))}
        </div>
      </div>

      {showPanel && (
        <SidePanel
          panelMode={panelMode}
          selectedReq={selectedReq}
          formData={formData}
          setFormData={setFormData}
          aiLoading={aiLoading}
          aiResult={aiResult}
          onClose={() => setShowPanel(false)}
          onSave={handleSave}
          onAiAction={handleAiAction}
          onEdit={() => { setPanelMode('edit'); setFormData(formFromRequirement(selectedReq)); }}
          navigate={navigate}
        />
      )}
    </div>
  );
}
