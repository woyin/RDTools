package migrate

import (
	"context"

	"github.com/jackc/pgx/v5"
)

// wave7AutomationTrigger0048 widens automation_rules.trigger for the E26
// report automation triggers (pilot_schedule, sprint_closed). The frozen 0047
// step deliberately left the historical CHECK in place, so this incremental
// step is independent and rolls back to the exact 0034 constraint.
func init() { steps["20261224_0048"] = wave7AutomationTrigger0048 }

func wave7AutomationTrigger0048(ctx context.Context, tx pgx.Tx, up bool) error {
	if up {
		return execSQL(ctx, tx, wave7AutomationTrigger0048Up)
	}
	if err := execSQL(ctx, tx, wave7AutomationTrigger0048Lock); err != nil {
		return err
	}
	if err := refuse(ctx, tx, wave7AutomationTrigger0048Guard[0], wave7AutomationTrigger0048Guard[1]); err != nil {
		return err
	}
	return execSQL(ctx, tx, wave7AutomationTrigger0048Down)
}

var wave7AutomationTrigger0048Up = `
ALTER TABLE automation_rules DROP CONSTRAINT IF EXISTS ck_automation_rule_trigger;
ALTER TABLE automation_rules ADD CONSTRAINT ck_automation_rule_trigger CHECK (trigger IN (
  'status_changed', 'test_failed', 'approval_decided', 'release_ready', 'manual',
  'work_item_created', 'work_item_updated', 'weekly_schedule',
  'pilot_schedule', 'sprint_closed'
));
`

// wave7AutomationTrigger0048Lock blocks concurrent writers before the guard so
// no new-trigger rule can appear between the check and the constraint restore.
var wave7AutomationTrigger0048Lock = `
LOCK TABLE automation_rules IN ACCESS EXCLUSIVE MODE
`

var wave7AutomationTrigger0048Guard = [2]string{
	"SELECT EXISTS(SELECT 1 FROM automation_rules WHERE trigger IN ('pilot_schedule','sprint_closed'))",
	"cannot restore the 0034 trigger constraint while pilot_schedule or sprint_closed rules exist",
}

var wave7AutomationTrigger0048Down = `
ALTER TABLE automation_rules DROP CONSTRAINT IF EXISTS ck_automation_rule_trigger;
ALTER TABLE automation_rules ADD CONSTRAINT ck_automation_rule_trigger CHECK (trigger IN (
  'status_changed', 'test_failed', 'approval_decided', 'release_ready', 'manual',
  'work_item_created', 'work_item_updated', 'weekly_schedule'
));
`
