package mcp

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"slices"
	"strings"
	"unicode/utf8"

	"github.com/jackc/pgx/v5"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

var workItems = relation{"work_items", "WorkItem", `(to_jsonb(w) - ARRAY['clarification_questions','target_repository_id']) || jsonb_build_object(
 'clarification_questions',COALESCE(w.clarification_questions::jsonb,'[]'::jsonb),
 'key',(SELECT p.key || '-' || w.number FROM projects p WHERE p.id=w.project_id),
 'canonical_key',(SELECT p.key || '-' || w.number FROM projects p WHERE p.id=w.project_id),
 'labels',COALESCE((SELECT jsonb_agg(l.name ORDER BY l.name) FROM work_item_labels wil JOIN labels l ON l.id=wil.label_id WHERE wil.work_item_id=w.id),'[]'::jsonb),
 'sprint',(SELECT jsonb_build_object('id',s.id,'name',s.name,'status',s.status) FROM sprint_items si JOIN sprints s ON s.id=si.sprint_id WHERE si.work_item_id=w.id AND s.status IN ('active','planning') ORDER BY (s.status='active') DESC,s.created_at DESC LIMIT 1))`}

func (s *Server) registerWorkItems() {
	const resource = "work_items"
	access := func(action string) ToolPolicy { return object(resource, action, "work_items", "item_id") }
	s.register("list_work_items", "列出可见的工作项。", "project_id sprint_id status owner_id item_type "+pagination, collection(ToolPolicy{Resource: resource}), validate(s.listWorkItems, "project_id owner_id", ""))
	s.register("get_work_item", "获取可见工作项的详情。", "!item_id", access("view"), validate(func(ctx context.Context, i Identity, a Arguments) (string, error) {
		if err := requireIdentity(i); err != nil {
			return "", err
		}
		p := predicates{}
		p.add("w.id=$%d", a["item_id"])
		p.scope(i, "w.project_id", true)
		return s.getRow(ctx, workItems, p)
	}, "item_id", ""))
	s.register("create_work_item", "创建工作项。", "!title !project_id item_type:=story priority:=medium description owner_id parent_id sprint_id", argument(resource, "create"), validate(s.createWorkItem, "project_id owner_id parent_id", ""))
	s.register("update_work_item", "更新工作项，支持版本校验。", "!item_id title description status priority owner_id expected_revision:int sprint_id", access("edit"), validate(s.updateWorkItem, "item_id owner_id", ""))
	s.register("delete_work_item", "删除工作项。", "!item_id", access("delete"), validate(func(ctx context.Context, i Identity, a Arguments) (string, error) {
		if err := requireIdentity(i); err != nil {
			return "", err
		}
		return s.deleteWithRelationships(ctx, workItems, argString(a, "item_id"))
	}, "item_id", ""))
	s.register("transition_work_item", "按工作流流转工作项。", "!item_id !new_status", access("edit"), validate(func(ctx context.Context, i Identity, a Arguments) (string, error) {
		if err := requireIdentity(i); err != nil {
			return "", err
		}
		status := argString(a, "new_status")
		if !slices.Contains(strings.Fields("needs_triage needs_review ready_for_planning in_progress needs_validation done closed"), status) {
			return "", errors.New("无效的目标状态")
		}
		id := argString(a, "item_id")
		if err := s.applyWorkItemUpdate(ctx, i, id, Arguments{"status": status}); err != nil {
			return "", workItemError(err)
		}
		return s.workItemResult(ctx, id, "流转")
	}, "item_id", ""))
	s.register("assign_work_item", "指派工作项。", "!item_id !owner_id", access("edit"), validate(func(ctx context.Context, i Identity, a Arguments) (string, error) {
		id := argString(a, "item_id")
		if err := s.applyWorkItemUpdate(ctx, i, id, a); err != nil {
			return "", workItemError(err)
		}
		return s.workItemResult(ctx, id, "指派")
	}, "item_id owner_id", ""))
	s.register("bulk_update_work_items", "批量更新工作项。状态更新是原子的。", "!item_ids:strings status priority owner_id sprint_id", ToolPolicy{Resource: resource, Action: "edit"}, validate(s.bulkUpdateWorkItems, "owner_id", ""))
	s.register("bulk_transition_work_items", "原子地批量流转工作项。", "!item_ids:strings !new_status expected_revisions:object", ToolPolicy{Resource: resource, Action: "edit"}, func(ctx context.Context, i Identity, a Arguments) (string, error) {
		return s.bulkTransitionWorkItems(ctx, i, a, argString(a, "new_status"))
	})
}

