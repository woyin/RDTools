package store

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"slices"
	"strings"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgtype"
)

type automationRuleAction struct{ ID, Name, Action, Config string }
type automationTriggerKey struct{ project, trigger string }
type activeAutomationTriggers struct{}

// TriggerAutomationsTx runs synchronous rule actions and persists their results
// in the caller's transaction. Each action uses a savepoint so one failed rule
// does not abort the parent write or leave partial action effects.
func (s *Store) TriggerAutomationsTx(ctx context.Context, tx pgx.Tx, project, trigger, event string, actor *string) ([]json.RawMessage, error) {
	key := automationTriggerKey{project, trigger}
	active, _ := ctx.Value(activeAutomationTriggers{}).([]automationTriggerKey)
	runs := []json.RawMessage{}
	if slices.Contains(active, key) {
		return runs, nil
	}
	ctx = context.WithValue(ctx, activeAutomationTriggers{}, append(slices.Clone(active), key))
	rows, err := tx.Query(ctx, `SELECT id::text,name,action,coalesce(action_config,'') FROM automation_rules WHERE project_id=$1::uuid AND trigger=$2 AND is_active ORDER BY created_at,id`, project, trigger)
	if err != nil {
		return nil, err
	}
	rules, err := pgx.CollectRows(rows, pgx.RowToStructByPos[automationRuleAction])
	if err != nil {
		return nil, err
	}
	for _, rule := range rules {
		nested, err := tx.Begin(ctx)
		if err != nil {
			return nil, err
		}
		result, actionErr := s.runAutomationAction(ctx, nested, rule, project, event, actor)
		status := "success"
		switch {
		case actionErr != nil:
			if err := nested.Rollback(ctx); err != nil {
				return nil, err
			}
			status, result = "failed", "执行失败："+actionErr.Error()
		case strings.HasPrefix(result, "失败："):
			if err := nested.Rollback(ctx); err != nil {
				return nil, err
			}
			status = "failed"
		default:
			if err := nested.Commit(ctx); err != nil {
				return nil, err
			}
			if result == "" {
				status, result = "skipped", "已跳过："+rule.Name
			}
		}
		run, err := insertAutomationRun(ctx, tx, rule.ID, status, &event, result)
		if err != nil {
			return nil, err
		}
		runs = append(runs, run)
	}
	return runs, nil
}

func insertAutomationRun(ctx context.Context, q Querier, rule, status string, event *string, result string) (json.RawMessage, error) {
	var row json.RawMessage
	err := q.QueryRow(ctx, `WITH r AS (INSERT INTO automation_runs(id,rule_id,status,event_payload,result,executed_at) VALUES(gen_random_uuid(),$1::uuid,$2,$3,$4,now()) RETURNING *) SELECT `+automationRunJSON+` FROM r`, rule, status, event, result).Scan(&row)
	return row, err
}

func (s *Store) runAutomationAction(ctx context.Context, tx pgx.Tx, rule automationRuleAction, project, event string, actor *string) (string, error) {
	config := rule.Config
	if config == "" {
		config = "无"
	}
	title := "[自动化] " + rule.Name
	description := fmt.Sprintf("由自动化规则触发。\n事件：%s\n配置：%s", event, config)
	switch rule.Action {
	case "create_issue":
		if actor == nil {
			return "", nil
		}
		return createAutomationBug(ctx, tx, project, *actor, title, description)
	case "create_approval":
		if actor == nil {
			return "", nil
		}
		_, err := tx.Exec(ctx, `INSERT INTO approval_requests (id,project_id,entity_type,title,description,status,requester_id) VALUES(gen_random_uuid(),$1::uuid,'custom',$2,$3,'pending',$4::uuid)`, project, title, description, *actor)
		return "已创建审批请求", err
	case "notify_owner":
		err := insertAutomationNotification(ctx, tx, project, actor, title, fmt.Sprintf("自动化规则触发通知。\n事件：%s\n配置：%s", event, config))
		return "已创建通知记录", err
	case "generate_ai_summary":
		target := automationTarget(rule.Config)
		if target.Entity == "test_run" && target.ID != "" {
			if !automationUUID(target.ID) {
				return "", nil
			}
			tag, err := tx.Exec(ctx, `UPDATE test_runs SET summary=$3,updated_at=now() WHERE id=$1::uuid AND project_id=$2::uuid`, target.ID, project, fmt.Sprintf("自动化摘要：%s\n事件：%s", rule.Name, event))
			if err != nil || tag.RowsAffected() == 0 {
				return "", err
			}
			return "已写入测试运行摘要", nil
		}
		err := insertAutomationNotification(ctx, tx, project, nil, "[自动化摘要] "+rule.Name, fmt.Sprintf("事件摘要：%s\n配置：%s", event, config))
		return "已创建摘要通知", err
	case "update_status":
		return s.updateAutomationTarget(ctx, tx, project, automationTarget(rule.Config))
	default:
		return "", nil
	}
}

