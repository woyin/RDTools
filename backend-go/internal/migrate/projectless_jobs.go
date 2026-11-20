package migrate

import (
	"context"
	"fmt"

	"github.com/jackc/pgx/v5"
)

func init() { steps["20261120_0041"] = projectlessJobs0041 }

func projectlessJobs0041(ctx context.Context, tx pgx.Tx, up bool) error {
	if up {
		return execSQL(ctx, tx, "ALTER TABLE execution_jobs ALTER COLUMN project_id DROP NOT NULL")
	}
	if err := execSQL(ctx, tx, "LOCK TABLE execution_jobs IN ACCESS EXCLUSIVE MODE"); err != nil {
		return err
	}
	var count int64
	if err := tx.QueryRow(ctx, "SELECT count(*) FROM execution_jobs WHERE project_id IS NULL").Scan(&count); err != nil {
		return err
	}
	if count > 0 {
		return fmt.Errorf("cannot restore execution_jobs.project_id NOT NULL: %d projectless jobs exist", count)
	}
	return execSQL(ctx, tx, "ALTER TABLE execution_jobs ALTER COLUMN project_id SET NOT NULL")
}
