package store

import (
	"context"
	"encoding/json"
	"errors"
	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
	"math"
	"time"
)

// MetricAIEfficiency summarizes project AI usage and outcomes.
func (s *Store) MetricAIEfficiency(ctx context.Context, p authz.Principal, id string, days int) (map[string]any, error) {
	if err := authz.CanViewProject(ctx, s.pool, p, &id); err != nil {
		return nil, err
	}
	since := time.Now().AddDate(0, 0, -days)
	var done, autonomous int
	if err := s.pool.QueryRow(ctx, `SELECT count(*),count(*) FILTER(WHERE EXISTS(SELECT 1 FROM audit_logs a WHERE a.entity_type='work_item' AND a.entity_id=w.id::text AND a.action IN('work_item.status_transition','work_item.update') AND a.created_at >=$2 AND a.actor_type='agent') AND NOT EXISTS(SELECT 1 FROM audit_logs a WHERE a.entity_type='work_item' AND a.entity_id=w.id::text AND a.action IN('work_item.status_transition','work_item.update') AND a.created_at >=$2 AND a.actor_type='human')) FROM work_items w WHERE project_id=$1::uuid AND status='done' AND updated_at >=$2`, id, since).Scan(&done, &autonomous); err != nil {
		return nil, err
	}
	var runs, first int
	if err := s.pool.QueryRow(ctx, `SELECT count(*),count(*) FILTER(WHERE COALESCE(NULLIF(attempt,0),1)=1) FROM agent_runs WHERE project_id=$1::uuid AND status='completed' AND created_at >=$2`, id, since).Scan(&runs, &first); err != nil {
		return nil, err
	}
	var total, waiting float64
	if err := s.pool.QueryRow(ctx, `SELECT COALESCE(sum(extract(epoch FROM(updated_at-created_at))),0) FROM work_items WHERE project_id=$1::uuid AND status='done' AND updated_at >=$2 AND updated_at>created_at`, id, since).Scan(&total); err != nil {
		return nil, err
	}
	if err := s.pool.QueryRow(ctx, `SELECT COALESCE(sum(least(extract(epoch FROM(a.decided_at-a.created_at)),extract(epoch FROM(w.updated_at-w.created_at)))),0) FROM work_items w JOIN approval_requests a ON a.entity_id=w.id WHERE w.project_id=$1::uuid AND w.status='done' AND w.updated_at >=$2 AND w.updated_at>w.created_at AND a.created_at >=$2 AND a.decided_at>a.created_at`, id, since).Scan(&waiting); err != nil {
		return nil, err
	}
	ratio := func(n, d int) float64 {
		if d <= 0 {
			return 0
		}
		return math.Round(float64(n)/float64(d)*10000) / 10000
	}
	rate := func(name string, n, d int) map[string]any {
		return map[string]any{"metric": name, "value": ratio(n, d), "numerator": n, "denominator": d}
	}
	return map[string]any{"project_id": id, "window_days": days, "autonomy_rate": rate("autonomy_rate", autonomous, done), "first_pass_rate": rate("first_pass_rate", first, runs), "human_bottleneck_ratio": map[string]any{"metric": "human_bottleneck_ratio", "value": ratio(int(waiting), int(total)), "waiting_seconds": int(waiting), "total_seconds": int(total), "sample_size": done, "window_days": days}}, nil
}

// MetricFlowStages summarizes time spent in project workflow stages.
func (s *Store) MetricFlowStages(ctx context.Context, id string) (map[string]any, error) {
	var project string
	var created time.Time
	err := s.pool.QueryRow(ctx, `SELECT project_id::text,created_at FROM work_items WHERE id=$1::uuid`, id).Scan(&project, &created)
	if errors.Is(err, pgx.ErrNoRows) {
		return map[string]any{"status": "not_found", "work_item_id": id}, nil
	}
	if err != nil {
		return nil, err
	}
	rows, err := s.pool.Query(ctx, `SELECT changes,created_at FROM audit_logs WHERE entity_id=$1 AND action IN('work_item.create','work_item.status_transition','work_item.update') ORDER BY created_at`, id)
	if err != nil {
		return nil, err
	}
	previous, status := created, "needs_triage"
	coding, verification := 0.0, 0.0
	transitions := 0
	for rows.Next() {
		var raw []byte
		var stamp time.Time
		if err := rows.Scan(&raw, &stamp); err != nil {
			rows.Close()
			return nil, err
		}
		var text string
		if json.Unmarshal(raw, &text) == nil {
			raw = []byte(text)
		}
		var changes map[string]any
		_ = json.Unmarshal(raw, &changes)
		from, to := "", ""
		switch value := changes["status"].(type) {
		case string:
			to = value
		case map[string]any:
			from, _ = value["from"].(string)
			to, _ = value["to"].(string)
		}
		active := status
		if from != "" {
			active = from
		}
		duration := math.Max(0, stamp.Sub(previous).Seconds())
		if active == "in_progress" {
			coding += duration
		} else if active == "needs_validation" {
			verification += duration
		}
		if to != "" {
			status = to
		}
		previous = stamp
		transitions++
	}
	err = rows.Err()
	rows.Close()
	if err != nil {
		return nil, err
	}
	var waiting float64
	var rejections, count int
	if err := s.pool.QueryRow(ctx, `SELECT COALESCE(sum(extract(epoch FROM(decided_at-created_at))) FILTER(WHERE decided_at>created_at),0),count(*) FILTER(WHERE status='rejected' AND decided_at>created_at),count(*) FROM approval_requests WHERE entity_id=$1`, id).Scan(&waiting, &rejections, &count); err != nil {
		return nil, err
	}
	roundHours := func(seconds float64) float64 { return math.Round(seconds/36) / 100 }
	return map[string]any{"work_item_id": id, "project_id": project, "status": "complete", "coding_active_hours": roundHours(coding), "waiting_review_hours": roundHours(waiting), "waiting_verification_hours": roundHours(verification), "rework_hours": rejections, "approval_count": count, "transitions_count": transitions}, nil
}