func insertAutomationNotification(ctx context.Context, q Querier, project string, recipient *string, title, message string) error {
	_, err := q.Exec(ctx, `INSERT INTO notifications(id,project_id,channel_id,recipient_id,title,message,status,provider_response,sent_at)
 SELECT gen_random_uuid(),$1::uuid,c.id,$2::uuid,$3,$4,'sent',
 CASE WHEN c.id IS NULL THEN 'delivered in-app without explicit channel' ELSE 'delivered via in_app:'||c.name END,now()
 FROM (SELECT 1) seed LEFT JOIN LATERAL (
  SELECT id,name FROM notification_channels WHERE project_id=$1::uuid AND channel_type='in_app' AND is_active ORDER BY created_at,id LIMIT 1
 ) c ON true`, project, recipient, title, message)
	return err
}

func createAutomationBug(ctx context.Context, tx pgx.Tx, project, actor, title, description string) (string, error) {
	var number int
	var projectKey string
	if err := tx.QueryRow(ctx, `UPDATE projects SET next_work_item_number=next_work_item_number+1 WHERE id=$1::uuid RETURNING next_work_item_number-1,key`, project).Scan(&number, &projectKey); err != nil {
		return "", err
	}
	var lastRank string
	if err := tx.QueryRow(ctx, `SELECT coalesce(max(rank),'') FROM work_items WHERE project_id=$1::uuid`, project).Scan(&lastRank); err != nil {
		return "", err
	}
	rank, err := IncrementRank(lastRank)
	if err != nil {
		return "", err
	}
	var itemID string
	err = tx.QueryRow(ctx, `INSERT INTO work_items(id,project_id,number,rank,type,title,description,status,priority,reporter_id,clarification_questions) VALUES(gen_random_uuid(),$1::uuid,$2,$3,'bug',$4,$5,'needs_triage','high',$6::uuid,'[]') RETURNING id::text`, project, number, rank, title, description, actor).Scan(&itemID)
	if err != nil {
		return "", err
	}
	key := fmt.Sprintf("%s-%d", projectKey, number)
	_, err = tx.Exec(ctx, `INSERT INTO work_item_key_aliases(id,key,work_item_id) VALUES(gen_random_uuid(),$1,$2::uuid)`, key, itemID)
	return "已创建缺陷工作事项：" + key, err
}

type automationStatusTarget struct {
	Entity   string `json:"entity_type"`
	ID       string `json:"entity_id"`
	Status   string `json:"status"`
	ToStatus string `json:"to_status"`
}

func automationTarget(raw string) automationStatusTarget {
	var target automationStatusTarget
	if json.Unmarshal([]byte(raw), &target) != nil {
		return automationStatusTarget{}
	}
	if target.Status == "" {
		target.Status = target.ToStatus
	}
	return target
}

func automationUUID(value string) bool { var id pgtype.UUID; return id.Scan(value) == nil && id.Valid }

