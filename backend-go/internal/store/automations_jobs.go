package store

import (
	"context"
	"encoding/json"

	"github.com/jackc/pgx/v5"
)

// AutomationRunProject resolves the owning project of an automation execution.
func (s *Store) AutomationRunProject(ctx context.Context, rule, run string) (string, error) {
	var project string
	err := s.pool.QueryRow(ctx, `SELECT a.project_id::text FROM automation_rules a JOIN automation_runs r ON r.rule_id=a.id WHERE a.id=$1::uuid AND r.id=$2::uuid`, rule, run).Scan(&project)
	if err == pgx.ErrNoRows {
		return "", automationRunMissing()
	}
	return project, err
}

// ManageAutomationRun authorizes and applies the requested management operation to an automation run.
func (s *Store) ManageAutomationRun(ctx context.Context, rule, run, operation string) (json.RawMessage, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	var job *string
	err = tx.QueryRow(ctx, `SELECT job_id::text FROM automation_runs WHERE id=$1::uuid AND rule_id=$2::uuid`, run, rule).Scan(&job)
	if err == pgx.ErrNoRows {
		return nil, automationRunMissing()
	}
	if err != nil {
		return nil, err
	}
	if job == nil {
		detail := "此运行没有可取消的后台任务"
		if operation == "retry" {
			detail = "此运行没有可重试的后台任务"
		}
		return nil, RuleError{Status: 409, Detail: detail}
	}
	var status, code string
	var attempt int
	var cancelling, unbound bool
	err = tx.QueryRow(ctx, `SELECT status,coalesce(error_code,''),attempt_count,cancel_requested,agent_run_id IS NULL AND coding_run_id IS NULL AND action='scheduled_task' AND payload->>'kind'='ai_automation' FROM execution_jobs WHERE id=$1::uuid FOR UPDATE`, *job).Scan(&status, &code, &attempt, &cancelling, &unbound)
	if err == pgx.ErrNoRows {
		return nil, RuleError{Status: 404, Detail: "后台任务不存在"}
	}
	if err != nil {
		return nil, err
	}
	if !unbound {
		return nil, RuleError{Status: 409, Detail: "后台任务与自动化运行不匹配"}
	}
	if operation == "retry" {
		switch {
		case attempt >= 3:
			return nil, RuleError{Status: 409, Detail: "自动化运行已达到最多三次尝试"}
		case status != "failed":
			return nil, RuleError{Status: 409, Detail: "仅失败任务可重试"}
		case cancelling:
			return nil, RuleError{Status: 409, Detail: "已取消的任务不会自动重试"}
		case code == "reconciliation_required":
			return nil, RuleError{Status: 409, Detail: "外部操作结果尚未对账，不能通过重试重新执行。"}
		case code == "retry_exhausted" || code == "input_mismatch":
			return nil, RuleError{Status: 409, Detail: "原任务输入不匹配或执行上限已满，请重新发起任务。"}
		}
		if _, err = tx.Exec(ctx, `UPDATE execution_jobs SET status='pending',error_code=NULL,error_detail=NULL,available_at=clock_timestamp(),updated_at=now() WHERE id=$1::uuid`, *job); err != nil {
			return nil, err
		}
		if _, err = tx.Exec(ctx, `UPDATE automation_runs SET status='pending',result='已排入重试队列',error_code=NULL,executed_at=NULL,updated_at=now() WHERE id=$1::uuid`, run); err != nil {
			return nil, err
		}
	} else {
		switch status {
		case "pending":
			if _, err = tx.Exec(ctx, `UPDATE execution_jobs SET status='cancelled',cancel_requested=true,finished_cancel=clock_timestamp(),updated_at=now() WHERE id=$1::uuid`, *job); err != nil {
				return nil, err
			}
			status = "cancelled"
		case "leased", "running":
			if _, err = tx.Exec(ctx, `UPDATE execution_jobs SET cancel_requested=true,updated_at=now() WHERE id=$1::uuid`, *job); err != nil {
				return nil, err
			}
		}
		if status == "cancelled" {
			if _, err = tx.Exec(ctx, `UPDATE automation_runs SET status='cancelled',result='已取消，未生成草稿',error_code='cancelled',executed_at=now(),updated_at=now() WHERE id=$1::uuid AND status IN ('pending','running')`, run); err != nil {
				return nil, err
			}
		}
	}
	result, err := processRow(tx.QueryRow(ctx, `SELECT `+automationRunJSON+` FROM automation_runs r WHERE id=$1::uuid AND rule_id=$2::uuid`, run, rule), automationRunMissing)
	if err != nil {
		return nil, err
	}
	return result, tx.Commit(ctx)
}
