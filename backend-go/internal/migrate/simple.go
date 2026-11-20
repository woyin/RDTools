package migrate

import (
	"context"
	"github.com/jackc/pgx/v5"
)

func sqlStep(up, down string) step {
	return func(ctx context.Context, tx pgx.Tx, forward bool) error {
		if forward {
			return execSQL(ctx, tx, up)
		}
		return execSQL(ctx, tx, down)
	}
}
func init() {
	steps["20260728_0018"] = sqlStep(`ALTER TABLE agent_runs ADD COLUMN workspace_path TEXT;ALTER TABLE agent_runs ADD COLUMN error_code VARCHAR(50);`, `ALTER TABLE agent_runs DROP COLUMN error_code;ALTER TABLE agent_runs DROP COLUMN workspace_path;`)
	steps["20260729_0019"] = sqlStep(`ALTER TABLE approval_requests ADD COLUMN payload_json TEXT;`, `ALTER TABLE approval_requests DROP COLUMN payload_json;`)
	steps["20260729_0020"] = sqlStep(`ALTER TABLE work_items ADD COLUMN revision INTEGER DEFAULT '1' NOT NULL;`, `ALTER TABLE work_items DROP COLUMN revision;`)
	steps["20260713_0014"] = sqlStep(`CREATE INDEX ix_activity_logs_project_created ON activity_logs(project_id,created_at);CREATE INDEX ix_coding_agent_runs_project_created ON coding_agent_runs(project_id,created_at);CREATE INDEX ix_coding_agent_runs_user_created ON coding_agent_runs(user_id,created_at);CREATE INDEX ix_integration_events_integration_created ON integration_events(integration_id,created_at);`, `DROP INDEX ix_integration_events_integration_created;DROP INDEX ix_coding_agent_runs_user_created;DROP INDEX ix_coding_agent_runs_project_created;DROP INDEX ix_activity_logs_project_created;`)
	steps["20261001_0024"] = func(ctx context.Context, tx pgx.Tx, up bool) error {
		if up {
			return execSQL(ctx, tx, "ALTER TABLE activity_logs ALTER COLUMN user_id DROP NOT NULL")
		}
		if e := execSQL(ctx, tx, "LOCK TABLE activity_logs IN ACCESS EXCLUSIVE MODE"); e != nil {
			return e
		}
		if e := refuse(ctx, tx, "SELECT EXISTS(SELECT 1 FROM activity_logs WHERE user_id IS NULL)", "Cannot restore activity_logs.user_id NOT NULL while system events without a user exist; reconcile those events before downgrade."); e != nil {
			return e
		}
		return execSQL(ctx, tx, "ALTER TABLE activity_logs ALTER COLUMN user_id SET NOT NULL")
	}
}