func (s *Store) updateAutomationTarget(ctx context.Context, tx pgx.Tx, project string, target automationStatusTarget) (string, error) {
	if !automationUUID(target.ID) || target.Status == "" {
		return "", nil
	}
	if target.Entity == "issue" {
		target.Status = map[string]string{"open": "needs_triage", "triaged": "needs_triage", "reopened": "needs_triage", "in_progress": "in_progress", "in_review": "needs_validation", "resolved": "done", "closed": "closed"}[target.Status]
		if target.Status == "" {
			return "", nil
		}
		err := tx.QueryRow(ctx, `SELECT work_item_id::text FROM legacy_id_map WHERE entity_type='issue' AND legacy_id=$1::uuid`, target.ID).Scan(&target.ID)
		if errors.Is(err, pgx.ErrNoRows) {
			return "", nil
		}
		if err != nil {
			return "", err
		}
		target.Entity = "work_item"
	}
	if target.Entity == "work_item" {
		return s.updateAutomationWorkItem(ctx, tx, project, target)
	}
	targets := map[string]struct {
		table    string
		statuses []string
	}{
		"approval": {"approval_requests", []string{"pending", "approved", "rejected", "cancelled"}},
		"release":  {"releases", []string{"planning", "in_progress", "ready", "released", "cancelled"}},
		"test_run": {"test_runs", []string{"planned", "in_progress", "completed", "blocked", "cancelled"}},
	}
	mapping, ok := targets[target.Entity]
	if !ok || !slices.Contains(mapping.statuses, target.Status) {
		return "", nil
	}
	var old string
	err := tx.QueryRow(ctx, `SELECT status FROM `+mapping.table+` WHERE id=$1::uuid AND project_id=$2::uuid FOR UPDATE`, target.ID, project).Scan(&old)
	if errors.Is(err, pgx.ErrNoRows) {
		return "", nil
	}
	if err != nil {
		return "", err
	}
	if old != target.Status {
		if _, err = tx.Exec(ctx, `UPDATE `+mapping.table+` SET status=$2,updated_at=now() WHERE id=$1::uuid`, target.ID, target.Status); err != nil {
			return "", err
		}
	}
	return fmt.Sprintf("已更新 %s 状态：%s->%s", target.Entity, old, target.Status), nil
}

func (s *Store) updateAutomationWorkItem(ctx context.Context, tx pgx.Tx, project string, target automationStatusTarget) (string, error) {
	item, err := scanWorkItemRow(tx.QueryRow(ctx, workItemSelect+` WHERE w.id=$1::uuid AND w.project_id=$2::uuid`, target.ID, project))
	if errors.Is(err, pgx.ErrNoRows) {
		return "", nil
	}
	if err != nil {
		return "", err
	}
	category, err := s.ensureTransitionAllowed(ctx, tx, item, target.Status)
	if err != nil {
		return "失败：" + err.Error(), nil
	}
	resolution := item.Resolution
	if value, set := ResolutionFor(category, resolution); set {
		resolution = nil
		if value != "" {
			resolution = &value
		}
	}
	tag, err := tx.Exec(ctx, `UPDATE work_items SET status=$2,resolution=$3,revision=revision+1,updated_at=now() WHERE id=$1::uuid AND revision=$4`, item.ID, target.Status, resolution, item.Revision)
	if err != nil {
		return "", err
	}
	if tag.RowsAffected() == 0 {
		return "失败：事项已被其他人更新", nil
	}
	rev := item.Revision + 1
	payload := auditPayload{Entrypoint: "automation", FromStatus: &item.Status, ToStatus: &target.Status, BeforeRevision: &item.Revision, AfterRevision: &rev, ChangedFields: []string{}}
	encoded, err := payload.encode()
	if err != nil {
		return "", err
	}
	if _, err = tx.Exec(ctx, auditInsert, nil, "work_item.status_change", item.ID, encoded, "system"); err != nil {
		return "", err
	}
	if item.Status != target.Status {
		event := fmt.Sprintf("work_item:%s:%s->%s", item.ID, item.Status, target.Status)
		if _, err = s.TriggerAutomationsTx(ctx, tx, project, "status_changed", event, nil); err != nil {
			return "", err
		}
	}
	return fmt.Sprintf("已更新 work_item 状态：%s->%s", item.Status, target.Status), nil
}
