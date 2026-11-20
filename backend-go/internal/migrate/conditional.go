package migrate

import (
	"context"
	"encoding/json"
	"fmt"
	"github.com/jackc/pgx/v5"
	"strings"
)

var reconciledTables = []string{"analysis_participants", "assessment_dimensions", "assessment_records", "assessment_templates", "automation_rules", "automation_runs", "corrective_actions", "development_processes", "dimension_scores", "five_whys_analyses", "gantt_dependencies", "gantt_tasks", "kanban_boards", "kanban_card_moves", "kanban_columns", "kanban_swimlanes", "process_stages", "role_permissions", "why_steps"}

func init() { steps["01a4a4ac7091"] = reconcile; steps["20260811_0021"] = suggestionJSON }
func reconcile(ctx context.Context, tx pgx.Tx, up bool) error {
	if up {
		var n int
		if e := tx.QueryRow(ctx, `SELECT count(*) FROM information_schema.tables WHERE table_schema=current_schema() AND table_type='BASE TABLE' AND table_name=ANY($1)`, reconciledTables).Scan(&n); e != nil {
			return e
		}
		if n == len(reconciledTables) {
			return nil
		}
	}
	dir := "down"
	if up {
		dir = "up"
	}
	b, e := historicalSQL.ReadFile("sql/01a4a4ac7091." + dir + ".sql")
	if e != nil {
		return e
	}
	return execSQL(ctx, tx, string(b))
}
func suggestionJSON(ctx context.Context, tx pgx.Tx, up bool) error {
	var exists bool
	if e := tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM information_schema.tables WHERE table_schema=current_schema() AND table_name='ai_schedule_suggestions' AND table_type='BASE TABLE')`).Scan(&exists); e != nil {
		return e
	}
	if !exists {
		return nil
	}
	if e := execSQL(ctx, tx, "LOCK TABLE ai_schedule_suggestions IN ACCESS EXCLUSIVE MODE"); e != nil {
		return e
	}
	if !up {
		return execSQL(ctx, tx, "ALTER TABLE ai_schedule_suggestions ALTER COLUMN suggestion TYPE TEXT USING suggestion::text")
	}
	rows, e := tx.Query(ctx, "SELECT id::text, suggestion::text FROM ai_schedule_suggestions WHERE suggestion IS NOT NULL ORDER BY id")
	if e != nil {
		return e
	}
	bad := []string{}
	count := 0
	for rows.Next() {
		var id, value string
		if e = rows.Scan(&id, &value); e != nil {
			rows.Close()
			return e
		}
		if !json.Valid([]byte(value)) {
			count++
			if len(bad) < 20 {
				bad = append(bad, id)
			}
		}
	}
	e = rows.Err()
	rows.Close()
	if e != nil {
		return e
	}
	if count > 0 {
		suffix := ""
		if count > 20 {
			suffix = " ..."
		}
		return fmt.Errorf("Cannot migrate ai_schedule_suggestions.suggestion to JSON: invalid JSON payloads for IDs [%s%s]", strings.Join(bad, ", "), suffix)
	}
	return execSQL(ctx, tx, "ALTER TABLE ai_schedule_suggestions ALTER COLUMN suggestion TYPE JSON USING suggestion::json")
}
