/** E19: group secondary detail panels behind URL-addressable sections.
 * Panels are mounted lazily on first open and stay mounted while hidden so
 * section switches and browser history keep unsaved input. The parent keys
 * this component by work item id to reset state when the item changes. */
import { useCallback, useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import CodingBrief from '../../components/CodingBrief';
import CodingPlanPanel from '../../components/CodingPlanPanel';
import CodingReviewPanel from '../../components/CodingReviewPanel';
import KnowledgeCapture from '../../components/KnowledgeCapture';
import RequirementAIPanel from './RequirementAIPanel';
import AcceptanceEvidencePanel from './AcceptanceEvidencePanel';
import TaskBookExportButton from './TaskBookExportButton';

type SectionId = 'coding' | 'knowledge' | 'ai' | 'acceptance';

type DetailItem = {
  id: string;
  key?: string | null;
  revision?: number | null;
  project_id?: string | null;
  acceptance_items?: Array<{ id?: string | null; text: string }> | null;
};

type Props = {
  item: DetailItem;
  onUpdated: (updated?: unknown) => void;
};

const SECTIONS: Array<{ id: SectionId; label: string; description: string }> = [
  { id: 'coding', label: '编码', description: '编码简报、计划与评审' },
  { id: 'knowledge', label: '知识', description: '知识草稿与发布' },
  { id: 'ai', label: 'AI', description: '需求完善、拆分与分诊' },
  { id: 'acceptance', label: '验收', description: '验收证据与任务书' },
];

function parseSection(value: string | null): SectionId | null {
  return value === 'coding' || value === 'knowledge' || value === 'ai' || value === 'acceptance' ? value : null;
}

export default function DetailSections({ item, onUpdated }: Props) {
  const [searchParams, setSearchParams] = useSearchParams();
  const activeSection = parseSection(searchParams.get('section'));
  const [opened, setOpened] = useState<Set<SectionId>>(() => new Set(activeSection ? [activeSection] : []));

  useEffect(() => {
    if (!activeSection) return;
    setOpened((current) => current.has(activeSection) ? current : new Set(current).add(activeSection));
  }, [activeSection]);

  const toggle = useCallback((id: SectionId) => {
    setOpened((current) => current.has(id) ? current : new Set(current).add(id));
    const next = new URLSearchParams(searchParams);
    if (activeSection === id) {
      next.delete('section');
    } else {
      next.set('section', id);
    }
    setSearchParams(next);
  }, [activeSection, searchParams, setSearchParams]);

  const isOpen = (id: SectionId) => activeSection === id;
  const sectionStyle = (id: SectionId) => ({ display: isOpen(id) ? undefined : 'none' });

  return (
    <section className="rounded-lg border border-gray-200 bg-white p-4 dark:border-gray-700 dark:bg-gray-800" aria-label="扩展面板" data-testid="detail-sections">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-200">扩展面板</h3>
        <div className="flex flex-wrap gap-1" role="group" aria-label="切换扩展面板">
          {SECTIONS.map((section) => {
            const expanded = isOpen(section.id);
            return (
              <button
                key={section.id}
                type="button"
                aria-expanded={expanded}
                aria-controls={`detail-section-${section.id}`}
                data-testid={`detail-section-toggle-${section.id}`}
                onClick={() => toggle(section.id)}
                className={`rounded-md border px-3 py-1 text-sm transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 ${expanded
                  ? 'border-blue-600 bg-blue-600 text-white'
                  : 'border-gray-300 text-gray-700 hover:bg-gray-100 dark:border-gray-600 dark:text-gray-200 dark:hover:bg-gray-700'}`}
              >
                {section.label}
              </button>
            );
          })}
        </div>
        <span className="text-xs text-gray-500 dark:text-gray-400">按需展开，未展开的面板不会加载数据。</span>
      </div>

      <div
        id="detail-section-coding"
        hidden={!isOpen('coding')}
        style={sectionStyle('coding')}
        className="mt-4 space-y-4"
        data-testid="detail-section-coding"
      >
        {opened.has('coding') && (
          <>
            <CodingBrief workItemId={item.id} />
            <CodingPlanPanel key={`plan-${item.id}`} workItemId={item.id} />
            <CodingReviewPanel key={`review-${item.id}`} workItemId={item.id} />
          </>
        )}
      </div>

      <div
        id="detail-section-knowledge"
        hidden={!isOpen('knowledge')}
        style={sectionStyle('knowledge')}
        className="mt-4 space-y-4"
        data-testid="detail-section-knowledge"
      >
        {opened.has('knowledge') && (
          item.project_id
            ? <KnowledgeCapture key={item.id} projectId={item.project_id} workItemId={item.id} />
            : <p className="text-sm text-gray-500 dark:text-gray-400">当前事项未关联项目，无法加载知识面板。</p>
        )}
      </div>

      <div
        id="detail-section-ai"
        hidden={!isOpen('ai')}
        style={sectionStyle('ai')}
        className="mt-4 space-y-4"
        data-testid="detail-section-ai"
      >
        {opened.has('ai') && (
          <RequirementAIPanel
            workItemId={item.id}
            projectId={item.project_id}
            sourceRevision={item.revision ?? 1}
            acceptanceItems={item.acceptance_items}
            onUpdated={onUpdated}
          />
        )}
      </div>

      <div
        id="detail-section-acceptance"
        hidden={!isOpen('acceptance')}
        style={sectionStyle('acceptance')}
        className="mt-4 space-y-4"
        data-testid="detail-section-acceptance"
      >
        {opened.has('acceptance') && (
          <>
            <TaskBookExportButton item={{ id: item.id, key: item.key, revision: item.revision }} />
            <AcceptanceEvidencePanel workItemId={item.id} revision={item.revision ?? 1} />
          </>
        )}
      </div>

      <ul className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-xs text-gray-500 dark:text-gray-400">
        {SECTIONS.map((section) => (
          <li key={section.id}><span className="font-medium">{section.label}</span>：{section.description}</li>
        ))}
      </ul>
    </section>
  );
}
