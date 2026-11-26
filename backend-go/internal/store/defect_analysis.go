package store

import (
	"context"
	"github.com/woyin/RDTools/backend-go/internal/authz"
	"math"
	"time"
)

// DefectAnalysis summarizes defect information for the requested project.
func (s *Store) DefectAnalysis(ctx context.Context, p authz.Principal, id, kind string, days int) (map[string]any, error) {
	if err := authz.CanViewProject(ctx, s.pool, p, &id); err != nil {
		return nil, err
	}
	out := map[string]any{"project_id": id}
	switch kind {
	case "defect-metrics":
		var total, open, resolved, closed int
		var avg float64
		err := s.pool.QueryRow(ctx, `SELECT count(*),count(*) FILTER(WHERE status IN('needs_triage','ready_for_planning','in_progress','needs_validation')),count(*) FILTER(WHERE status='done'),count(*) FILTER(WHERE status='closed'),COALESCE(avg(extract(epoch FROM(updated_at-created_at))/86400) FILTER(WHERE status IN('done','closed')),0) FROM work_items WHERE project_id=$1::uuid AND type='bug'`, id).Scan(&total, &open, &resolved, &closed, &avg)
		if err != nil {
			return nil, err
		}
		out["total_defects"] = total
		out["open_defects"] = open
		out["resolved_defects"] = resolved
		out["closed_defects"] = closed
		out["avg_resolution_days"] = math.Round(avg*10) / 10
	case "defect-distribution":
		for key, expr := range map[string]string{"by_severity": "COALESCE(NULLIF(severity,''),'unspecified')", "by_status": "COALESCE(NULLIF(status,''),'unknown')", "by_assignee": "COALESCE(owner_id::text,'unassigned')"} {
			rows, err := s.pool.Query(ctx, `SELECT `+expr+`,count(*) FROM work_items WHERE project_id=$1::uuid AND type='bug' GROUP BY `+expr, id)
			if err != nil {
				return nil, err
			}
			groups := map[string]int{}
			for rows.Next() {
				var name string
				var n int
				if err := rows.Scan(&name, &n); err != nil {
					rows.Close()
					return nil, err
				}
				groups[name] = n
			}
			err = rows.Err()
			rows.Close()
			if err != nil {
				return nil, err
			}
			out[key] = groups
		}
	case "defect-trend":
		today := time.Now()
		start := time.Date(today.Year(), today.Month(), today.Day(), 0, 0, 0, 0, today.Location()).AddDate(0, 0, -days)
		rows, err := s.pool.Query(ctx, `SELECT created_at,updated_at,status FROM work_items WHERE project_id=$1::uuid AND type='bug' AND updated_at >= $2`, id, start)
		if err != nil {
			return nil, err
		}
		opened, resolved := map[string]int{}, map[string]int{}
		for rows.Next() {
			var created, updated time.Time
			var status string
			if err := rows.Scan(&created, &updated, &status); err != nil {
				rows.Close()
				return nil, err
			}
			opened[created.Format("2006-01-02")]++
			if status == "done" || status == "closed" {
				resolved[updated.Format("2006-01-02")]++
			}
		}
		err = rows.Err()
		rows.Close()
		if err != nil {
			return nil, err
		}
		trend := []map[string]any{}
		cumulative := 0
		for i := 0; i <= days; i++ {
			date := start.AddDate(0, 0, i).Format("2006-01-02")
			cumulative += opened[date] - resolved[date]
			if cumulative < 0 {
				cumulative = 0
			}
			trend = append(trend, map[string]any{"date": date, "opened": opened[date], "resolved": resolved[date], "cumulative_open": cumulative})
		}
		out["trend"] = trend
	}
	return out, nil
}