func (s *Server) listWorkItems(ctx context.Context, i Identity, a Arguments) (string, error) {
	if argString(a, "sprint_id") != "" {
		return "", errors.New("暂不支持按迭代筛选工作项")
	}
	if err := requireIdentity(i); err != nil {
		return "", err
	}
	p := predicates{}
	p.filters(a, "project_id status owner_id")
	if a["item_type"] != nil {
		p.add("w.type=$%d", a["item_type"])
	}
	projects, err := s.readableProjects(ctx, i, "work_items")
	if err != nil {
		return "", err
	}
	if projects != nil {
		p.values = append(p.values, projects, i.Principal.UserID)
		p.clauses = append(p.clauses, fmt.Sprintf("(w.project_id::text=ANY($%d::text[]) OR (w.project_id IS NULL AND w.reporter_id=$%d::uuid))", len(p.values)-1, len(p.values)))
	}
	return s.listRows(ctx, workItems, p, "w.created_at DESC, w.id", a)
}

func workItemError(err error) error {
	switch {
	case errors.Is(err, store.ErrRevisionConflict):
		return errors.New("事项已被其他人更新，请刷新后重试 (字段: code, 值: revision_conflict)")
	case errors.Is(err, store.ErrNotFound):
		return errors.New("事项不存在")
	default:
		return err
	}
}

func validatePriority(a Arguments) error {
	if a["priority"] != nil && !slices.Contains([]string{"critical", "high", "medium", "low"}, argString(a, "priority")) {
		return errors.New("无效的优先级")
	}
	return nil
}

func validateTitle(a Arguments) error {
	if title := optionalString(a, "title"); title != nil && (utf8.RuneCountInString(*title) > 500 || *title == "") {
		return errors.New("标题必须为 1 到 500 个字符")
	}
	return nil
}

func (s *Server) createWorkItem(ctx context.Context, i Identity, a Arguments) (string, error) {
	if err := requireIdentity(i); err != nil {
		return "", err
	}
	if err := validateTitle(a); err != nil {
		return "", err
	}
	if err := validatePriority(a); err != nil {
		return "", err
	}
	kind := argString(a, "item_type")
	if !slices.Contains(strings.Fields("requirement epic story subtask bug change task idea decision_follow_up technical_debt"), kind) {
		return "", errors.New("无效的事项类型")
	}
	tx, err := s.db.Begin(ctx)
	if err != nil {
		return "", err
	}
	defer tx.Rollback(ctx)
	item, err := s.db.CreateWorkItemTx(ctx, tx, i.Principal.UserID, i.Principal.IsAdmin, store.WorkItemCreate{
		Entrypoint: "mcp", Title: argString(a, "title"), Type: kind, Status: "needs_triage", Priority: argString(a, "priority"), Description: optionalString(a, "description"), ProjectID: optionalString(a, "project_id"), OwnerID: optionalString(a, "owner_id"), ParentID: optionalString(a, "parent_id"),
	})
	if err != nil {
		return "", workItemError(err)
	}
	row, err := s.readWorkItem(ctx, tx, item.ID)
	if err != nil {
		return "", err
	}
	if err := tx.Commit(ctx); err != nil {
		return "", err
	}
	return confirmed("WorkItem", item.ID, "创建", string(row)), nil
}

func (s *Server) workItemResult(ctx context.Context, id, action string) (string, error) {
	text, err := getRelation(s, workItems, "item_id")(ctx, Identity{}, Arguments{"item_id": id})
	if err != nil {
		return "", err
	}
	return confirmed("WorkItem", id, action, text), nil
}

