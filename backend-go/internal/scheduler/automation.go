package scheduler

import (
	"context"
	"encoding/json"
	"fmt"
	"github.com/jackc/pgx/v5"
	"time"
)

// weekly enqueues due AI draft intents for active weekly rules within the caller’s transaction.
func weekly(ctx context.Context, tx pgx.Tx, project string, now time.Time) (int, error) {
	rows, e := tx.Query(ctx, `SELECT id::text,version,action_config,created_by_id::text FROM automation_rules WHERE project_id=$1::uuid AND trigger='weekly_schedule' AND action='generate_ai_draft' AND is_active ORDER BY id`, project)
	if e != nil {
		return 0, e
	}
	type rule struct {
		id       string
		version  int
		config   *string
		reviewer *string
	}
	rules := []rule{}
	for rows.Next() {
		var r rule
		if e = rows.Scan(&r.id, &r.version, &r.config, &r.reviewer); e != nil {
			rows.Close()
			return 0, e
		}
		rules = append(rules, r)
	}
	e = rows.Err()
	rows.Close()
	if e != nil {
		return 0, e
	}
	count := 0
	start := Day(now).AddDate(0, 0, -7).Format("2006-01-02")
	end := Day(now).AddDate(0, 0, -1).Format("2006-01-02")
	source := "weekly_report:" + start + ":" + end
	for _, r := range rules {
		var config map[string]any
		if r.config == nil {
			return 0, fmt.Errorf("automation %s missing config", r.id)
		}
		if e = json.Unmarshal([]byte(*r.config), &config); e != nil {
			return 0, e
		}
		if len(config) != 1 || config["kind"] != "weekly_report" {
			return 0, fmt.Errorf("automation %s invalid weekly config", r.id)
		}
		dedupe := fmt.Sprintf("%s:%d:weekly:%s", r.id, r.version, start)
		key := AutomationKey(dedupe)
		payload, e := json.Marshal(map[string]any{"kind": AIAutomation, "project_id": project, "scheduled_for": now, "rule_id": r.id, "rule_version": r.version, "trigger": "weekly_schedule", "draft_kind": "weekly_report", "source_ref": source, "source_revision": nil, "reviewer_id": r.reviewer, "dedupe_key": dedupe, "week_start": start, "week_end": end})
		if e != nil {
			return 0, e
		}
		// Both intent and automation run are atomic within a savepoint. A run key
		// conflict must not leave a dangling intent or abort other project windows.
		nested, e := tx.Begin(ctx)
		if e != nil {
			return 0, e
		}
		var jobID string
		e = nested.QueryRow(ctx, `INSERT INTO execution_jobs(id,project_id,action,idempotency_key,payload,lineage_status,status,cancel_requested,attempt_count,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,'scheduled_task',$2,$3::json,'system','pending',false,0,now(),now()) ON CONFLICT(action,idempotency_key) DO NOTHING RETURNING id::text`, project, key, string(payload)).Scan(&jobID)
		if e == pgx.ErrNoRows {
			if e = nested.Rollback(ctx); e != nil {
				return 0, e
			}
			continue
		}
		if e != nil {
			nested.Rollback(ctx)
			return 0, e
		}
		event, _ := json.Marshal(map[string]string{"trigger": "weekly_schedule", "source_ref": source})
		tag, e := nested.Exec(ctx, `INSERT INTO automation_runs(id,rule_id,status,event_payload,result,idempotency_key,job_id,reviewer_id,source_ref,source_revision,rule_version,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,'pending',$2,'等待后台处理',$3,$4::uuid,$5::uuid,$6,NULL,$7,now(),now()) ON CONFLICT(idempotency_key) DO NOTHING`, r.id, string(event), key, jobID, r.reviewer, source, r.version)
		if e != nil {
			nested.Rollback(ctx)
			return 0, e
		}
		if tag.RowsAffected() == 0 {
			if e = nested.Rollback(ctx); e != nil {
				return 0, e
			}
			continue
		}
		if e = nested.Commit(ctx); e != nil {
			return 0, e
		}
		count++
	}
	return count, nil
}
