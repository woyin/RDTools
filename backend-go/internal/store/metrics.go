package store

import (
	"context"
	"encoding/json"
	"github.com/woyin/RDTools/backend-go/internal/authz"
	"math"
	"sort"
	"time"
)

func metricsSummary(values []float64) map[string]any {
	out := map[string]any{"count": len(values), "avg": nil, "p50": nil, "p75": nil, "p90": nil, "p95": nil}
	if len(values) == 0 {
		return out
	}
	s := append([]float64{}, values...)
	sort.Float64s(s)
	sum := 0.0
	for _, v := range s {
		sum += v
	}
	out["avg"] = sum / float64(len(s))
	for key, p := range map[string]float64{"p50": .5, "p75": .75, "p90": .9, "p95": .95} {
		rank := float64(len(s)-1) * p
		lower := int(rank)
		upper := lower + 1
		if upper >= len(s) {
			upper = lower
		}
		out[key] = s[lower] + (s[upper]-s[lower])*(rank-float64(lower))
	}
	return out
}

// MetricCycleTime returns cycle-time statistics for a project the caller can view.
// MetricCycleTime returns the hours between an item's first in_progress status
// change and its last done or closed one, or nil when either is missing.
func (s *Store) MetricCycleTime(ctx context.Context, id string) (*float64, error) {
	times, err := s.MetricCycleTimes(ctx, []string{id})
	if err != nil {
		return nil, err
	}
	hours, ok := times[id]
	if !ok {
		return nil, nil
	}
	return &hours, nil
}