func (s *Server) applyWorkItemUpdate(ctx context.Context, i Identity, id string, a Arguments) error {
	if err := requireIdentity(i); err != nil {
		return err
	}
	if err := validateTitle(a); err != nil {
		return err
	}
	if err := validatePriority(a); err != nil {
		return err
	}
	input := store.WorkItemUpdate{Email: s.options.Email, Entrypoint: "mcp", Fields: pick(a, "title description priority owner_id"), Status: optionalString(a, "status")}
	if raw, ok := a["expected_revision"].(float64); ok {
		revision := int(raw)
		if revision < 1 {
			return errors.New("无效的期望版本号")
		}
		input.ExpectedRevision = &revision
	}
	tx, err := s.db.Begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx)
	before, err := readWorkItemUpdateState(ctx, tx, id)
	if err != nil {
		return err
	}
	if before.ProjectID != nil && len(i.Projects) > 0 && !slices.Contains(i.Projects, *before.ProjectID) {
		return errors.New("凭据 scope 不包含该项目")
	}
	if _, err := s.db.UpdateWorkItemTx(ctx, tx, i.Principal.UserID, i.Principal.IsAdmin, id, input); err != nil {
		return err
	}
	return tx.Commit(ctx)
}

func (s *Server) updateWorkItem(ctx context.Context, i Identity, a Arguments) (string, error) {
	if a["sprint_id"] != nil {
		return "", errors.New("暂不支持按迭代更新工作项")
	}
	id := argString(a, "item_id")
	if err := s.applyWorkItemUpdate(ctx, i, id, a); err != nil {
		return "", workItemError(err)
	}
	return s.workItemResult(ctx, id, "更新")
}

func bulkIDs(a Arguments) ([]string, error) {
	var ids []string
	for _, raw := range a["item_ids"].([]any) {
		id := uuidValue(raw)
		if id == "" {
			return nil, fmt.Errorf("无效的 UUID: %s", raw)
		}
		ids = append(ids, id)
	}
	return ids, nil
}

func (s *Server) bulkUpdateWorkItems(ctx context.Context, i Identity, a Arguments) (string, error) {
	if a["sprint_id"] != nil {
		return "", errors.New("暂不支持按迭代批量更新工作项")
	}
	if err := requireIdentity(i); err != nil {
		return "", err
	}
	if a["status"] != nil {
		if a["priority"] != nil || a["owner_id"] != nil {
			return "", errors.New("不支持将状态与其它字段批量混用；请分开调用")
		}
		return s.bulkTransitionWorkItems(ctx, i, a, argString(a, "status"))
	}
	if a["priority"] == nil && a["owner_id"] == nil {
		return "", errors.New("至少需要提供一个要更新的字段")
	}
	ids, err := bulkIDs(a)
	if err != nil {
		return "", err
	}
	updated := make([]any, 0, len(ids))
	failures := make([]map[string]string, 0)
	for _, id := range ids {
		err = s.authorize(ctx, i, object("work_items", "edit", "work_items", "item_id"), Arguments{"item_id": id})
		if err == nil {
			err = s.applyWorkItemUpdate(ctx, i, id, a)
		}
		if err != nil {
			failures = append(failures, batchFailure(id, err))
			continue
		}
		var row jsonRow
		row, err = s.readWorkItem(ctx, s.db, id)
		if err != nil {
			return "", err
		}
		updated = append(updated, row)
	}
	return jsonText(map[string]any{"updated": updated, "errors": failures})
}

type jsonRow = json.RawMessage

func (s *Server) readWorkItem(ctx context.Context, q store.Querier, id string) (jsonRow, error) {
	var row json.RawMessage
	err := q.QueryRow(ctx, "SELECT "+workItems.projection+" FROM work_items w WHERE w.id=$1", id).Scan(&row)
	return row, err
}

func batchFailure(id string, err error) map[string]string {
	failure := map[string]string{"id": id, "error": workItemError(err).Error()}
	switch {
	case errors.Is(err, store.ErrRevisionConflict):
		failure["code"] = "revision_conflict"
	case errors.Is(err, store.ErrNotFound):
		failure["code"] = "not_found"
	case errors.Is(err, store.ErrStatusUnknown), errors.Is(err, store.ErrInvalidTransition):
		failure["code"] = "invalid_transition"
	}
	return failure
}

