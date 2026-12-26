package store

import (
	"context"
	"encoding/json"
	"fmt"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/scheduler"
)

// EnqueueWorkItemAutomationTx binds AI rule intents to the source revision.
func EnqueueWorkItemAutomationTx(ctx context.Context, tx pgx.Tx, project *string, item string, revision int, trigger, entrypoint string) (int, error) {
	if project == nil || (trigger != "work_item_created" && trigger != "work_item_updated") || strings.HasPrefix(entrypoint, "ai_") || entrypoint == "automation" {
		return 0, nil
	}
	type rule struct {
		ID       string
		Version  int
		Reviewer *string
		Config   string
	}
	rows, err := tx.Query(ctx, `SELECT id::text,version,created_by_id::text,coalesce(action_config,'') FROM automation_rules WHERE project_id=$1::uuid AND trigger=$2 AND action='generate_ai_draft' AND is_active ORDER BY id`, *project, trigger)
	if err != nil {
		return 0, err
	}
	rules, err := pgx.CollectRows(rows, pgx.RowToStructByPos[rule])
	if err != nil {
		return 0, err
	}
	source := "work_item:" + item
	now := time.Now().UTC()
	count := 0
	for _, r := range rules {
		if _, err = validateAutomationConfig(trigger, "generate_ai_draft", r.Config); err != nil {
			return 0, err
		}
		dedupe := fmt.Sprintf("%s:%d:%s:%s:%d", r.ID, r.Version, trigger, item, revision)
		key := scheduler.AutomationKey(dedupe)
		data := map[string]any{"kind": scheduler.AIAutomation, "project_id": *project, "scheduled_for": now, "rule_id": r.ID, "rule_version": r.Version, "trigger": trigger, "draft_kind": "requirement_refinement", "source_ref": source, "source_revision": revision, "reviewer_id": r.Reviewer, "dedupe_key": dedupe}
		event, err := json.Marshal(map[string]string{"trigger": trigger, "source_ref": source})
		if err != nil {
			return 0, err
		}
		tag, err := tx.Exec(ctx, `WITH j AS (
   INSERT INTO execution_jobs(id,project_id,action,idempotency_key,payload,lineage_status,status,cancel_requested,attempt_count) VALUES (gen_random_uuid(),$1::uuid,'scheduled_task',$2,$3::json,'system','pending',false,0) ON CONFLICT(action,idempotency_key) DO NOTHING RETURNING id
  ) INSERT INTO automation_runs(id,rule_id,status,event_payload,result,idempotency_key,job_id,reviewer_id,source_ref,source_revision,rule_version) SELECT gen_random_uuid(),$4::uuid,'pending',$5,'等待后台处理',$2,id,$6::uuid,$7,$8,$9 FROM j`, *project, key, data, r.ID, string(event), r.Reviewer, source, revision, r.Version)
		if err != nil {
			return 0, err
		}
		count += int(tag.RowsAffected())
	}
	return count, nil
}

// EnqueueSprintClosedAutomationTx binds the sprint_closed AI retrospective
// draft intents to the closed sprint. The caller commits the sprint closure
// and this enqueue in one transaction; the dedupe key is derived from the rule
// version and the sprint id so re-running the closure cannot duplicate drafts.
func (s *Store) EnqueueSprintClosedAutomationTx(ctx context.Context, tx pgx.Tx, project, sprintID string, actor *string) (int, error) {
	if !automationUUID(sprintID) {
		return 0, fmt.Errorf("invalid sprint id %q", sprintID)
	}
	type rule struct {
		ID       string
		Version  int
		Reviewer *string
		Config   string
	}
	rows, err := tx.Query(ctx, `SELECT id::text,version,created_by_id::text,coalesce(action_config,'') FROM automation_rules WHERE project_id=$1::uuid AND trigger='sprint_closed' AND action='generate_ai_draft' AND is_active ORDER BY id`, project)
	if err != nil {
		return 0, err
	}
	rules, err := pgx.CollectRows(rows, pgx.RowToStructByPos[rule])
	if err != nil {
		return 0, err
	}
	source := "sprint_closed:" + sprintID
	now := time.Now().UTC()
	count := 0
	for _, r := range rules {
		if _, err = validateAutomationConfig("sprint_closed", "generate_ai_draft", r.Config); err != nil {
			return 0, err
		}
		dedupe := fmt.Sprintf("%s:%d:sprint_closed:%s", r.ID, r.Version, sprintID)
		key := scheduler.AutomationKey(dedupe)
		data := map[string]any{"kind": scheduler.AIAutomation, "project_id": project, "scheduled_for": now, "rule_id": r.ID, "rule_version": r.Version, "trigger": "sprint_closed", "draft_kind": "retrospective_report", "source_ref": source, "source_revision": nil, "reviewer_id": r.Reviewer, "dedupe_key": dedupe, "sprint_id": sprintID}
		event, err := json.Marshal(map[string]string{"trigger": "sprint_closed", "source_ref": source})
		if err != nil {
			return 0, err
		}
		tag, err := tx.Exec(ctx, `WITH j AS (
   INSERT INTO execution_jobs(id,project_id,action,idempotency_key,payload,lineage_status,status,cancel_requested,attempt_count) VALUES (gen_random_uuid(),$1::uuid,'scheduled_task',$2,$3::json,'system','pending',false,0) ON CONFLICT(action,idempotency_key) DO NOTHING RETURNING id
  ) INSERT INTO automation_runs(id,rule_id,status,event_payload,result,idempotency_key,job_id,reviewer_id,source_ref,source_revision,rule_version) SELECT gen_random_uuid(),$4::uuid,'pending',$5,'等待后台处理',$2,id,$6::uuid,$7,NULL,$8 FROM j`, project, key, data, r.ID, string(event), r.Reviewer, source, r.Version)
		if err != nil {
			return 0, err
		}
		count += int(tag.RowsAffected())
	}
	return count, nil
}
