package store

import (
	"context"
	"errors"
	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// Gantt checks project permission before reading legacy views or creating a compatibility reference to an editable work item.
func (s *Store) Gantt(ctx context.Context, p authz.Principal, op, id string, b WikiObject) (any, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	if op == "reorder" {
		return nil, RuleError{Status: 409, Detail: "事项排序由项目计划维护；旧甘特行只读"}
	}
	pid := id
	var task WikiObject
	if op == "create" {
		pid, _ = b["project_id"].(string)
	} else if op == "get" || op == "update" || op == "delete" {
		task, err = wikiOne(ctx, tx, `SELECT to_jsonb(t) FROM gantt_tasks t WHERE id=$1::uuid`, id)
		var rule RuleError
		if errors.As(err, &rule) && rule.Status == 404 {
			return nil, RuleError{Status: 404, Detail: "任务不存在"}
		}
		if err != nil {
			return nil, err
		}
		pid = task["project_id"].(string)
	}
	action := authz.ActionView
	if op == "create" || op == "update" {
		action = authz.ActionEdit
	}
	if op == "delete" {
		action = authz.ActionDelete
	}
	if err = authz.EnsureProjectPermission(ctx, tx, p, &pid, authz.ResourceProjects, action); err != nil {
		return nil, err
	}
	var out any
	switch op {
	case "get":
		out = task
	case "update":
		return nil, RuleError{Status: 409, Detail: "甘特行是只读兼容引用；请在事项详情或项目时间线编辑事项"}
	case "delete":
		return nil, RuleError{Status: 409, Detail: "甘特行保留为兼容引用；请在事项池管理对应事项"}
	case "create":
		out, err = s.ganttCreateCompatibilityTask(ctx, tx, p, pid, b)
	case "list", "timeline", "dependencies":
		var tasks []WikiObject
		order := `sort_order,created_at`
		if op == "timeline" {
			order = `sort_order,start_date`
		}
		tasks, err = wikiMany(ctx, tx, `SELECT to_jsonb(t) FROM gantt_tasks t WHERE project_id=$1::uuid ORDER BY `+order, pid)
		if err != nil {
			return nil, err
		}
		out = tasks
		if op != "list" {
			var deps []WikiObject
			deps, err = s.ganttDependencies(ctx, tx, p, pid, tasks)
			out = deps
			if op == "timeline" {
				out = WikiObject{"tasks": tasks, "dependencies": deps}
			}
		}
	case "report":
		out, err = ganttMappingReport(ctx, tx, pid)
	}
	if err != nil {
		return nil, err
	}
	return out, tx.Commit(ctx)
}

// ganttDependencies combines legacy dependencies with core links projected through visible work items.
func (s *Store) ganttDependencies(ctx context.Context, tx pgx.Tx, p authz.Principal, pid string, tasks []WikiObject) ([]WikiObject, error) {
	deps, err := wikiMany(ctx, tx, `SELECT jsonb_build_object('id',d.id,'predecessor_id',d.predecessor_id,'successor_id',d.successor_id,'dep_type',d.dep_type,'lag_days',d.lag_days,'origin','gantt') FROM gantt_dependencies d JOIN gantt_tasks a ON a.id=d.predecessor_id JOIN gantt_tasks b ON b.id=d.successor_id WHERE a.project_id=$1::uuid AND b.project_id=$1::uuid AND NOT EXISTS(SELECT 1 FROM gantt_dependency_mappings m WHERE m.project_id=$1::uuid AND m.legacy_dependency_id=d.id AND m.mapping_status='projected')`, pid)
	if err != nil {
		return nil, err
	}
	linked := map[string]string{}
	for _, t := range tasks {
		if t["linked_entity_type"] == "work_item" {
			if item, ok := t["linked_entity_id"].(string); ok {
				linked[item] = t["id"].(string)
			}
		}
	}
	mappings, err := wikiMany(ctx, tx, `SELECT to_jsonb(m) FROM gantt_task_mappings m WHERE project_id=$1::uuid AND target_entity_type='work_item' AND mapping_status IN('mapped','mapped_with_notes')`, pid)
	if err != nil {
		return nil, err
	}
	for _, m := range mappings {
		if target, ok := m["target_entity_id"].(string); ok {
			if _, exists := linked[target]; !exists {
				linked[target] = m["legacy_task_id"].(string)
			}
		}
	}
	if len(linked) < 2 {
		return deps, nil
	}
	if e := authz.EnsureProjectPermission(ctx, tx, p, &pid, authz.ResourceWorkItems, authz.ActionView); e != nil {
		if errors.Is(e, authz.ErrPermissionDenied) || errors.Is(e, authz.ErrNotProjectMember) {
			return deps, nil
		}
		return nil, e
	}
	visible, items, err := s.ganttVisibleLinkedItems(ctx, tx, p, linked)
	if err != nil {
		return nil, err
	}
	links, err := wikiMany(ctx, tx, `SELECT to_jsonb(l) FROM work_item_links l WHERE link_type IN('blocks','blocked_by') AND source_id=ANY($1::uuid[]) AND target_id=ANY($1::uuid[])`, visible)
	if err != nil {
		return nil, err
	}
	if len(links) == 0 {
		return deps, nil
	}
	categories, err := s.ganttStatusCategories(ctx, tx, items)
	if err != nil {
		return nil, err
	}
	for _, l := range links {
		source, target := l["source_id"].(string), l["target_id"].(string)
		if l["link_type"] == "blocked_by" {
			source, target = target, source
		}
		blocker := items[source]
		done := 0
		if categories(blocker.ProjectID, blocker.Status) == "done" {
			done = 1
		}
		deps = append(deps, WikiObject{"id": l["id"], "predecessor_id": linked[source], "successor_id": linked[target], "dep_type": "finish_to_start", "lag_days": 0, "origin": "work_item_link", "blocker_done": done})
	}
	return deps, nil
}

// ganttStatusCategories resolves the category of a status key with one query,
// falling back to the built-in categories like statusCategoryFor.
func (s *Store) ganttStatusCategories(ctx context.Context, tx pgx.Tx, items map[string]WorkItem) (func(*string, string) string, error) {
	projects, seen := []string{}, map[string]bool{}
	for _, item := range items {
		if item.ProjectID != nil && !seen[*item.ProjectID] {
			seen[*item.ProjectID] = true
			projects = append(projects, *item.ProjectID)
		}
	}
	categories := map[string]string{}
	if len(projects) > 0 {
		rows, err := tx.Query(ctx, `SELECT project_id::text, key, category FROM workflow_statuses WHERE project_id = ANY($1::uuid[])`, projects)
		if err != nil {
			return nil, err
		}
		defer rows.Close()
		for rows.Next() {
			var project, key string
			var category *string
			if err := rows.Scan(&project, &key, &category); err != nil {
				return nil, err
			}
			if category != nil {
				categories[project+"\x00"+key] = *category
			}
		}
		if err := rows.Err(); err != nil {
			return nil, err
		}
	}
	return func(projectID *string, key string) string {
		if projectID != nil {
			if category, ok := categories[*projectID+"\x00"+key]; ok {
				return category
			}
		}
		if category, ok := builtInStatusCategories[key]; ok {
			return category
		}
		return "todo"
	}, nil
}

func (s *Store) ganttCreateCompatibilityTask(ctx context.Context, tx pgx.Tx, p authz.Principal, pid string, b WikiObject) (WikiObject, error) {
	linked, ok := b["linked_entity_id"].(string)
	if b["linked_entity_type"] != "work_item" || !ok {
		return nil, RuleError{Status: 409, Detail: "甘特时间线读取事项；请先在事项池创建事项，再关联到兼容甘特视图"}
	}
	item, e := s.WorkItemByID(ctx, linked)
	if e != nil {
		return nil, e
	}
	if e = EnsureWorkItemAccess(ctx, tx, p.UserID, p.IsAdmin, item, authz.ActionEdit); e != nil {
		return nil, e
	}
	if item.ProjectID == nil || *item.ProjectID != pid {
		return nil, RuleError{Status: 422, Detail: "关联事项必须属于同一项目"}
	}
	category, e := s.statusCategoryFor(ctx, tx, item.ProjectID, item.Status)
	if e != nil {
		return nil, e
	}
	status := map[string]string{"todo": "not_started", "in_progress": "in_progress", "done": "completed"}[category]
	if status == "" {
		status = "not_started"
	}
	return wikiOne(ctx, tx, `INSERT INTO gantt_tasks AS t(id,project_id,title,description,task_type,status,assignee_id,start_date,end_date,progress,sort_order,color,linked_entity_type,linked_entity_id,created_at,updated_at) SELECT gen_random_uuid(),project_id,title,description,'task',$2,owner_id,start_date::text,due_date::text,greatest(0,least(1,coalesce(completion_percentage,0)/100.0)),$3,$4,'work_item',id,now(),now() FROM work_items WHERE id=$1::uuid RETURNING to_jsonb(t)`, linked, status, b["sort_order"], b["color"])
}

func ganttMappingReport(ctx context.Context, tx pgx.Tx, pid string) (WikiObject, error) {
	var deps []WikiObject
	tasks, err := wikiMany(ctx, tx, `SELECT jsonb_build_object('legacy_id',m.legacy_task_id,'title',t.title,'task_type',t.task_type,'target_entity_type',m.target_entity_type,'target_entity_id',m.target_entity_id,'mapping_status',m.mapping_status,'notes',m.notes) FROM gantt_task_mappings m JOIN gantt_tasks t ON t.id=m.legacy_task_id WHERE m.project_id=$1::uuid ORDER BY t.created_at,t.id`, pid)
	if err == nil {
		deps, err = wikiMany(ctx, tx, `SELECT jsonb_build_object('legacy_id',m.legacy_dependency_id,'dep_type',d.dep_type,'lag_days',d.lag_days,'work_item_link_id',m.work_item_link_id,'mapping_status',m.mapping_status,'notes',m.notes) FROM gantt_dependency_mappings m JOIN gantt_dependencies d ON d.id=m.legacy_dependency_id WHERE m.project_id=$1::uuid ORDER BY d.created_at,d.id`, pid)
	}
	taskStats := WikiObject{"total": len(tasks), "mapped": 0, "mapped_with_notes": 0, "unmapped": 0, "items": tasks}
	depStats := WikiObject{"total": len(deps), "projected": 0, "compatibility_only": 0, "items": deps}
	for _, t := range tasks {
		status := t["mapping_status"].(string)
		if n, ok := taskStats[status].(int); ok {
			taskStats[status] = n + 1
		}
	}
	for _, d := range deps {
		status := d["mapping_status"].(string)
		if n, ok := depStats[status].(int); ok {
			depStats[status] = n + 1
		}
	}
	return WikiObject{"project_id": pid, "tasks": taskStats, "dependencies": depStats}, err
}

// ganttVisibleLinkedItems loads the linked items with one query and returns the
// ids the principal may view, with every loaded item keyed by id.
func (s *Store) ganttVisibleLinkedItems(ctx context.Context, tx pgx.Tx, p authz.Principal, linked map[string]string) ([]string, map[string]WorkItem, error) {
	items := map[string]WorkItem{}
	visible := []string{}
	if len(linked) == 0 {
		return visible, items, nil
	}
	ids := make([]string, 0, len(linked))
	for id := range linked {
		ids = append(ids, id)
	}
	rows, err := tx.Query(ctx, workItemSelect+` WHERE w.id = ANY($1::uuid[])`, ids)
	if err != nil {
		return nil, nil, err
	}
	defer rows.Close()
	for rows.Next() {
		item, e := scanWorkItemRow(rows)
		if e != nil {
			return nil, nil, e
		}
		items[item.ID] = item
	}
	if err := rows.Err(); err != nil {
		return nil, nil, err
	}
	// Items of one project share the project permission, so it is checked once per project.
	decided := map[string]error{}
	access := func(item WorkItem) error {
		if item.ProjectID == nil {
			return EnsureWorkItemAccess(ctx, tx, p.UserID, p.IsAdmin, item, authz.ActionView)
		}
		e, ok := decided[*item.ProjectID]
		if !ok {
			e = EnsureWorkItemAccess(ctx, tx, p.UserID, p.IsAdmin, item, authz.ActionView)
			decided[*item.ProjectID] = e
		}
		return e
	}
	for id, item := range items {
		if e := access(item); e != nil {
			if errors.Is(e, authz.ErrPermissionDenied) || errors.Is(e, authz.ErrNotProjectMember) {
				continue
			}
			var rule RuleError
			if errors.As(e, &rule) && rule.Status == 403 {
				continue
			}
			return nil, nil, e
		}
		visible = append(visible, id)
	}
	return visible, items, nil
}