// bulkTransitionWorkItems authorizes all targets, validates them under stable row locks, and commits the transitions as one batch.
func (s *Server) bulkTransitionWorkItems(ctx context.Context, i Identity, a Arguments, next string) (string, error) {
	if err := requireIdentity(i); err != nil {
		return "", err
	}
	ids, err := bulkIDs(a)
	if err != nil {
		return "", err
	}
	revisions, err := bulkExpectedRevisions(a)
	if err != nil {
		return "", err
	}
	failures := make([]map[string]string, 0)
	invalid := func(id, reason string) {
		failures = append(failures, map[string]string{"id": id, "code": "invalid_transition", "error": reason})
	}
	unique := make(map[string]bool, len(ids))
	duplicates := make(map[string]bool)
	for _, id := range ids {
		if unique[id] && !duplicates[id] {
			invalid(id, "同一事项不能在批量请求中重复出现")
			duplicates[id] = true
		}
		unique[id] = true
	}
	unexpected := make([]string, 0)
	for id := range revisions {
		if !unique[id] {
			unexpected = append(unexpected, id)
		}
	}
	slices.Sort(unexpected)
	for _, id := range unexpected {
		invalid(id, "版本号不属于本次批量请求")
	}
	// Authorize all existing targets before returning any item-level failures.
	for id := range unique {
		err := s.authorize(ctx, i, object("work_items", "edit", "work_items", "item_id"), Arguments{"item_id": id})
		if errors.Is(err, errObjectNotFound) {
			failures = append(failures, batchFailure(id, store.ErrNotFound))
			continue
		}
		if err != nil {
			return "", err
		}
	}
	if len(ids) == 0 {
		invalid("00000000-0000-0000-0000-000000000000", "批量请求至少需要一个事项")
	}
	updated := make([]jsonRow, 0, len(ids))
	if len(failures) > 0 {
		return jsonText(map[string]any{"updated": updated, "errors": failures})
	}
	tx, err := s.db.Begin(ctx)
	if err != nil {
		return "", err
	}
	defer tx.Rollback(ctx)
	before, failures, err := s.preflightBulkTransition(ctx, tx, i, ids, next, revisions, failures)
	if err != nil {
		return "", err
	}
	if len(failures) > 0 {
		return jsonText(map[string]any{"updated": updated, "errors": failures})
	}
	for _, id := range ids {
		revision := before[id].Revision
		if _, err := s.db.TransitionWorkItemWithoutAuditTx(ctx, tx, i.Principal.UserID, i.Principal.IsAdmin, id, next, &revision, "mcp"); err != nil {
			return "", workItemError(err)
		}
		row, err := s.readWorkItem(ctx, tx, id)
		if err != nil {
			return "", err
		}
		updated = append(updated, row)
	}
	if err := recordBulkWorkItemAudit(ctx, tx, i, ids, next, before); err != nil {
		return "", err
	}
	if err := tx.Commit(ctx); err != nil {
		return "", err
	}
	return jsonText(map[string]any{"updated": updated, "errors": failures})
}

func (s *Server) preflightBulkTransition(ctx context.Context, tx pgx.Tx, i Identity, ids []string, next string, revisions map[string]int, failures []map[string]string) (map[string]store.WorkItem, []map[string]string, error) {
	// Preflight locks targets in a stable order. Check every workflow against
	// the state before the batch and preserve the caller's order in the result.
	ordered := slices.Clone(ids)
	slices.Sort(ordered)
	before := make(map[string]store.WorkItem, len(ids))
	for _, id := range ordered {
		var expected *int
		if revision, ok := revisions[id]; ok {
			expected = &revision
		}
		item, err := s.db.ValidateWorkItemTransitionTx(ctx, tx, i.Principal.UserID, i.Principal.IsAdmin, id, next, expected)
		if errors.Is(err, store.ErrNoItemAccess) || (errors.Is(err, authz.ErrNotProjectMember) || errors.Is(err, authz.ErrPermissionDenied) || errors.Is(err, authz.ErrProjectNotFound)) {
			return nil, nil, err
		}
		if err != nil {
			failure := batchFailure(id, err)
			if failure["code"] == "" {
				return nil, nil, err
			}
			if failure["code"] == "revision_conflict" {
				failure["error"] = "事项已被其他人更新，请刷新后重试"
			}
			failures = append(failures, failure)
			continue
		}
		before[id] = item
	}
	return before, failures, nil
}

func bulkExpectedRevisions(a Arguments) (map[string]int, error) {
	revisions := map[string]int{}
	if raw, ok := a["expected_revisions"].(map[string]any); ok {
		for key, value := range raw {
			id := uuidValue(key)
			n, ok := value.(float64)
			if id == "" || !ok || n < 1 || n != float64(int(n)) {
				return nil, errors.New("无效的期望版本号")
			}
			revisions[id] = int(n)
		}
	}
	return revisions, nil
}
