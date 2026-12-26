package scheduler

import (
	"context"
	"encoding/json"
	"fmt"
	"time"

	"github.com/jackc/pgx/v5"
)

// scheduledDraftWindow describes one scheduled AI report draft window.
type scheduledDraftWindow struct {
	trigger string
	kind    string
	start   string
	end     string
	source  string
	dedupe  string
	payload map[string]any
}

// weekly enqueues due AI draft intents for active weekly and pilot rules within
// the caller's transaction. Both schedules share the Monday UTC 09:00 tick:
// weekly reports cover the previous 7 days, AI pilot reports cover the trailing
// 30 days ending yesterday, and both dedupe on rule + version + window start.
func weekly(ctx context.Context, tx pgx.Tx, project string, now time.Time) (int, error) {
	rows, e := tx.Query(ctx, `SELECT id::text,version,action_config,created_by_id::text,trigger FROM automation_rules WHERE project_id=$1::uuid AND trigger IN ('weekly_schedule','pilot_schedule') AND action='generate_ai_draft' AND is_active ORDER BY id`, project)
	if e != nil {
		return 0, e
	}
	type rule struct {
		id       string
		version  int
		config   *string
		reviewer *string
		trigger  string
	}
	rules := []rule{}
	for rows.Next() {
		var r rule
		if e = rows.Scan(&r.id, &r.version, &r.config, &r.reviewer, &r.trigger); e != nil {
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
	weekStart := Day(now).AddDate(0, 0, -7).Format("2006-01-02")
	weekEnd := Day(now).AddDate(0, 0, -1).Format("2006-01-02")
	pilotEnd := Day(now).AddDate(0, 0, -1)
	pilotStart := pilotEnd.AddDate(0, 0, -29).Format("2006-01-02")
	pilotEndText := pilotEnd.Format("2006-01-02")
	for _, r := range rules {
		var config map[string]any
		if r.config == nil {
			return 0, fmt.Errorf("automation %s missing config", r.id)
		}
		if e = json.Unmarshal([]byte(*r.config), &config); e != nil {
			return 0, e
		}
		expectedKind := "weekly_report"
		if r.trigger == "pilot_schedule" {
			expectedKind = "pilot_report"
		}
		if len(config) != 1 || config["kind"] != expectedKind {
			return 0, fmt.Errorf("automation %s invalid %s config", r.id, r.trigger)
		}
		window := scheduledDraftWindow{trigger: r.trigger, kind: expectedKind}
		if r.trigger == "pilot_schedule" {
			window.start, window.end = pilotStart, pilotEndText
			window.source = "pilot_report:" + window.start + ":" + window.end
			window.dedupe = fmt.Sprintf("%s:%d:pilot:%s", r.id, r.version, window.start)
		} else {
			window.start, window.end = weekStart, weekEnd
			window.source = "weekly_report:" + window.start + ":" + window.end
			window.dedupe = fmt.Sprintf("%s:%d:weekly:%s", r.id, r.version, window.start)
		}
		key := AutomationKey(window.dedupe)
		window.payload = map[string]any{"kind": AIAutomation, "project_id": project, "scheduled_for": now, "rule_id": r.id, "rule_version": r.version, "trigger": r.trigger, "draft_kind": window.kind, "source_ref": window.source, "source_revision": nil, "reviewer_id": r.reviewer, "dedupe_key": window.dedupe}
		if r.trigger == "pilot_schedule" {
			window.payload["date_from"] = window.start
			window.payload["date_to"] = window.end
		} else {
			window.payload["week_start"] = window.start
			window.payload["week_end"] = window.end
		}
		payload, e := json.Marshal(window.payload)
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
		event, _ := json.Marshal(map[string]string{"trigger": r.trigger, "source_ref": window.source})
		tag, e := nested.Exec(ctx, `INSERT INTO automation_runs(id,rule_id,status,event_payload,result,idempotency_key,job_id,reviewer_id,source_ref,source_revision,rule_version,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,'pending',$2,'等待后台处理',$3,$4::uuid,$5::uuid,$6,NULL,$7,now(),now()) ON CONFLICT(idempotency_key) DO NOTHING`, r.id, string(event), key, jobID, r.reviewer, window.source, r.version)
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
