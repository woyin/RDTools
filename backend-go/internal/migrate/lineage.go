package migrate

import (
	"bytes"
	"context"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"github.com/jackc/pgx/v5"
	"strings"
)

type downgradeGuard struct{ tables, query, message string }

func historicalStep(id string, guard downgradeGuard) step {
	return func(ctx context.Context, tx pgx.Tx, up bool) error {
		if !up {
			if e := execSQL(ctx, tx, "LOCK TABLE "+guard.tables+" IN ACCESS EXCLUSIVE MODE"); e != nil {
				return e
			}
			if e := refuse(ctx, tx, guard.query, guard.message); e != nil {
				return e
			}
		}
		dir := "down"
		if up {
			dir = "up"
		}
		sql, e := historicalSQL.ReadFile("sql/" + id + "." + dir + ".sql")
		if e != nil {
			return e
		}
		if e = execSQL(ctx, tx, string(sql)); e != nil {
			return e
		}
		if up && id == "f21b84de906c" {
			return backfillLineage(ctx, tx)
		}
		return nil
	}
}
func init() {
	guards := map[string]downgradeGuard{
		"20260928_0002": {"execution_jobs", "SELECT EXISTS(SELECT 1 FROM execution_jobs WHERE lineage_status='system')", "cannot remove system job lineage while scheduled jobs exist"},
		"20260928_0008": {"ai_usage_records", "SELECT EXISTS(SELECT 1 FROM ai_usage_records WHERE project_id IS NULL OR prompt_tokens IS NULL OR completion_tokens IS NULL OR cached_tokens IS NULL OR total_tokens IS NULL OR outcome_status != 'success' OR provider_request_id IS NOT NULL OR provider_details IS NOT NULL OR allocation_status != 'allocated')", "cannot downgrade while usage records contain data unsupported by the previous schema"},
		"f21b84de906c":  {"execution_jobs, ai_usage_records", "SELECT EXISTS(SELECT 1 FROM execution_jobs WHERE lineage_status='bound') OR EXISTS(SELECT 1 FROM ai_usage_records WHERE job_id IS NOT NULL OR attempt_id IS NOT NULL OR work_item_id IS NOT NULL)", "cannot discard persisted execution lineage; use a forward migration"},
		"c3187ad460e2":  {"agent_runs", "SELECT EXISTS(SELECT 1 FROM agent_runs WHERE execution_mode='durable')", "cannot discard persisted execution lineage; use a forward migration"},
		"d47a61be209f":  {"agent_run_steps", "SELECT EXISTS(SELECT 1 FROM agent_run_steps WHERE operation_id IS NOT NULL)", "cannot discard durable operation receipts; use a forward migration"},
		"e8d6179f2a43":  {"agent_run_steps", "SELECT EXISTS(SELECT 1 FROM agent_run_steps WHERE effect_attempt_id IS NOT NULL)", "cannot discard completed tool attempt lineage; use a forward migration"},
		"f2a3b4c5d6e7":  {"execution_attempts", "SELECT EXISTS(SELECT 1 FROM execution_attempts WHERE workspace_path IS NOT NULL)", "cannot discard coding attempt workspace lineage; use a forward migration"},
		"82912096c108":  {"work_item_spec_operations", "SELECT EXISTS(SELECT 1 FROM work_item_spec_operations)", "cannot discard executable spec operation receipts; use a forward migration"},
		"ad6d0209c56b":  {"ai_draft_adoptions", "SELECT EXISTS(SELECT 1 FROM ai_draft_adoptions)", "cannot discard AI draft decision receipts; use a forward migration"},
	}
	for id, g := range guards {
		steps[id] = historicalStep(id, g)
	}
	up, e := historicalSQL.ReadFile("sql/fa17b30182ce.up.sql")
	if e != nil {
		panic(e)
	}
	down, e := historicalSQL.ReadFile("sql/fa17b30182ce.down.sql")
	if e != nil {
		panic(e)
	}
	steps["fa17b30182ce"] = sqlStep(string(up), string(down))
}

// Match UUID(str(value)) accepted forms used by the historical Python migration.
func normalizedUUID(value any) (string, bool) {
	s, ok := value.(string)
	if !ok {
		return "", false
	}
	s = strings.ReplaceAll(strings.ReplaceAll(s, "urn:", ""), "uuid:", "")
	s = strings.Trim(s, "{}")
	s = strings.ReplaceAll(s, "-", "")
	if len(s) != 32 {
		return "", false
	}
	b, e := hex.DecodeString(s)
	if e != nil {
		return "", false
	}
	return fmt.Sprintf("%x-%x-%x-%x-%x", b[:4], b[4:6], b[6:8], b[8:10], b[10:]), true
}
func verifiedReference(action, project string, payload map[string]any) (string, string, bool) {
	column, opposite := "agent_run_id", "coding_run_id"
	if action == "coding_run" {
		column, opposite = opposite, column
	} else if action != "agent_run" {
		return "", "", false
	}
	if payload[opposite] != nil {
		return "", "", false
	}
	id := ""
	for _, key := range []string{"run_id", column} {
		if payload[key] == nil {
			continue
		}
		v, ok := normalizedUUID(payload[key])
		if !ok || (id != "" && id != v) {
			return "", "", false
		}
		id = v
	}
	if id == "" {
		return "", "", false
	}
	if payload["project_id"] != nil {
		v, ok := normalizedUUID(payload["project_id"])
		if !ok || v != project {
			return "", "", false
		}
	}
	return column, id, true
}
func backfillLineage(ctx context.Context, tx pgx.Tx) error {
	rows, e := tx.Query(ctx, "SELECT id::text,project_id::text,action,payload FROM execution_jobs")
	if e != nil {
		return e
	}
	type update struct{ id, project, column, run string }
	updates := []update{}
	for rows.Next() {
		var id, project, action string
		var raw []byte
		if e = rows.Scan(&id, &project, &action, &raw); e != nil {
			rows.Close()
			return e
		}
		var p map[string]any
		decoder := json.NewDecoder(bytes.NewReader(raw))
		decoder.UseNumber()
		if e = decoder.Decode(&p); e != nil {
			continue
		}
		column, run, ok := verifiedReference(action, project, p)
		if ok {
			updates = append(updates, update{id, project, column, run})
		}
	}
	e = rows.Err()
	rows.Close()
	if e != nil {
		return e
	}
	for _, u := range updates {
		table := "agent_runs"
		if u.column == "coding_run_id" {
			table = "coding_agent_runs"
		}
		if _, e = tx.Exec(ctx, "UPDATE execution_jobs SET "+u.column+"=$1, lineage_status='bound' WHERE id=$2 AND EXISTS(SELECT 1 FROM "+table+" WHERE id=$1 AND project_id=$3)", u.run, u.id, u.project); e != nil {
			return e
		}
	}
	return nil
}
