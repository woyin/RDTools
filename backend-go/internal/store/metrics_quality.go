package store

import (
	"context"
	"github.com/woyin/RDTools/backend-go/internal/authz"
	"math"
	"time"
)

// MetricQuality summarizes project defect and quality measures.
func (s *Store) MetricQuality(ctx context.Context, p authz.Principal, id string, days int) (map[string]any, error) {
	if err := authz.CanViewProject(ctx, s.pool, p, &id); err != nil {
		return nil, err
	}
	cutoff := time.Now().AddDate(0, 0, -days)
	var current, previous, escaped int
	if err := s.pool.QueryRow(ctx, `SELECT count(*) FILTER(WHERE created_at >=$2),count(*) FILTER(WHERE created_at<$2),count(*) FILTER(WHERE created_at >=$2 AND severity IN('critical','high')) FROM work_items WHERE project_id=$1::uuid AND type='bug' AND created_at >=$3`, id, cutoff, cutoff.AddDate(0, 0, -days)).Scan(&current, &previous, &escaped); err != nil {
		return nil, err
	}
	weekly := func(table, extra string) ([]map[string]any, error) {
		rows, err := s.pool.Query(ctx, `SELECT date_trunc('week',created_at)::date::text,count(*) FROM `+table+` WHERE project_id=$1::uuid AND created_at >=$2 `+extra+` GROUP BY 1 ORDER BY 1`, id, cutoff)
		if err != nil {
			return nil, err
		}
		defer rows.Close()
		out := []map[string]any{}
		for rows.Next() {
			var week string
			var count int
			if err := rows.Scan(&week, &count); err != nil {
				return nil, err
			}
			out = append(out, map[string]any{"week": week, "count": count})
		}
		return out, rows.Err()
	}
	defects, err := weekly("work_items", `AND type='bug'`)
	if err != nil {
		return nil, err
	}
	tests, err := weekly("test_cases", "")
	if err != nil {
		return nil, err
	}
	var totalTests, runs int
	if err := s.pool.QueryRow(ctx, `SELECT count(*) FROM test_cases WHERE project_id=$1::uuid AND created_at >=$2`, id, cutoff).Scan(&totalTests); err != nil {
		return nil, err
	}
	if err := s.pool.QueryRow(ctx, `SELECT count(*) FROM test_runs WHERE project_id=$1::uuid AND created_at >=$2 AND status='completed'`, id, cutoff).Scan(&runs); err != nil {
		return nil, err
	}
	trend, rate := 0.0, 0.0
	if previous > 0 {
		trend = math.Round(float64(current-previous)/float64(previous)*1000) / 10
	} else if current > 0 {
		trend = 100
	}
	if current > 0 {
		rate = math.Round(float64(escaped)/float64(current)*1000) / 10
	}
	return map[string]any{"project_id": id, "period_days": days, "defect_density": map[string]any{"current_count": current, "previous_count": previous, "trend_pct": trend, "weekly": defects}, "defect_escape_rate": map[string]any{"rate_pct": rate, "escaped_count": escaped, "total_defects": current}, "test_coverage_trend": map[string]any{"total_test_cases": totalTests, "completed_test_runs": runs, "weekly": tests}}, nil
}

// MetricDORA computes deployment frequency, lead time, restoration time, and change failure rate for the project.
func (s *Store) MetricDORA(ctx context.Context, p authz.Principal, id string, days int) (map[string]any, error) {
	if err := authz.CanViewProject(ctx, s.pool, p, &id); err != nil {
		return nil, err
	}
	cutoff := time.Now().AddDate(0, 0, -days)
	rows, err := s.pool.Query(ctx, `SELECT released_at,status,EXISTS(SELECT 1 FROM work_items w WHERE w.project_id=$1::uuid AND w.type='bug' AND w.created_at BETWEEN r.released_at AND r.released_at+interval '7 days') FROM releases r WHERE project_id=$1::uuid AND released_at >=$2`, id, cutoff)
	if err != nil {
		return nil, err
	}
	deploy, total, failed := 0, 0, 0
	daily := map[string]int{}
	for rows.Next() {
		var stamp time.Time
		var status string
		var failure bool
		if err := rows.Scan(&stamp, &status, &failure); err != nil {
			rows.Close()
			return nil, err
		}
		total++
		if failure {
			failed++
		}
		if status == "released" {
			deploy++
			daily[stamp.Format("2006-01-02")]++
		}
	}
	err = rows.Err()
	rows.Close()
	if err != nil {
		return nil, err
	}
	timeSummary := func(sql string) (map[string]any, error) {
		rows, err := s.pool.Query(ctx, sql, id, cutoff)
		if err != nil {
			return nil, err
		}
		defer rows.Close()
		values := []float64{}
		for rows.Next() {
			var v float64
			if err := rows.Scan(&v); err != nil {
				return nil, err
			}
			values = append(values, v)
		}
		if err := rows.Err(); err != nil {
			return nil, err
		}
		summary := metricsSummary(values)
		var medianDays any
		if median, ok := summary["p50"].(float64); ok && median != 0 {
			medianDays = math.Round(median/24*10) / 10
		}
		return map[string]any{"median_hours": summary["p50"], "median_days": medianDays, "summary": summary}, nil
	}
	lead, err := timeSummary(`SELECT extract(epoch FROM(r.released_at-w.created_at))/3600 FROM work_items w JOIN release_items i ON i.work_item_id=w.id JOIN releases r ON r.id=i.release_id WHERE w.project_id=$1::uuid AND r.released_at >=$2`)
	if err != nil {
		return nil, err
	}
	restore, err := timeSummary(`SELECT extract(epoch FROM(updated_at-created_at))/3600 FROM work_items WHERE project_id=$1::uuid AND severity IN('critical','high') AND created_at >=$2 AND status IN('done','closed')`)
	if err != nil {
		return nil, err
	}
	rate := 0.0
	if total > 0 {
		rate = math.Round(float64(failed)/float64(total)*1000) / 10
	}
	perDay := math.Round(float64(deploy)/float64(days)*100) / 100
	perWeek := math.Round(float64(deploy)/float64(days)*70) / 10
	score := 0
	if perDay >= 1 {
		score += 3
	} else if perWeek >= 1 {
		score += 2
	} else if deploy > 0 {
		score++
	}
	score += metricDORAScoreBand(lead["median_days"], []float64{1, 8, 31}) + metricDORAScoreBand(rate, []float64{5, 15, 30}) + metricDORAScoreBand(restore["median_hours"], []float64{1, 24, 168})
	level := "low"
	if score >= 11 {
		level = "elite"
	} else if score >= 8 {
		level = "high"
	} else if score >= 5 {
		level = "medium"
	}
	return map[string]any{"project_id": id, "period_days": days, "deployment_frequency": map[string]any{"count": deploy, "per_day": perDay, "per_week": perWeek, "daily": metricDaily(daily)}, "lead_time_for_changes": lead, "change_failure_rate": map[string]any{"rate_pct": rate, "failed_count": failed, "total_releases": total}, "time_to_restore": restore, "performance_level": level}, nil
}

func metricDORAScoreBand(value any, thresholds []float64) int {
	v, ok := value.(float64)
	if !ok {
		return 0
	}
	for i, t := range thresholds {
		if v < t {
			return 3 - i
		}
	}
	return 0
}
