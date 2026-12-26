package store

import (
	"context"
	"encoding/json"
	"github.com/woyin/RDTools/backend-go/internal/authz"
	"time"

	"github.com/jackc/pgx/v5"
)

// WorkspaceSummary queries each queue independently so totals are not truncated by pagination.
// The queue statements travel in one batch, so the page costs a single round trip.
func (s *Store) WorkspaceSummary(ctx context.Context, p authz.Principal, limit int) (map[string]any, error) {
	visible := `( $2::boolean OR project_id IN (SELECT id FROM projects WHERE owner_id=$1::uuid) OR project_id IN (SELECT project_id FROM project_members WHERE user_id=$1::uuid))`
	type queue struct{ name, table, condition, fields string }
	queues := []queue{
		{"to_triage", "work_items", `status='needs_triage' AND ` + visible, `'title',title,'status',status,'type',type,'priority',priority`},
		{"to_validate", "work_items", `status='needs_validation' AND owner_id=$1::uuid AND (project_id IS NULL OR ` + visible + `)`, `'title',title,'status',status,'type',type,'priority',priority`},
		{"owned", "work_items", `owner_id=$1::uuid AND status NOT IN ('done','closed') AND (project_id IS NULL OR ` + visible + `)`, `'title',title,'status',status,'type',type,'priority',priority`},
		{"to_adopt", "test_case_drafts", `accepted IS NULL AND ` + visible, `'test_type',test_type,'created_at',created_at`},
		{"to_approve", "approval_requests", `status='pending' AND ` + visible, `'title',title,'entity_type',entity_type`},
		{"failed_runs", "agent_runs", `user_id=$1::uuid AND status='failed' AND (project_id IS NULL OR ` + visible + `)`, `'goal',goal,'error_code',error_code`},
	}
	// Use the same scoped relation for each count and page. A moved item must
	// not expose its new title or key through a historical coding run.
	projectVisible := `($2::boolean OR p.owner_id=$1::uuid OR EXISTS (SELECT 1 FROM project_members pm WHERE pm.project_id=p.id AND pm.user_id=$1::uuid))`
	deliveryQueues := []struct{ name, relation, fields, order string }{
		{"risks", ` FROM risk_alerts WHERE status NOT IN ('resolved','dismissed','closed') AND (risk_type='flow_intervention' OR starts_with(risk_type,'flow_intervention_')) AND ` + visible,
			`'id',id::text,'project_id',project_id::text,'title',title,'status',status,'severity',severity,'risk_type',risk_type`, `created_at DESC,id DESC`},
		{"runs", ` FROM coding_agent_runs c JOIN projects p ON p.id=c.project_id
		LEFT JOIN work_items w ON w.id=c.work_item_id AND w.project_id=c.project_id
		WHERE c.user_id=$1::uuid AND (c.work_item_id IS NULL OR w.id IS NOT NULL)
		AND c.status IN ('pending','queued','running','in_progress','failed') AND ` + projectVisible,
			`'id',c.id::text,'project_id',c.project_id::text,'title',COALESCE(NULLIF(w.title,''),c.agent_name),'status',c.status,'work_item_id',w.id::text,'work_item_key',p.key||'-'||w.number::text`, `c.created_at DESC,c.id DESC`},
		{"evidence", ` FROM work_items w JOIN projects p ON p.id=w.project_id WHERE w.owner_id=$1::uuid AND w.status='needs_validation' AND ` + projectVisible,
			`'id',w.id::text,'project_id',w.project_id::text,'title',w.title,'status',w.status,'work_item_id',w.id::text,'work_item_key',p.key||'-'||w.number::text,'evidence_count',(SELECT count(*) FROM work_item_acceptance_evidence e WHERE e.work_item_id=w.id AND e.project_id=w.project_id)`, `w.created_at DESC,w.id DESC`},
	}
	batch := &pgx.Batch{}
	for _, q := range queues {
		batch.Queue(`SELECT count(*) FROM `+q.table+` WHERE `+q.condition, p.UserID, p.IsAdmin)
		batch.Queue(`SELECT jsonb_build_object('id',id::text,'project_id',project_id::text,`+q.fields+`) FROM `+q.table+` WHERE `+q.condition+` ORDER BY created_at DESC LIMIT $3`, p.UserID, p.IsAdmin, limit)
	}
	for _, q := range deliveryQueues {
		batch.Queue(`SELECT count(*)`+q.relation, p.UserID, p.IsAdmin)
		batch.Queue(`SELECT jsonb_build_object(`+q.fields+`)`+q.relation+` ORDER BY `+q.order+` LIMIT $3`, p.UserID, p.IsAdmin, limit)
	}
	results := s.pool.SendBatch(ctx, batch)
	defer results.Close()
	readQueue := func() (map[string]any, error) {
		var total int
		if err := results.QueryRow().Scan(&total); err != nil {
			return nil, err
		}
		rows, err := results.Query()
		if err != nil {
			return nil, err
		}
		items := make([]map[string]any, 0)
		for rows.Next() {
			var raw []byte
			if err = rows.Scan(&raw); err != nil {
				rows.Close()
				return nil, err
			}
			var item map[string]any
			if err = json.Unmarshal(raw, &item); err != nil {
				rows.Close()
				return nil, err
			}
			for _, key := range []string{"title", "status", "type", "priority", "project_id", "test_type", "entity_type", "goal", "error_code", "created_at"} {
				if _, ok := item[key]; !ok {
					item[key] = nil
				}
			}
			items = append(items, item)
		}
		err = rows.Err()
		rows.Close()
		if err != nil {
			return nil, err
		}
		return map[string]any{"total": total, "items": items}, nil
	}
	categories := map[string]any{}
	for _, q := range queues {
		category, err := readQueue()
		if err != nil {
			return nil, err
		}
		categories[q.name] = category
	}
	delivery := map[string]any{}
	for _, q := range deliveryQueues {
		category, err := readQueue()
		if err != nil {
			return nil, err
		}
		delivery[q.name] = category
	}
	return map[string]any{"as_of": time.Now().Format("2006-01-02T15:04:05.999999"), "categories": categories, "delivery": delivery}, nil
}

