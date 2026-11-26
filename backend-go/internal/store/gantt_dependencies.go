package store

import (
	"context"
	"encoding/json"
	"errors"
	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

func ganttRule(status int, detail string) error { return RuleError{Status: status, Detail: detail} }
func ganttTaskItem(ctx context.Context, tx pgx.Tx, t WikiObject) (string, error) {
	if t["linked_entity_type"] == "work_item" {
		if id, ok := t["linked_entity_id"].(string); ok {
			return id, nil
		}
	}
	var target *string
	err := tx.QueryRow(ctx, `SELECT target_entity_id::text FROM gantt_task_mappings WHERE legacy_task_id=$1::uuid AND target_entity_type='work_item' AND mapping_status IN('mapped','mapped_with_notes')`, t["id"]).Scan(&target)
	if errors.Is(err, pgx.ErrNoRows) {
		return "", nil
	}
	if err != nil {
		return "", err
	}
	if target == nil {
		return "", nil
	}
	return *target, nil
}

// GanttDependency creates or removes a canonical work item dependency through the compatibility view in one transaction.
func (s *Store) GanttDependency(ctx context.Context, p authz.Principal, op, id string, b WikiObject) (any, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	var link WikiObject
	var pred, succ WikiObject
	if op == "dependency-create" {
		if b["predecessor_id"] == b["successor_id"] {
			return nil, ganttRule(400, "不能创建自依赖")
		}
		pred, err = wikiOne(ctx, tx, `SELECT to_jsonb(t) FROM gantt_tasks t WHERE id=$1::uuid`, b["predecessor_id"])
		if err != nil {
			var rule RuleError
			if errors.As(err, &rule) && rule.Status == 404 {
				return nil, ganttRule(404, "前置任务不存在")
			}
			return nil, err
		}
		succ, err = wikiOne(ctx, tx, `SELECT to_jsonb(t) FROM gantt_tasks t WHERE id=$1::uuid`, b["successor_id"])
		if err != nil {
			var rule RuleError
			if errors.As(err, &rule) && rule.Status == 404 {
				return nil, ganttRule(404, "后置任务不存在")
			}
			return nil, err
		}
		if pred["project_id"] != succ["project_id"] {
			return nil, ganttRule(422, "甘特依赖仅支持同一项目")
		}
		pid := pred["project_id"].(string)
		if err = authz.EnsureProjectPermission(ctx, tx, p, &pid, authz.ResourceProjects, authz.ActionEdit); err != nil {
			return nil, err
		}
		source, e := ganttTaskItem(ctx, tx, pred)
		if e != nil {
			return nil, e
		}
		target, e := ganttTaskItem(ctx, tx, succ)
		if e != nil {
			return nil, e
		}
		if source == "" || target == "" {
			return nil, ganttRule(409, "历史甘特行仅兼容读取；新依赖必须连接已映射的项目事项")
		}
		if b["dep_type"] != "finish_to_start" || b["lag_days"] != float64(0) {
			return nil, ganttRule(422, "事项阻塞投影目前只支持 finish_to_start 且 lag_days 为 0")
		}
		link, _, err = s.CanonicalWorkItemBlockTx(ctx, tx, p, source, target, "blocks", true, "gantt")
		if err != nil {
			return nil, err
		}
	} else {
		link, err = s.ganttDeleteProjectedDependency(ctx, tx, p, id)
		if err != nil {
			return nil, err
		}
	}
	if err = tx.Commit(ctx); err != nil {
		return nil, err
	}
	if op == "dependency-delete" {
		return nil, nil
	}
	return WikiObject{"id": link["id"], "predecessor_id": pred["id"], "successor_id": succ["id"], "dep_type": "finish_to_start", "lag_days": 0, "origin": "work_item_link"}, nil
}

// CanonicalWorkItemBlockTx creates source blocks target in the caller's tx.
// blocked_by reverses storage direction. reuseExisting allows an identical stored
// blocks edge to be reused without another audit. Caller must commit/roll back.
func (s *Store) CanonicalWorkItemBlockTx(ctx context.Context, tx pgx.Tx, p authz.Principal, source, target, requestedType string, reuseExisting bool, entrypoint string) (WikiObject, bool, error) {
	if requestedType != "blocks" && requestedType != "blocked_by" {
		return nil, false, ganttRule(422, "仅支持阻塞关系")
	}
	items := []WorkItem{}
	for _, id := range []string{source, target} {
		item, e := scanWorkItemRow(tx.QueryRow(ctx, workItemSelect+` WHERE w.id=$1::uuid`, id))
		if errors.Is(e, pgx.ErrNoRows) {
			return nil, false, ganttRule(404, "事项不存在")
		}
		if e != nil {
			return nil, false, e
		}
		if e = EnsureWorkItemAccess(ctx, tx, p.UserID, p.IsAdmin, item, authz.ActionEdit); e != nil {
			return nil, false, e
		}
		items = append(items, item)
	}
	if source == target {
		return nil, false, ganttRule(422, "事项不能与自身建立关联")
	}
	if items[0].ProjectID == nil || items[1].ProjectID == nil || *items[0].ProjectID != *items[1].ProjectID {
		return nil, false, ganttRule(422, "事项依赖仅支持同一项目内的事项")
	}
	pid := *items[0].ProjectID
	var locked string
	if e := tx.QueryRow(ctx, `SELECT id::text FROM projects WHERE id=$1::uuid FOR UPDATE`, pid).Scan(&locked); e != nil {
		if errors.Is(e, pgx.ErrNoRows) {
			return nil, false, ganttRule(422, "项目不存在")
		}
		return nil, false, e
	}
	if requestedType == "blocked_by" {
		source, target = target, source
	}
	if reuseExisting {
		existing, e := wikiMany(ctx, tx, `SELECT to_jsonb(l) FROM work_item_links l WHERE link_type='blocks' AND source_id=$1::uuid AND target_id=$2::uuid`, source, target)
		if e != nil {
			return nil, false, e
		}
		if len(existing) > 0 {
			return existing[0], false, nil
		}
	}
	var duplicate, cycle bool
	err := tx.QueryRow(ctx, `WITH RECURSIVE edges AS(SELECT CASE WHEN l.link_type='blocks' THEN l.source_id ELSE l.target_id END a,CASE WHEN l.link_type='blocks' THEN l.target_id ELSE l.source_id END b FROM work_item_links l JOIN work_items x ON x.id=l.source_id JOIN work_items y ON y.id=l.target_id WHERE l.link_type IN('blocks','blocked_by') AND x.project_id=$1::uuid AND y.project_id=$1::uuid), reach(n) AS(SELECT $3::uuid UNION SELECT e.b FROM edges e JOIN reach r ON e.a=r.n) SELECT EXISTS(SELECT 1 FROM edges WHERE a=$2::uuid AND b=$3::uuid),EXISTS(SELECT 1 FROM reach WHERE n=$2::uuid)`, pid, source, target).Scan(&duplicate, &cycle)
	if err != nil {
		return nil, false, err
	}
	if duplicate {
		return nil, false, ganttRule(409, "该阻塞关系已存在")
	}
	if cycle {
		return nil, false, ganttRule(409, "该阻塞关系会形成循环依赖")
	}
	link, err := wikiOne(ctx, tx, `INSERT INTO work_item_links AS t(id,source_id,target_id,link_type,created_at) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'blocks',now()) RETURNING to_jsonb(t)`, source, target)
	if err != nil {
		return nil, false, err
	}
	if err = canonicalBlockAuditTx(ctx, tx, p, link, false, entrypoint); err != nil {
		return nil, false, err
	}
	return link, true, nil
}

// DeleteCanonicalWorkItemBlockTx checks edit access on both endpoints and uses
// the project graph lock. Link deletion, mapping FK changes and audit share tx.
func (s *Store) DeleteCanonicalWorkItemBlockTx(ctx context.Context, tx pgx.Tx, p authz.Principal, id, entrypoint string) (WikiObject, error) {
	load := func(lock bool) (WikiObject, error) {
		sql := `SELECT to_jsonb(t) FROM work_item_links t WHERE id=$1::uuid AND link_type IN('blocks','blocked_by')`
		if lock {
			sql += ` FOR UPDATE`
		}
		link, err := wikiOne(ctx, tx, sql, id)
		var rule RuleError
		if errors.As(err, &rule) && rule.Status == 404 {
			return nil, ganttRule(404, "依赖关系不存在")
		}
		return link, err
	}
	link, err := load(false)
	if err != nil {
		return nil, err
	}
	var pid *string
	for _, key := range []string{"source_id", "target_id"} {
		item, e := scanWorkItemRow(tx.QueryRow(ctx, workItemSelect+` WHERE w.id=$1::uuid`, link[key]))
		if errors.Is(e, pgx.ErrNoRows) {
			return nil, ganttRule(404, "依赖关系不存在")
		}
		if e != nil {
			return nil, e
		}
		if e = EnsureWorkItemAccess(ctx, tx, p.UserID, p.IsAdmin, item, authz.ActionEdit); e != nil {
			return nil, e
		}
		if key == "source_id" {
			pid = item.ProjectID
		}
	}
	if pid != nil {
		var locked string
		if err = tx.QueryRow(ctx, `SELECT id::text FROM projects WHERE id=$1::uuid FOR UPDATE`, *pid).Scan(&locked); err != nil {
			return nil, err
		}
	}
	link, err = load(true)
	if err != nil {
		return nil, err
	}
	if _, err = tx.Exec(ctx, `DELETE FROM work_item_links WHERE id=$1::uuid`, id); err != nil {
		return nil, err
	}
	if err = canonicalBlockAuditTx(ctx, tx, p, link, true, entrypoint); err != nil {
		return nil, err
	}
	return link, nil
}
func canonicalBlockAuditTx(ctx context.Context, tx pgx.Tx, p authz.Principal, link WikiObject, remove bool, entrypoint string) error {
	action := "work_item.link_add"
	changes := WikiObject{"link_type": link["link_type"], "target_id": link["target_id"]}
	if remove {
		action = "work_item.link_remove"
		delete(changes, "target_id")
		changes["other_id"] = link["target_id"]
	}
	if entrypoint != "" {
		changes["entrypoint"] = entrypoint
	}
	raw, err := json.Marshal(changes)
	if err != nil {
		return err
	}
	_, err = tx.Exec(ctx, `INSERT INTO audit_logs(id,user_id,action,entity_type,entity_id,changes,actor_type,created_at) VALUES(gen_random_uuid(),$1::uuid,$2,'work_item',$3,$4,(SELECT CASE WHEN user_kind='agent' THEN 'agent' ELSE 'human' END FROM users WHERE id=$1::uuid),now())`, p.UserID, action, link["source_id"], string(raw))
	return err
}

func (s *Store) ganttDeleteProjectedDependency(ctx context.Context, tx pgx.Tx, p authz.Principal, id string) (WikiObject, error) {
	mappings, e := wikiMany(ctx, tx, `SELECT to_jsonb(t) FROM gantt_dependency_mappings t WHERE legacy_dependency_id=$1::uuid`, id)
	if e != nil {
		return nil, e
	}
	var exists bool
	if err := tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM gantt_dependencies WHERE id=$1::uuid)`, id).Scan(&exists); err != nil {
		return nil, err
	}
	if len(mappings) > 0 {
		m := mappings[0]
		if m["mapping_status"] != "projected" {
			return nil, ganttRule(409, "历史甘特依赖仅兼容读取，不能在旧视图中删除")
		}
		if m["work_item_link_id"] == nil {
			return nil, ganttRule(409, "该历史依赖已解除核心事项关联")
		}
		id = m["work_item_link_id"].(string)
	} else if exists {
		return nil, ganttRule(409, "历史甘特依赖仅兼容读取，不能在旧视图中删除")
	}
	link, err := s.DeleteCanonicalWorkItemBlockTx(ctx, tx, p, id, "gantt")
	if err != nil {
		var rule RuleError
		if exists && errors.As(err, &rule) && rule.Status == 404 {
			return nil, ganttRule(409, "历史甘特依赖仅兼容读取")
		}
		return nil, err
	}
	return link, nil
}
