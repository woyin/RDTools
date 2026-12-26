package store

import (
	"context"
	"errors"
	"fmt"
	"strings"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/rql"
)

type runtimeRule struct {
	ID, Name, Event, Condition string
	Actions                    []GenericAutomationAction
	Creator                    *string
	Admin, Active              bool
}

// runGenericRules binds each run to the source transaction and current item.
// Only in-app actions run here. No external I/O or recursive item updates.
func runGenericRules(ctx context.Context, tx pgx.Tx, item WorkItem, events ...string) error {
	rows, err := tx.Query(ctx, `SELECT r.id::text,r.name,r.trigger_event,r.rql_condition,r.actions,r.created_by::text,coalesce(u.role='admin',false),coalesce(u.is_active,false)
 FROM generic_automation_rules r LEFT JOIN users u ON u.id=r.created_by
 WHERE r.project_id=$1 AND r.is_active AND r.trigger_event=ANY($2::text[]) ORDER BY r.id FOR KEY SHARE OF r`, *item.ProjectID, events)
	if err != nil {
		return err
	}
	rules, err := pgx.CollectRows(rows, pgx.RowToStructByPos[runtimeRule])
	if err != nil {
		return err
	}
	for _, rule := range rules {
		run := executeGenericRule(ctx, tx, item, rule)
		_, err = tx.Exec(ctx, `INSERT INTO generic_automation_executions (id,rule_id,project_id,trigger_event,matched_items,actions_executed,dry_run,status,summary) VALUES(gen_random_uuid(),$1,$2,$3,$4,$5,false,$6,$7)`, rule.ID, *item.ProjectID, rule.Event, run.MatchedItems, run.ActionsExecuted, run.Status, fmt.Sprintf("事项 %s · 版本 %d · %s", item.ID, item.Revision, run.Summary))
		if err != nil {
			return err
		}
	}
	return nil
}

// A savepoint isolates action failures. Retry only transient lock conflicts.
func executeGenericRule(ctx context.Context, tx pgx.Tx, item WorkItem, rule runtimeRule) GenericAutomationExecution {
	var run GenericAutomationExecution
	for attempt := 1; attempt <= 3; attempt++ {
		run = GenericAutomationExecution{Status: "skipped", Summary: "条件未匹配"}
		err := pgx.BeginFunc(ctx, tx, func(sp pgx.Tx) error {
			ok, err := rule.matches(ctx, sp, item)
			if err != nil || !ok {
				return err
			}
			run.MatchedItems = 1
			run.Summary = "无可投递的站内通知"
			for _, action := range rule.Actions {
				sent, err := rule.notify(ctx, sp, item, action)
				if err != nil {
					return err
				}
				if sent {
					run.ActionsExecuted++
				}
			}
			if run.ActionsExecuted > 0 {
				run.Status = "succeeded"
				run.Summary = "已发送站内通知"
			}
			return nil
		})
		if err == nil {
			return run
		}
		run.Status = "failed"
		run.ActionsExecuted = 0
		run.Summary = "规则执行失败，已回滚"
		var reason ruleFailure
		if errors.As(err, &reason) {
			run.Summary = string(reason)
		}
		var dbErr *pgconn.PgError
		if !errors.As(err, &dbErr) || (dbErr.Code != "40P01" && dbErr.Code != "55P03") {
			break
		}
		run.Summary = fmt.Sprintf("数据库锁冲突，已尝试 %d 次", attempt)
	}
	return run
}

type ruleFailure string

// Error returns a sanitized failure suitable for the project log.
func (e ruleFailure) Error() string { return string(e) }

func (rule runtimeRule) matches(ctx context.Context, tx pgx.Tx, item WorkItem) (bool, error) {
	if rule.Creator == nil || !rule.Active {
		return false, ruleFailure("规则创建人不可用")
	}
	p := Principal(*rule.Creator, rule.Admin)
	if err := authz.EnsureProjectPermission(ctx, tx, p, item.ProjectID, authz.ResourceProjects, authz.ActionEdit); err != nil {
		return false, ruleFailure("规则创建人无项目编辑权限")
	}
	parsed := &rql.Query{}
	var err error
	if strings.TrimSpace(rule.Condition) != "" {
		parsed, err = rql.Parse(rule.Condition)
		if err != nil {
			return false, ruleFailure("RQL 语法无效")
		}
	}
	c, err := rql.Compile(parsed, rql.Scope{UserID: *rule.Creator, IsAdmin: rule.Admin})
	if err != nil {
		return false, ruleFailure("RQL 条件不可用")
	}
	where := fmt.Sprintf(`(%s) AND w.project_id=$%d AND w.id=$%d`, c.Where, len(c.Args)+1, len(c.Args)+2)
	var match bool
	err = tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM work_items w LEFT JOIN projects p ON p.id=w.project_id WHERE `+where+`)`, append(c.Args, *item.ProjectID, item.ID)...).Scan(&match)
	return match, err
}

func (rule runtimeRule) notify(ctx context.Context, tx pgx.Tx, item WorkItem, action GenericAutomationAction) (bool, error) {
	var user *string
	switch action.Type {
	case "notify_owner":
		user = item.OwnerID
	case "notify_reporter":
		user = item.ReporterID
	default:
		return false, ruleFailure("不支持该动作，请使用 notify_owner 或 notify_reporter")
	}
	if user == nil {
		return false, nil
	}
	var admin bool
	err := tx.QueryRow(ctx, `SELECT role='admin' FROM users WHERE id=$1 AND is_active`, *user).Scan(&admin)
	if errors.Is(err, pgx.ErrNoRows) {
		return false, nil
	}
	if err != nil {
		return false, err
	}
	if err := EnsureWorkItemAccess(ctx, tx, *user, admin, item, "view"); err != nil {
		return false, ruleFailure("接收人无事项查看权限")
	}
	const event = "automation.rule"
	enabled, err := NotificationChannelEnabledTx(ctx, tx, *user, event, *item.ProjectID, "in_app")
	if !enabled || err != nil {
		return false, err
	}
	msg, _ := action.Params["message"].(string)
	if strings.TrimSpace(msg) == "" {
		msg = rule.Name
	}
	err = InsertWorkItemNotificationTx(ctx, tx, *item.ProjectID, *user, event, "自动化提醒", msg+" · "+workItemDisplayLabel(item), "自动化", item.ID, CommentEmailConfig{})
	return err == nil, err
}