// DeliveryInsights matches the delivery counters and the reference's separate release/testing scopes.
func (s *Store) DeliveryInsights(ctx context.Context, p authz.Principal, portfolio, team, project *string) (map[string]int, error) {
	if project != nil {
		if err := authz.CanViewProject(ctx, s.pool, p, project); err != nil {
			return nil, err
		}
	}
	where := ` WHERE ($1::uuid IS NULL OR portfolio_id=$1::uuid) AND ($2::uuid IS NULL OR team_id=$2::uuid) AND ($3::uuid IS NULL OR project_id=$3::uuid)`
	// The four work item counters share one scan of the same filter.
	var backlog, inProgress, done, validationPending, validationFailures, releaseRisks int
	if err := s.pool.QueryRow(ctx, `SELECT
		count(*) FILTER (WHERE status IN ('needs_triage','needs_review','ready_for_planning')),
		count(*) FILTER (WHERE status='in_progress'),
		count(*) FILTER (WHERE status IN ('done','closed')),
		count(*) FILTER (WHERE status='needs_validation'),
		(SELECT count(*) FROM test_run_results t LEFT JOIN work_items w ON w.id=t.work_item_id WHERE t.status='failed' AND ($3::uuid IS NULL OR w.project_id=$3::uuid)),
		(SELECT count(*) FROM release_items i JOIN releases r ON r.id=i.release_id WHERE i.risk IS NOT NULL AND ($3::uuid IS NULL OR r.project_id=$3::uuid))
		FROM work_items`+where, portfolio, team, project).Scan(&backlog, &inProgress, &done, &validationPending, &validationFailures, &releaseRisks); err != nil {
		return nil, err
	}
	return map[string]int{
		"backlog_count": backlog, "in_progress_count": inProgress, "done_count": done,
		"validation_pending_count": validationPending, "validation_failure_count": validationFailures, "release_risk_count": releaseRisks,
	}, nil
}