// MetricCycleTimes returns the cycle time in hours of every item in ids that
// has both an in_progress and a done status change. One query reads the
// history of all items instead of one query per item.
func (s *Store) MetricCycleTimes(ctx context.Context, ids []string) (map[string]float64, error) {
	out := map[string]float64{}
	if len(ids) == 0 {
		return out, nil
	}
	rows, err := s.pool.Query(ctx, `SELECT entity_id, changes, created_at FROM audit_logs WHERE entity_id = ANY($1::text[]) AND entity_type='work_item' AND action='status_changed' ORDER BY entity_id, created_at`, ids)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	type span struct{ started, completed *time.Time }
	spans := map[string]*span{}
	for rows.Next() {
		var id string
		var raw []byte
		var stamp time.Time
		if err := rows.Scan(&id, &raw, &stamp); err != nil {
			return nil, err
		}
		item := spans[id]
		if item == nil {
			item = &span{}
			spans[id] = item
		}
		switch statusChange(raw) {
		case "in_progress":
			if item.started == nil {
				v := stamp
				item.started = &v
			}
		case "done", "closed":
			v := stamp
			item.completed = &v
		}
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	for id, item := range spans {
		if item.started != nil && item.completed != nil {
			out[id] = item.completed.Sub(*item.started).Hours()
		}
	}
	return out, nil
}

// statusChange returns the new status recorded in one status_changed audit row.
func statusChange(raw []byte) string {
	var text string
	if json.Unmarshal(raw, &text) == nil {
		raw = []byte(text)
	}
	var value map[string]any
	if json.Unmarshal(raw, &value) != nil {
		return ""
	}
	status := value["new_value"]
	if status == nil || status == "" {
		status = value["new"]
	}
	name, _ := status.(string)
	return name
}

// MetricTimeStats calculates lead-time or cycle-time distributions within the requested window.
func (s *Store) MetricTimeStats(ctx context.Context, p authz.Principal, id, kind string, days int) (map[string]any, error) {
	if err := authz.CanViewProject(ctx, s.pool, p, &id); err != nil {
		return nil, err
	}
	if err := s.ensureOrgProject(ctx, p, id); err != nil {
		return nil, err
	}
	rows, err := s.pool.Query(ctx, `SELECT id::text,type,created_at,updated_at FROM work_items WHERE project_id=$1::uuid AND status IN('done','closed') AND updated_at >= $2 ORDER BY updated_at`, id, time.Now().AddDate(0, 0, -days))
	if err != nil {
		return nil, err
	}
	type item struct {
		id, kind         string
		created, updated time.Time
	}
	items := []item{}
	for rows.Next() {
		var v item
		if err := rows.Scan(&v.id, &v.kind, &v.created, &v.updated); err != nil {
			rows.Close()
			return nil, err
		}
		items = append(items, v)
	}
	err = rows.Err()
	rows.Close()
	if err != nil {
		return nil, err
	}
	values := []float64{}
	daily := map[string][]float64{}
	byType := map[string][]float64{}
	cycleTimes := map[string]float64{}
	if kind == "cycle-time" {
		ids := make([]string, 0, len(items))
		for _, v := range items {
			ids = append(ids, v.id)
		}
		if cycleTimes, err = s.MetricCycleTimes(ctx, ids); err != nil {
			return nil, err
		}
	}
	for _, v := range items {
		hours := v.updated.Sub(v.created).Hours()
		if kind == "cycle-time" {
			cycle, ok := cycleTimes[v.id]
			if !ok {
				continue
			}
			hours = cycle
		}
		values = append(values, hours)
		day := v.updated.Format("2006-01-02")
		daily[day] = append(daily[day], hours)
		byType[v.kind] = append(byType[v.kind], hours)
	}
	dates := []string{}
	for date := range daily {
		dates = append(dates, date)
	}
	sort.Strings(dates)
	points := []map[string]any{}
	for _, date := range dates {
		point := metricsSummary(daily[date])
		point["date"] = date
		points = append(points, point)
	}
	out := map[string]any{"project_id": id, "period_days": days, "summary": metricsSummary(values), "daily": points}
	if kind == "lead-time" {
		groups := map[string]any{}
		for key, v := range byType {
			groups[key] = metricsSummary(v)
		}
		out["breakdown_by_type"] = groups
	}
	return out, nil
}

// MetricThroughput counts completed work and compares throughput across periods.
func (s *Store) MetricThroughput(ctx context.Context, p authz.Principal, id string, days int) (map[string]any, error) {
	if err := authz.CanViewProject(ctx, s.pool, p, &id); err != nil {
		return nil, err
	}
	if err := s.ensureOrgProject(ctx, p, id); err != nil {
		return nil, err
	}
	cutoff := time.Now().AddDate(0, 0, -days)
	rows, err := s.pool.Query(ctx, `SELECT type,updated_at FROM work_items WHERE project_id=$1::uuid AND status IN('done','closed') AND updated_at >= $2 ORDER BY updated_at`, id, cutoff)
	if err != nil {
		return nil, err
	}
	daily := map[string]int{}
	byType := map[string]int{}
	current := 0
	for rows.Next() {
		var kind string
		var stamp time.Time
		if err := rows.Scan(&kind, &stamp); err != nil {
			rows.Close()
			return nil, err
		}
		daily[stamp.Format("2006-01-02")]++
		byType[kind]++
		current++
	}
	err = rows.Err()
	rows.Close()
	if err != nil {
		return nil, err
	}
	var previous int
	if err := s.pool.QueryRow(ctx, `SELECT count(*) FROM work_items WHERE project_id=$1::uuid AND status IN('done','closed') AND updated_at >= $2 AND updated_at < $3`, id, cutoff.AddDate(0, 0, -days), cutoff).Scan(&previous); err != nil {
		return nil, err
	}
	trend := 0.0
	if previous > 0 {
		trend = float64(current-previous) / float64(previous) * 100
	} else if current > 0 {
		trend = 100
	}
	dates := []string{}
	for key := range daily {
		dates = append(dates, key)
	}
	sort.Strings(dates)
	points := []map[string]any{}
	for _, date := range dates {
		points = append(points, map[string]any{"date": date, "count": daily[date]})
	}
	return map[string]any{"project_id": id, "period_days": days, "current_count": current, "previous_count": previous, "trend_pct": math.Round(trend*10) / 10, "daily": points, "by_type": byType}, nil
}

// MetricWIP reports work in progress by project state.
func (s *Store) MetricWIP(ctx context.Context, p authz.Principal, id string) (map[string]any, error) {
	if err := authz.CanViewProject(ctx, s.pool, p, &id); err != nil {
		return nil, err
	}
	if err := s.ensureOrgProject(ctx, p, id); err != nil {
		return nil, err
	}
	rows, err := s.pool.Query(ctx, `SELECT status,count(*) FROM work_items WHERE project_id=$1::uuid GROUP BY status`, id)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	limits := map[string]int{"needs_triage": 20, "needs_review": 15, "ready_for_planning": 20, "in_progress": 10, "needs_validation": 8}
	statuses := map[string]any{}
	total := 0
	for rows.Next() {
		var status string
		var n int
		if err := rows.Scan(&status, &n); err != nil {
			return nil, err
		}
		limit := limits[status]
		statuses[status] = map[string]any{"count": n, "wip_limit": limit, "over_limit": limit > 0 && n > limit}
		total += n
	}
	return map[string]any{"project_id": id, "statuses": statuses, "total": total}, rows.Err()
}

// MetricBottlenecks summarizes where work accumulates in the project's flow.
func (s *Store) MetricBottlenecks(ctx context.Context, p authz.Principal, id string) (map[string]any, error) {
	if err := authz.CanViewProject(ctx, s.pool, p, &id); err != nil {
		return nil, err
	}
	if err := s.ensureOrgProject(ctx, p, id); err != nil {
		return nil, err
	}
	now := time.Now()
	rows, err := s.pool.Query(ctx, `SELECT id::text,title,status,updated_at,owner_id::text FROM work_items WHERE project_id=$1::uuid AND status NOT IN('done','closed') AND updated_at<$2 ORDER BY updated_at`, id, now.AddDate(0, 0, -7))
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	groups := map[string][]map[string]any{}
	total := 0
	for rows.Next() {
		var itemID, title, status string
		var updated time.Time
		var owner *string
		if err := rows.Scan(&itemID, &title, &status, &updated, &owner); err != nil {
			return nil, err
		}
		groups[status] = append(groups[status], map[string]any{"id": itemID, "title": title, "status": status, "waiting_days": int(now.Sub(updated).Hours() / 24), "owner_id": owner})
		total++
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	out := []map[string]any{}
	for status, items := range groups {
		sum := 0
		for _, v := range items {
			sum += v["waiting_days"].(int)
		}
		out = append(out, map[string]any{"status": status, "count": len(items), "avg_wait_days": math.Round(float64(sum)/float64(len(items))*10) / 10, "oldest_item": items[0]})
	}
	sort.SliceStable(out, func(i, j int) bool { return out[i]["count"].(int) > out[j]["count"].(int) })
	return map[string]any{"project_id": id, "bottlenecks": out, "total_stuck": total}, nil
}
