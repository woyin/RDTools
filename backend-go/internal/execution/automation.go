package execution

import (
	"context"
	"github.com/jackc/pgx/v5"
)

// Keep the automation lifecycle in the same fenced transaction as job failure,
// cancellation or recovery. Committed draft outcomes are never reopened.
func syncAIAutomationRun(ctx context.Context, tx pgx.Tx, job, status, code string) error {
	_, err := tx.Exec(ctx, `UPDATE automation_runs r SET status=$2::text,error_code=nullif($3,''),result=CASE WHEN $2::text='pending' THEN '等待后台重试' WHEN $2::text='cancelled' THEN '已取消，未生成草稿' ELSE '执行失败，未生成草稿' END,executed_at=CASE WHEN $2::text='pending' THEN NULL ELSE now() END,updated_at=now() WHERE r.job_id=$1::uuid AND r.status IN('pending','running','failed') AND EXISTS(SELECT 1 FROM execution_jobs j WHERE j.id=r.job_id AND j.action='scheduled_task' AND j.payload->>'kind'='ai_automation')`, job, status, code)
	return err
}
