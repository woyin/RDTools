/**
 * JR-U01: full-page work item detail with permalinks (/browse/:key).
 *
 * Loads an item by key (alias keys redirect to the canonical key), renders
 * header + fields panel + description + subtasks + links + attachments +
 * comments + activity history, with optimistic-concurrency saves (409 keeps
 * the user's input and offers a refresh).
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { activitiesApi, attachmentsApi, commentsApi, gitIntegrationApi, teamsApi, watchesApi, workItemsApi } from '../../api/client';
import { currentUserId, rememberRecentWorkItem } from '../../lib/recentWorkItems';
import MarkdownEditor from '../../components/MarkdownEditor';
import MarkdownView from '../../components/MarkdownView';
import { useProjectStream, type ProjectStreamEvent } from '../../hooks/useProjectStream';
import TimeTrackingPanel from './TimeTrackingPanel';
import RequirementAIPanel from './RequirementAIPanel';
import DuplicateWarning from '../../components/DuplicateWarning';
import PlanningAssociationsPanel from './PlanningAssociationsPanel';
import TaskBookExportButton from './TaskBookExportButton';
import AcceptanceEvidencePanel from './AcceptanceEvidencePanel';
import { describeApiError } from '../../lib/apiError';

type WorkItem = {
  id: string;
  title: string;
  description?: string | null;
  type: string;
  status: string;
  priority: string;
  revision?: number;
  number?: number | null;
  key?: string | null;
  canonical_key?: string | null;
  project_id?: string | null;
  parent_id?: string | null;
  owner_id?: string | null;
  reporter_id?: string | null;
  story_points?: number | null;
  resolution?: string | null;
  labels?: string[];
  acceptance_items?: Array<{ id?: string | null; text: string }> | null;
  start_date?: string | null;
  due_date?: string | null;
  original_estimate?: number | null;
  remaining_estimate?: number | null;
  sprint?: { id: string; name: string; status: string } | null;
};

const statusLabels: Record<string, string> = {
  needs_triage: '待整理',
  needs_review: '待评审',
  ready_for_planning: '待排期',
  in_progress: '进行中',
  needs_validation: '待验证',
  done: '已完成',
  closed: '已关闭',
};

const typeLabels: Record<string, string> = {
  epic: '史诗', story: '故事', subtask: '子任务', requirement: '需求',
  bug: '缺陷', change: '变更', task: '任务', idea: '想法',
  decision_follow_up: '决策跟进', technical_debt: '技术债',
};

const priorityLabels: Record<string, string> = {
  critical: '紧急', high: '高', medium: '中', low: '低',
};

const resolutionLabels: Record<string, string> = {
  done: '已完成', wont_do: '不做', duplicate: '重复',
  cannot_reproduce: '无法复现', obsolete: '过时',
};

const activityLabels: Record<string, string> = {
  'work_item.created': '创建事项', 'work_item.updated': '更新事项',
  'work_item.status_changed': '变更状态', 'work_item.status': '变更状态',
  'work_item.rank': '调整排序', 'work_item.deleted': '删除事项',
  'comment.created': '发表评论', 'comment.updated': '编辑评论', 'comment.deleted': '删除评论',
  'work_item.assigned': '分配负责人', 'work_item.bulk_edit': '批量编辑事项',
};

const linkTypeLabels: Record<string, string> = {
  blocks: '阻塞', blocked_by: '被阻塞', duplicates: '重复', relates_to: '关联',
};

function NotFound({ code }: { code: 'not_found' | 'forbidden' }) {
  const forbidden = code === 'forbidden';
  return (
    <div className="flex flex-col items-center justify-center py-24 text-center" data-testid={code === 'forbidden' ? 'detail-forbidden' : 'detail-not-found'}>
      <div className="text-4xl mb-3">{forbidden ? '🔒' : '🔍'}</div>
      <h2 className="text-lg font-semibold text-gray-800 dark:text-gray-100 mb-1">
        {forbidden ? '无权访问该事项' : '未找到该事项'}
      </h2>
      <p className="text-sm text-gray-500 dark:text-gray-400 mb-4">
        {forbidden ? '你可能不是该项目成员。' : '链接可能已失效，或事项已被删除。'}
      </p>
      <Link to="/work-items" className="text-sm text-blue-600 dark:text-blue-400 hover:underline">返回事项列表</Link>
    </div>
  );
}

export default function WorkItemDetailPage() {
  const { key = '' } = useParams();
  return <WorkItemDetail key={key} itemKey={key} />;
}

export function WorkItemDetail({ itemKey = '', itemId, onChanged }: { itemKey?: string; itemId?: string; onChanged?: () => void }) {
  const key = itemKey;
  const navigate = useNavigate();

  const [item, setItem] = useState<WorkItem | null>(null);
  const [errorKind, setErrorKind] = useState<'not_found' | 'forbidden' | null>(null);
  const [transitions, setTransitions] = useState<Array<{ to_status: string; to_category: string; source: string }>>([]);
  const [members, setMembers] = useState<Array<{ user_id: string; username?: string; full_name?: string }>>([]);
  const [children, setChildren] = useState<WorkItem[]>([]);
  const [links, setLinks] = useState<Array<{ id: string; link_type: string; direction: string; blocker_done?: boolean | null; source: { id: string; key?: string | null; title: string; status: string }; target: { id: string; key?: string | null; title: string; status: string } }>>([]);
  const [linkActionError, setLinkActionError] = useState('');
  const [attachments, setAttachments] = useState<Array<{ id: string; filename: string }>>([]);
  const [comments, setComments] = useState<Array<{ id: string; content: string; user_name?: string; created_at: string }>>([]);
  const [activities, setActivities] = useState<Array<{ id: string; action: string; created_at: string; user_name?: string }>>([]);
  const [gitLinks, setGitLinks] = useState<Array<{ id: string; link_type: string; external_id: string; title: string; url?: string | null; branch?: string | null; author?: string | null; integration_name: string; provider: string }>>([]);
  const [gitLinksError, setGitLinksError] = useState('');
  const [conflict, setConflict] = useState(false);
  const [saveError, setSaveError] = useState('');
  const [copied, setCopied] = useState(false);
  // JR-U08: manual watch/unwatch of this item.
  const [watching, setWatching] = useState(false);
  const [watcherCount, setWatcherCount] = useState(0);

  // Draft form state (kept across conflict refreshes).
  const [titleDraft, setTitleDraft] = useState('');
  const [descriptionDraft, setDescriptionDraft] = useState('');
  const [labelsDraft, setLabelsDraft] = useState('');

  const [newSubtaskTitle, setNewSubtaskTitle] = useState('');
  const [newLinkType, setNewLinkType] = useState('relates_to');
  const [newLinkTarget, setNewLinkTarget] = useState('');
  const [newComment, setNewComment] = useState('');
  const [saving, setSaving] = useState(false);
  const aliasRedirected = useRef(false);

  const applyItem = useCallback((data: WorkItem) => {
    setItem(data);
    setTitleDraft(data.title);
    setDescriptionDraft(data.description || '');
    setLabelsDraft((data.labels || []).join(', '));
  }, []);

  // Load by key; alias keys redirect to the canonical key.
  useEffect(() => {
    let cancelled = false;
    (async () => {
      setErrorKind(null);
      setLinkActionError('');
      try {
        const res = itemId ? await workItemsApi.get(itemId) : await workItemsApi.getByKey(key);
        if (cancelled) return;
        const data = res.data as WorkItem;
        if (!itemId && !aliasRedirected.current && data.canonical_key && data.canonical_key.toLowerCase() !== key.toLowerCase()) {
          aliasRedirected.current = true;
          navigate(`/browse/${data.canonical_key}`, { replace: true });
          return;
        }
        applyItem(data);
        try {
          const tr = await workItemsApi.transitions(data.id);
          if (!cancelled) setTransitions(tr.data.transitions || []);
        } catch { /* transitions optional */ }
        const [kids, linkList, atts, cmts, acts] = await Promise.all([
          workItemsApi.children(data.id).catch(() => ({ data: [] })),
          workItemsApi.links.list(data.id).catch((err) => {
            if (!cancelled) setLinkActionError(`关联加载失败：${describeApiError(err)}`);
            return { data: [] };
          }),
          attachmentsApi.list('work_item', data.id).catch(() => ({ data: [] })),
          commentsApi.list('work_item', data.id).catch(() => ({ data: [] })),
          data.project_id
            ? activitiesApi.listEntity(data.project_id, 'work_item', data.id).catch(() => ({ data: [] }))
            : Promise.resolve({ data: [] }),
        ]);
        if (cancelled) return;
        setChildren(kids.data as WorkItem[]);
        setLinks(linkList.data as typeof links);
        setAttachments(atts.data as typeof attachments);
        setComments(cmts.data as typeof comments);
        setActivities(acts.data as typeof activities);
        setGitLinksError('');
        if (data.project_id && typeof gitIntegrationApi?.workItemLinks === 'function') {
          try {
            const gitResponse = await gitIntegrationApi.workItemLinks(data.id);
            if (!cancelled) setGitLinks((gitResponse.data as { links?: typeof gitLinks }).links || []);
          } catch (gitError) {
            if (!cancelled) setGitLinksError(`Git 关联加载失败：${describeApiError(gitError)}`);
          }
        } else {
          setGitLinks([]);
        }
        if (data.project_id) {
          try {
            const users = await teamsApi.listUsers(data.project_id);
            if (!cancelled) {
              setMembers((users.data as Array<{
                id: string;
                username: string;
                full_name?: string | null;
                user_kind?: string;
              }>).filter((user) => user.user_kind !== 'agent').map((user) => ({
                user_id: user.id,
                username: user.username,
                full_name: user.full_name ?? undefined,
              })));
            }
          } catch { /* members optional */ }
        }
        // JR-U08: watch state (best effort — failures keep the button usable).
        try {
          const [checkRes, countRes] = await Promise.all([
            watchesApi.check('work_item', data.id),
            watchesApi.count('work_item', data.id),
          ]);
          if (!cancelled) {
            setWatching(Boolean((checkRes.data as { watching?: boolean })?.watching));
            setWatcherCount(Number((countRes.data as { count?: number })?.count ?? 0));
          }
        } catch { /* watch state optional */ }
      } catch (err) {
        if (cancelled) return;
        const status = (err as { response?: { status?: number } })?.response?.status;
        setErrorKind(status === 403 ? 'forbidden' : 'not_found');
      }
    })();
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, itemId]);

  useEffect(() => {
    if (!item?.key || !item.project_id) return;
    rememberRecentWorkItem(currentUserId(), {
      id: item.id,
      key: item.canonical_key || item.key,
      title: item.title,
      project_id: String(item.project_id),
    });
  }, [item?.id, item?.key, item?.canonical_key, item?.title, item?.project_id]);

  const memberName = useCallback((userId?: string | null) => {
    if (!userId) return '—';
    const m = members.find((entry) => entry.user_id === userId);
    return m?.full_name || m?.username || userId.slice(0, 8);
  }, [members]);

  /** JR-U08: subscribe/unsubscribe the current user from this item. */
  const toggleWatch = useCallback(async () => {
    if (!item) return;
    try {
      if (watching) {
        await watchesApi.remove('work_item', item.id);
        setWatching(false);
        setWatcherCount((count) => Math.max(0, count - 1));
      } else {
        await watchesApi.add({ entity_type: 'work_item', entity_id: item.id });
        setWatching(true);
        setWatcherCount((count) => count + 1);
      }
    } catch (err) { setSaveError(`关注保存失败：${describeApiError(err)}`); }
  }, [item, watching]);

  /** CAS save: PUT only changed fields with expected_revision; 409 keeps input. */
  const save = useCallback(async (changes: Record<string, unknown>) => {
    if (!item || saving) return;
    setSaving(true);
    setSaveError('');
    try {
      const res = await workItemsApi.update(item.id, {
        ...changes,
        expected_revision: item.revision,
      });
      setConflict(false);
      applyItem(res.data as WorkItem);
      onChanged?.();
    } catch (err) {
      const status = (err as { response?: { status?: number } })?.response?.status;
      if (status === 409) setConflict(true);
      setSaveError(`保存失败：${describeApiError(err)}`);
    } finally {
      setSaving(false);
    }
  }, [item, saving, applyItem, onChanged]);

  const refreshKeepingInput = useCallback(async () => {
    if (!item) return;
    try {
      const res = await workItemsApi.get(item.id);
      // Keep drafts (title/description/labels) so the user's input is not lost.
      setItem(res.data as WorkItem);
      setConflict(false);
    } catch { /* keep state */ }
  }, [item]);

  // JR-U10: live detail — a colleague's edit (status, assignee, fields) or
  // comment lands here without a manual refresh. Own events are suppressed
  // by the hook; while a conflict banner is up we do not fight the user's
  // resolution.
  useProjectStream(item?.project_id ?? null, {
    onEvent: useCallback(
      (event: ProjectStreamEvent) => {
        if (!item || event.entity_id !== item.id) return;
        if (event.entity_type === 'work_item') {
          if (!conflict) void refreshKeepingInput();
        } else if (event.entity_type === 'comment') {
          commentsApi
            .list('work_item', item.id)
            .then((res) => setComments(res.data as typeof comments))
            .catch(() => undefined);
        }
      },
      [item, conflict, refreshKeepingInput],
    ),
  });

  const copyLink = useCallback(() => {
    navigator.clipboard?.writeText(item?.key ? `${window.location.origin}/browse/${item.key}` : window.location.href).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    }).catch(() => undefined);
  }, [item?.key]);

  const addChild = useCallback(async () => {
    if (!item || !newSubtaskTitle.trim() || !item.project_id) return;
    try {
    const res = await workItemsApi.create({
      title: newSubtaskTitle.trim(),
      project_id: item.project_id,
      parent_id: item.id,
      type: 'subtask',
    });
    setChildren((prev) => [...prev, res.data as WorkItem]);
    setNewSubtaskTitle('');
    } catch (err) { setSaveError(`创建子任务失败：${describeApiError(err)}`); }
  }, [item, newSubtaskTitle]);

  const addLink = useCallback(async () => {
    if (!item || !newLinkTarget.trim()) return;
    setLinkActionError('');
    try {
      const target = await workItemsApi.getByKey(newLinkTarget.trim());
      const res = await workItemsApi.links.create(item.id, {
        link_type: newLinkType,
        target_id: (target.data as WorkItem).id,
      });
      setLinks((prev) => [...prev, res.data as typeof links[number]]);
      setNewLinkTarget('');
    } catch (error: unknown) {
      setLinkActionError(`添加关联失败：${describeApiError(error)}`);
    }
  }, [item, newLinkType, newLinkTarget]);

  const removeLink = useCallback(async (linkId: string) => {
    if (!item) return;
    setLinkActionError('');
    try {
      await workItemsApi.links.remove(item.id, linkId);
      setLinks((prev) => prev.filter((l) => l.id !== linkId));
    } catch (error: unknown) {
      setLinkActionError(`移除关联失败：${describeApiError(error)}`);
    }
  }, [item]);

  const addComment = useCallback(async () => {
    if (!item || !newComment.trim()) return;
    try {
    const res = await commentsApi.create('work_item', item.id, { content: newComment.trim() });
    setComments((prev) => [...prev, res.data as typeof comments[number]]);
    setNewComment('');
    } catch (err) { setSaveError(`评论保存失败：${describeApiError(err)}`); }
  }, [item, newComment]);

  const commitLabels = useCallback(() => {
    const labels = labelsDraft.split(',').map((s) => s.trim()).filter(Boolean);
    void save({ labels });
  }, [labelsDraft, save]);

  const panel = 'rounded-lg border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 p-4';
  const input = 'w-full rounded border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700 px-2 py-1 text-sm text-gray-800 dark:text-gray-100';

  if (errorKind) return <NotFound code={errorKind} />;
  if (!item) return <div className="p-6 text-sm text-gray-500 dark:text-gray-400" data-testid="detail-loading">加载中...</div>;

  const otherLinks = links.filter((l) => l.direction === 'incoming' || l.direction === 'outgoing');

  return (
    <div className="p-6 max-w-6xl mx-auto text-gray-900 dark:text-gray-100" data-testid="work-item-detail-page">
      {conflict && (
        <div className="mb-4 rounded border border-amber-300 bg-amber-50 dark:bg-amber-900/30 px-4 py-2 text-sm text-amber-800 dark:text-amber-200 flex items-center justify-between" data-testid="conflict-banner">
          <span>事项已被其他人更新，你的修改尚未保存且未丢失。</span>
          <button type="button" onClick={refreshKeepingInput} className="underline" data-testid="conflict-refresh">刷新（保留输入）</button>
        </div>
      )}

      {saveError && <p role="alert" data-testid="detail-save-error" className="mb-3 text-red-600 dark:text-red-300">{saveError}</p>}
      {/* Header */}
      <div className="mb-4">
        <div className="flex items-center gap-2 text-sm text-gray-500 dark:text-gray-400 mb-1">
          <span>{typeLabels[item.type] || item.type}</span>
          <span data-testid="detail-key" className="font-mono">{item.key}</span>
          <button type="button" onClick={copyLink} className="text-blue-600 dark:text-blue-400 hover:underline" data-testid="copy-link">
            {copied ? '已复制' : '复制链接'}
          </button>
          <button
            type="button"
            onClick={() => void toggleWatch()}
            data-testid="watch-toggle"
            className={`hover:underline ${watching ? 'text-amber-600 dark:text-amber-400' : 'text-blue-600 dark:text-blue-400'}`}
          >
            {watching ? '取消关注' : '关注'}
          </button>
          <span data-testid="watcher-count">{watcherCount} 人关注</span>
        </div>
        <input
          value={titleDraft}
          onChange={(e) => setTitleDraft(e.target.value)}
          onBlur={() => { if (titleDraft.trim() && titleDraft !== item.title) void save({ title: titleDraft.trim() }); }}
          className="w-full border border-transparent hover:border-gray-300 dark:hover:border-gray-600 focus:border-blue-500 dark:focus:border-blue-400 rounded px-2 py-1 text-xl font-semibold bg-transparent text-gray-900 dark:text-gray-100 dark:text-gray-50"
          data-testid="detail-title-input"
        />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        {/* Main column */}
        <div className="lg:col-span-2 space-y-4">
          <section className={panel} data-testid="detail-description">
            <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-200 mb-2">描述</h3>
            <MarkdownEditor
              value={descriptionDraft}
              onChange={setDescriptionDraft}
              members={members}
              entityType="work_item"
              entityId={item.id}
              rows={6}
              testId="detail-description"
            />
            {descriptionDraft !== (item.description || '') && (
              <button
                type="button"
                onClick={() => void save({ description: descriptionDraft })}
                className="mt-2 px-3 py-1 rounded bg-blue-600 text-white text-sm"
                data-testid="detail-description-save"
              >
                保存描述
              </button>
            )}
          </section>

          <DuplicateWarning
            title={item.title}
            description={item.description || ''}
            projectId={item.project_id || undefined}
            workItemId={item.id}
            onLinked={() => void workItemsApi.links.list(item.id).then((response) => setLinks(response.data as typeof links)).catch(() => undefined)}
          />

          <section className={panel} data-testid="detail-subtasks">
            <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-200 mb-2">子任务（{children.length}）</h3>
            <ul className="mb-2 space-y-1">
              {children.map((child) => (
                <li key={child.id} className="text-sm">
                  <Link to={`/browse/${child.key}`} className="font-mono text-xs text-gray-500 dark:text-gray-400 mr-2">{child.key}</Link>
                  <span className="text-gray-800 dark:text-gray-100">{child.title}</span>
                  <span className="ml-2 text-xs text-gray-500 dark:text-gray-400">{statusLabels[child.status] || child.status}</span>
                </li>
              ))}
            </ul>
            <div className="flex gap-2">
              <input
                value={newSubtaskTitle}
                onChange={(e) => setNewSubtaskTitle(e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter') void addChild(); }}
                placeholder="新建子任务标题"
                className={input}
                data-testid="add-subtask-input"
              />
              <button type="button" onClick={() => void addChild()} className="px-3 py-1 rounded bg-blue-600 text-white text-sm" data-testid="add-subtask-btn">创建</button>
            </div>
          </section>

          <section className={panel} data-testid="detail-links">
            <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-200 mb-2">关联（{otherLinks.length}）</h3>
            <ul className="mb-2 space-y-1">
              {otherLinks.map((l) => {
                const other = l.direction === 'outgoing' ? l.target : l.source;
                const linkLabel = l.link_type === 'blocks'
                  ? (l.direction === 'incoming' ? '被阻塞' : '阻塞')
                  : (linkTypeLabels[l.link_type] || l.link_type);
                return (
                  <li key={l.id} className="flex items-center gap-2 text-sm">
                    <span className="text-xs text-gray-500 dark:text-gray-400">{linkLabel}</span>
                    <Link to={`/browse/${other.key}`} className="font-mono text-xs text-blue-600 dark:text-blue-400">{other.key}</Link>
                    <span className="text-gray-800 dark:text-gray-100">{other.title}</span>
                    {l.link_type === 'blocks' && l.direction === 'incoming' && (
                      <span className={`text-xs ${l.blocker_done ? 'text-green-700' : 'text-amber-700'}`}>
                        {l.blocker_done === true ? '前置已完成' : l.blocker_done === false ? '前置未完成' : '前置状态未知'}
                      </span>
                    )}
                    <button type="button" onClick={() => void removeLink(l.id)} className="ml-auto text-xs text-red-500" data-testid="remove-link-btn">移除</button>
                  </li>
                );
              })}
            </ul>
            {linkActionError && <p role="alert" data-testid="link-action-error" className="mb-2 text-sm text-red-700">{linkActionError}</p>}
            <div className="flex gap-2">
              <select value={newLinkType} onChange={(e) => setNewLinkType(e.target.value)} className={input} data-testid="link-type-select">
                <option value="relates_to">关联</option>
                <option value="blocks">阻塞</option>
                <option value="blocked_by">被阻塞于</option>
                <option value="duplicates">重复</option>
              </select>
              <input
                value={newLinkTarget}
                onChange={(e) => setNewLinkTarget(e.target.value)}
                placeholder="目标事项 key，如 PROJ-12"
                className={input}
                data-testid="link-target-input"
              />
              <button type="button" onClick={() => void addLink()} className="px-3 py-1 rounded bg-blue-600 text-white text-sm" data-testid="add-link-btn">添加</button>
            </div>
          </section>

          <section className={panel} data-testid="detail-attachments">
            <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-200 mb-2">附件（{attachments.length}）</h3>
            <ul className="text-sm">
              {attachments.map((a) => (
                <li key={a.id} className="text-gray-800 dark:text-gray-100">{a.filename}</li>
              ))}
            </ul>
          </section>

          <section className={panel} data-testid="detail-comments">
            <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-200 mb-2">评论（{comments.length}）</h3>
            <ul className="mb-2 space-y-2">
              {comments.map((c) => (
                <li key={c.id} className="text-sm border-b border-gray-100 dark:border-gray-700 pb-2">
                  <div className="text-xs text-gray-500 dark:text-gray-400">{c.user_name || '用户'} · {new Date(c.created_at).toLocaleString()}</div>
                  <MarkdownView content={c.content} testId="comment-content" />
                </li>
              ))}
            </ul>
            <MarkdownEditor
              value={newComment}
              onChange={setNewComment}
              members={members}
              entityType="work_item"
              entityId={item.id}
              rows={3}
              testId="detail-comment"
            />
            <button
              type="button"
              onClick={() => void addComment()}
              className="mt-2 px-3 py-1 rounded bg-blue-600 text-white text-sm"
              data-testid="add-comment-btn"
            >
              评论
            </button>
          </section>

          <section className={panel} data-testid="detail-activity">
            <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-200 mb-2">历史（{activities.length}）</h3>
            <ul className="text-sm space-y-1">
              {activities.map((a) => (
                <li key={a.id} className="text-gray-600 dark:text-gray-300">
                  <span className="text-xs text-gray-400">{new Date(a.created_at).toLocaleString()}</span>{' '}
                  {a.user_name || '用户'} {activityLabels[a.action] || (a.action.includes('.') ? '更新记录' : a.action)}
                </li>
              ))}
            </ul>
          </section>

          <TimeTrackingPanel
            workItemId={item.id}
            revision={item.revision ?? 1}
            originalEstimate={item.original_estimate ?? null}
            remainingEstimate={item.remaining_estimate ?? null}
            onSaveEstimates={async (values) => {
              const response = await workItemsApi.update(item.id, {
                ...values,
                expected_revision: item.revision,
              });
              applyItem(response.data as WorkItem);
            }}
          />

          <section className={panel} data-testid="detail-git-links">
            <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-200 mb-2">开发关联（{gitLinks.length}）</h3>
            {gitLinksError && <p role="alert" className="mb-2 text-sm text-red-700">{gitLinksError}</p>}
            {gitLinks.length ? (
              <ul className="space-y-2">
                {gitLinks.map((link) => (
                  <li key={link.id} className="flex flex-wrap items-center gap-2 text-sm">
                    <span className="rounded bg-gray-100 dark:bg-gray-700 px-2 py-0.5 text-xs text-gray-600 dark:text-gray-300">{link.link_type === 'pull_request' ? 'PR' : link.link_type === 'commit' ? '提交' : '分支'}</span>
                    {link.url ? <a href={link.url} target="_blank" rel="noreferrer" className="text-blue-600 hover:underline">{link.title || link.external_id}</a> : <span className="font-mono text-xs text-gray-700 dark:text-gray-200">{link.title || link.external_id}</span>}
                    {link.branch && <span className="font-mono text-xs text-gray-500 dark:text-gray-400">{link.branch}</span>}
                    <span className="text-xs text-gray-400">{link.integration_name} · {link.provider}{link.author ? ` · ${link.author}` : ''}</span>
                  </li>
                ))}
              </ul>
            ) : !gitLinksError ? (
              <p className="text-sm text-gray-400">暂无关联提交、分支或 PR。请在 Git 提交信息、分支名或 PR 标题/描述中加入事项编号。</p>
            ) : null}
          </section>
          <TaskBookExportButton item={{ id: item.id, key: item.key, revision: item.revision }} />
          <AcceptanceEvidencePanel workItemId={item.id} revision={item.revision ?? 1} />
          <RequirementAIPanel
            workItemId={item.id}
            projectId={item.project_id}
            sourceRevision={item.revision ?? 1}
            acceptanceItems={item.acceptance_items}
            onUpdated={(updated) => {
              if (updated && typeof updated === 'object' && 'id' in updated) applyItem(updated as WorkItem);
              void workItemsApi.children(item.id).then((response) => setChildren(response.data || [])).catch(() => undefined);
            }}
          />
        </div>

        {/* Fields sidebar */}
        <aside className="space-y-4">
          <div className={panel} data-testid="detail-fields">
            <dl className="space-y-3 text-sm">
              <div>
                <dt className="text-xs text-gray-500 dark:text-gray-400 mb-1">状态</dt>
                <dd>
                  <select
                    value={item.status}
                    onChange={(e) => void save({ status: e.target.value })}
                    className={input}
                    data-testid="detail-status-select"
                  >
                    {statusLabels[item.status] && (
                      <option value={item.status}>{statusLabels[item.status]}</option>
                    )}
                    {transitions.map((t) => (
                      <option key={t.to_status} value={t.to_status}>{statusLabels[t.to_status] || t.to_status}</option>
                    ))}
                  </select>
                </dd>
              </div>
              <div>
                <dt className="text-xs text-gray-500 dark:text-gray-400 mb-1">负责人</dt>
                <dd>
                  <select
                    value={item.owner_id || ''}
                    onChange={(e) => void save({ owner_id: e.target.value || null })}
                    className={input}
                    data-testid="detail-assignee-select"
                  >
                    <option value="">未分配</option>
                    {members.map((m) => (
                      <option key={m.user_id} value={m.user_id}>{m.full_name || m.username || m.user_id.slice(0, 8)}</option>
                    ))}
                  </select>
                </dd>
              </div>
              <div>
                <dt className="text-xs text-gray-500 dark:text-gray-400">报告人</dt>
                <dd className="text-gray-800 dark:text-gray-100">{memberName(item.reporter_id)}</dd>
              </div>
              <div>
                <dt className="text-xs text-gray-500 dark:text-gray-400 mb-1">优先级</dt>
                <dd>
                  <select
                    value={item.priority}
                    onChange={(e) => void save({ priority: e.target.value })}
                    className={input}
                    data-testid="detail-priority-select"
                  >
                    {Object.entries(priorityLabels).map(([value, label]) => (
                      <option key={value} value={value}>{label}</option>
                    ))}
                  </select>
                </dd>
              </div>
              <div>
                <dt className="text-xs text-gray-500 dark:text-gray-400 mb-1">故事点</dt>
                <dd>
                  <input
                    type="number"
                    min={0}
                    defaultValue={item.story_points ?? ''}
                    onBlur={(e) => {
                      const value = e.target.value === '' ? null : Number(e.target.value);
                      if (value !== (item.story_points ?? null)) void save({ story_points: value });
                    }}
                    className={input}
                    data-testid="detail-story-points-input"
                  />
                </dd>
              </div>
              <div>
                <dt className="text-xs text-gray-500 dark:text-gray-400 mb-1">标签</dt>
                <dd>
                  <input
                    value={labelsDraft}
                    onChange={(e) => setLabelsDraft(e.target.value)}
                    onBlur={commitLabels}
                    className={input}
                    data-testid="detail-labels-input"
                  />
                </dd>
              </div>
              <div>
                <dt className="text-xs text-gray-500 dark:text-gray-400">迭代</dt>
                <dd className="text-gray-800 dark:text-gray-100" data-testid="detail-sprint">{item.sprint?.name || '—'}</dd>
              </div>
              <div>
                <dt className="text-xs text-gray-500 dark:text-gray-400">开始日期</dt>
                <dd>
                  <input
                    type="date"
                    defaultValue={item.start_date || ''}
                    onBlur={(e) => {
                      const value = e.target.value || null;
                      if (value !== (item.start_date || null)) void save({ start_date: value });
                    }}
                    className={input}
                    data-testid="detail-start-date-input"
                  />
                </dd>
              </div>
              <div>
                <dt className="text-xs text-gray-500 dark:text-gray-400">截止日期</dt>
                <dd>
                  <input
                    type="date"
                    defaultValue={item.due_date || ''}
                    onBlur={(e) => {
                      const value = e.target.value || null;
                      if (value !== (item.due_date || null)) void save({ due_date: value });
                    }}
                    className={input}
                    data-testid="detail-due-date-input"
                  />
                </dd>
              </div>
              <div>
                <dt className="text-xs text-gray-500 dark:text-gray-400 mb-1">解决结果</dt>
                <dd>
                  <select
                    value={item.resolution || ''}
                    onChange={(e) => void save({ resolution: e.target.value || null })}
                    className={input}
                    data-testid="detail-resolution-select"
                  >
                    <option value="">未解决</option>
                    {Object.entries(resolutionLabels).map(([value, label]) => (
                      <option key={value} value={value}>{label}</option>
                    ))}
                  </select>
                </dd>
              </div>
            </dl>
            <PlanningAssociationsPanel item={item} onSave={save} />
          </div>
        </aside>
      </div>
    </div>
  );
}
