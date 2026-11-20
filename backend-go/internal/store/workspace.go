package store

import (
	"context"
	"encoding/json"
	"fmt"
	"github.com/woyin/RDTools/backend-go/internal/authz"
	"time"
)

// WorkspaceSummary queries each queue independently so totals are not truncated by pagination.
func (s *Store) WorkspaceSummary(ctx context.Context, p authz.Principal, limit int) (map[string]any, error) {
	visible := `( $2::boolean OR project_id IN (SELECT id FROM projects WHERE owner_id=$1::uuid) OR project_id IN (SELECT project_id FROM project_members WHERE user_id=$1::uuid))`
	type queue struct{ name, table, condition, fields string }
	queues := []queue{
		{"to_triage", "work_items", `status='needs_triage' AND ` + visible, `'title',title,'status',status,'type',type,'priority',priority`},
		{"to_validate", "work_items", `status='needs_validation' AND owner_id=$1::uuid AND ($2::boolean OR true)`, `'title',title,'status',status,'type',type,'priority',priority`},
		{"owned", "work_items", `owner_id=$1::uuid AND status NOT IN ('done','closed') AND ($2::boolean OR true)`, `'title',title,'status',status,'type',type,'priority',priority`},
		{"to_adopt", "test_case_drafts", `accepted IS NULL AND ` + visible, `'test_type',test_type,'created_at',created_at`},
		{"to_approve", "approval_requests", `status='pending' AND ` + visible, `'title',title,'entity_type',entity_type`},
		{"failed_runs", "agent_runs", `user_id=$1::uuid AND status='failed' AND ($2::boolean OR true)`, `'goal',goal,'error_code',error_code`},
	}
	categories := map[string]any{}
	for _, q := range queues {
		var total int
		if err := s.pool.QueryRow(ctx, `SELECT count(*) FROM `+q.table+` WHERE `+q.condition, p.UserID, p.IsAdmin).Scan(&total); err != nil {
			return nil, err
		}
		rows, err := s.pool.Query(ctx, `SELECT jsonb_build_object('id',id::text,'project_id',project_id::text,`+q.fields+`) FROM `+q.table+` WHERE `+q.condition+` ORDER BY created_at DESC LIMIT $3`, p.UserID, p.IsAdmin, limit)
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
		categories[q.name] = map[string]any{"total": total, "items": items}
	}
	return map[string]any{"as_of": time.Now().Format("2006-01-02T15:04:05.999999"), "categories": categories}, nil
}

// DeliveryInsights matches the delivery counters and the reference's separate release/testing scopes.
func (s *Store) DeliveryInsights(ctx context.Context, p authz.Principal, portfolio, team, project *string) (map[string]int, error) {
	if project != nil {
		if err := authz.CanViewProject(ctx, s.pool, p, project); err != nil {
			return nil, err
		}
	}
	where := ` WHERE ($1::uuid IS NULL OR portfolio_id=$1::uuid) AND ($2::uuid IS NULL OR team_id=$2::uuid) AND ($3::uuid IS NULL OR project_id=$3::uuid)`
	out := map[string]int{}
	conditions := []struct{ key, predicate string }{{"backlog_count", `status IN ('needs_triage','needs_review','ready_for_planning')`}, {"in_progress_count", `status='in_progress'`}, {"done_count", `status IN ('done','closed')`}, {"validation_pending_count", `status='needs_validation'`}}
	for _, c := range conditions {
		var n int
		if err := s.pool.QueryRow(ctx, `SELECT count(*) FROM work_items`+where+` AND `+c.predicate, portfolio, team, project).Scan(&n); err != nil {
			return nil, err
		}
		out[c.key] = n
	}
	for key, sql := range map[string]string{"validation_failure_count": `SELECT count(*) FROM test_run_results t LEFT JOIN work_items w ON w.id=t.work_item_id WHERE t.status='failed' AND ($1::uuid IS NULL OR w.project_id=$1::uuid)`, "release_risk_count": `SELECT count(*) FROM release_items i JOIN releases r ON r.id=i.release_id WHERE i.risk IS NOT NULL AND ($1::uuid IS NULL OR r.project_id=$1::uuid)`} {
		var n int
		if err := s.pool.QueryRow(ctx, sql, project).Scan(&n); err != nil {
			return nil, fmt.Errorf("%s: %w", key, err)
		}
		out[key] = n
	}
	return out, nil
}
