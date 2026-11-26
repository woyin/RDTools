package store

import (
	"context"
	"errors"
	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
	"math"
	"time"
)

// MetricSprint computes work and completion metrics for a visible sprint.
func (s *Store) MetricSprint(ctx context.Context, id, kind string) (map[string]any, error) {
	var name string
	var start, end *time.Time
	err := s.pool.QueryRow(ctx, `SELECT name,start_date,end_date FROM sprints WHERE id=$1::uuid`, id).Scan(&name, &start, &end)
	if errors.Is(err, pgx.ErrNoRows) {
		return map[string]any{"error": "Sprint not found"}, nil
	}
	if err != nil {
		return nil, err
	}
	rows, err := s.pool.Query(ctx, `SELECT COALESCE(NULLIF(w.original_estimate,0),1)::float8,w.status,w.updated_at FROM sprint_items i JOIN work_items w ON w.id=i.work_item_id WHERE i.sprint_id=$1::uuid`, id)
	if err != nil {
		return nil, err
	}
	type entry struct {
		points  float64
		status  string
		updated time.Time
	}
	items := []entry{}
	total, completed := 0.0, 0.0
	done := 0
	for rows.Next() {
		var v entry
		if err := rows.Scan(&v.points, &v.status, &v.updated); err != nil {
			rows.Close()
			return nil, err
		}
		items = append(items, v)
		total += v.points
		if v.status == "done" || v.status == "closed" {
			completed += v.points
			done++
		}
	}
	err = rows.Err()
	rows.Close()
	if err != nil {
		return nil, err
	}
	out := map[string]any{"sprint_id": id, "sprint_name": name}
	if kind == "velocity" {
		rate := 0.0
		if total > 0 {
			rate = math.Round(completed/total*1000) / 10
		}
		out["planned_points"] = total
		out["completed_points"] = completed
		out["completion_rate_pct"] = rate
		out["total_items"] = len(items)
		out["completed_items"] = done
		return out, nil
	}
	if start == nil || end == nil {
		return map[string]any{"error": "Sprint missing start/end dates"}, nil
	}
	days := int(end.Sub(*start).Hours()/24) + 1
	daily := []map[string]any{}
	step := 0.0
	if days > 0 {
		step = total / float64(days)
	}
	for i := 0; i < days; i++ {
		day := start.AddDate(0, 0, i)
		dayEnd := day.AddDate(0, 0, 1).Add(-time.Nanosecond)
		remaining := 0.0
		for _, v := range items {
			if (v.status != "done" && v.status != "closed") || v.updated.After(dayEnd) {
				remaining += v.points
			}
		}
		ideal := total - step*float64(i+1)
		if ideal < 0 {
			ideal = 0
		}
		daily = append(daily, map[string]any{"date": day.Format("2006-01-02"), "day": i + 1, "remaining": remaining, "ideal": math.Round(ideal*10) / 10})
	}
	out["total_points"] = total
	out["sprint_days"] = days
	out["daily"] = daily
	return out, nil
}

// MetricVelocityTrend summarizes historical sprint velocity.
func (s *Store) MetricVelocityTrend(ctx context.Context, p authz.Principal, id string, count int) (map[string]any, error) {
	if err := authz.CanViewProject(ctx, s.pool, p, &id); err != nil {
		return nil, err
	}
	rows, err := s.pool.Query(ctx, `SELECT id::text,end_date FROM sprints WHERE project_id=$1::uuid AND status='completed' ORDER BY end_date DESC LIMIT $2`, id, count)
	if err != nil {
		return nil, err
	}
	type sprint struct {
		id  string
		end *time.Time
	}
	entries := []sprint{}
	for rows.Next() {
		var v sprint
		if err := rows.Scan(&v.id, &v.end); err != nil {
			rows.Close()
			return nil, err
		}
		entries = append(entries, v)
	}
	err = rows.Err()
	rows.Close()
	if err != nil {
		return nil, err
	}
	trend := []map[string]any{}
	sum := 0.0
	for i := len(entries) - 1; i >= 0; i-- {
		v := entries[i]
		velocity, err := s.MetricSprint(ctx, v.id, "velocity")
		if err != nil {
			return nil, err
		}
		point := map[string]any{}
		for _, key := range []string{"sprint_id", "sprint_name", "planned_points", "completed_points", "completion_rate_pct"} {
			point[key] = velocity[key]
		}
		point["end_date"] = nil
		if v.end != nil {
			point["end_date"] = v.end.Format("2006-01-02")
		}
		sum += velocity["completed_points"].(float64)
		trend = append(trend, point)
	}
	avg := 0.0
	if len(trend) > 0 {
		avg = math.Round(sum/float64(len(trend))*10) / 10
	}
	return map[string]any{"project_id": id, "sprints": trend, "avg_velocity": avg}, nil
}

// MetricTeamHealth summarizes project team health indicators.
func (s *Store) MetricTeamHealth(ctx context.Context, id string) (map[string]any, error) {
	var members int
	if err := s.pool.QueryRow(ctx, `SELECT count(*) FROM team_members WHERE team_id=$1::uuid`, id).Scan(&members); err != nil {
		return nil, err
	}
	if members == 0 {
		return map[string]any{"team_id": id, "error": "No members found"}, nil
	}
	rows, err := s.pool.Query(ctx, `SELECT owner_id::text,count(*) FROM work_items WHERE owner_id IN(SELECT user_id FROM team_members WHERE team_id=$1::uuid) AND status NOT IN('done','closed') GROUP BY owner_id`, id)
	if err != nil {
		return nil, err
	}
	workload := map[string]int{}
	sum := 0.0
	for rows.Next() {
		var owner string
		var n int
		if err := rows.Scan(&owner, &n); err != nil {
			rows.Close()
			return nil, err
		}
		workload[owner] = n
		sum += float64(n)
	}
	err = rows.Err()
	rows.Close()
	if err != nil {
		return nil, err
	}
	avg, balance := 0.0, 1.0
	over, under := 0, 0
	if len(workload) > 0 {
		avg = sum / float64(len(workload))
		variance := 0.0
		for _, n := range workload {
			variance += math.Pow(float64(n)-avg, 2)
			if float64(n) > avg*1.5 {
				over++
			}
			if float64(n) < avg*.5 {
				under++
			}
		}
		if len(workload) > 1 && avg > 0 {
			balance = math.Max(0, 1-math.Sqrt(variance/float64(len(workload)-1))/avg)
		}
	}
	var total, collab int
	if err := s.pool.QueryRow(ctx, `SELECT count(*),count(*) FILTER(WHERE owner_id IS NOT NULL AND reporter_id IS NOT NULL AND owner_id!=reporter_id) FROM work_items WHERE team_id=$1::uuid`, id).Scan(&total, &collab); err != nil {
		return nil, err
	}
	index := 0.0
	if total > 0 {
		index = math.Round(float64(collab)/float64(total)*100) / 100
	}
	return map[string]any{"team_id": id, "member_count": members, "workload_balance": math.Round(balance*100) / 100, "avg_work_items_per_member": math.Round(avg*10) / 10, "members_with_overload": over, "members_with_underload": under, "collaboration_index": index, "workload_by_member": workload}, nil
}
